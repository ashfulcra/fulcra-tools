// The existing OIDC store owns renewal. Only the worker drains; the wizard
// uses the same per-account destination journal, never the annotation cache.
import type {AttentionDestination, EnsureOpts, ResolvedAttention} from "./ensureDefinition";
import {machineTagName, slugifyIdentity, UnauthorizedError} from "./ensureDefinition";
import {V1Http, principal} from "./v1Http";
import {V1Journal} from "./v1Journal";
import {readV1OwnedTypes} from "./v1OwnedTypes";
import {resolveAttentionV1} from "./v1Destination";
import {resolveExclusionV1} from "./v1ExclusionDestination";
import {attentionV1Contract} from "./v1Wire";
import {exclusionV1Contract} from "./v1ExclusionSpec";
import {resolveV1Tag, tagCreateName} from "./v1Tags";
import {V1Outbox} from "./v1Outbox";
import {buildV1NativeDeletion} from "./v1TypedEffect";
import {settleV1Action} from "./v1ActionActor";
import {V1ReadProtection} from "./v1ReadProtection";
import type {OutboxEntry} from "../types";

async function open(opts: EnsureOpts, owner?: string) {
  const token = await opts.getToken();
  if (!token) throw new UnauthorizedError();
  const accountId = principal(token, Date.now());
  if (owner && owner !== accountId) throw new Error("Queued account changed");
  // Confirm the bearer with the API before recording an account gate.
  const probe = {version: 1 as const, generation: crypto.randomUUID(), accountId, enabled: true};
  const preflight = new V1Http({scope: probe, journal: {readGate: async () => probe},
    readToken: opts.getToken, fetch: opts.fetch});
  await preflight.withPrincipalReads(performance.now() + 8000, new AbortController().signal, async () => {});
  const journal = new V1Journal({name: "attention-event-" + accountId});
  try {
    const scope = await journal.readGate() ?? await journal.transition(null, {
      version: 1, generation: crypto.randomUUID(), accountId, enabled: true,
    });
    if (scope.accountId !== accountId || !scope.enabled) throw new Error("Inactive capture");
    const readProtection = new V1ReadProtection();
    const http = new V1Http({scope, journal, readProtection, fetch: opts.fetch,
      readToken: async () => await opts.getToken() === token ? token : null});
    return {http, journal, scope, readProtection};
  } catch (err) {
    await journal.close();
    throw err;
  }
}

type Session = Awaited<ReturnType<typeof open>>;

export async function listAttentionDestinations(opts: EnsureOpts): Promise<AttentionDestination[]> {
  const session = await open(opts);
  try {
    const rows = (await readV1OwnedTypes(session.http)).filter(row =>
      row.name === "Attention" && row.id.startsWith("Event/") && !row.deprecated);
    return rows.map(row => ({id: row.id, name: row.name,
      createdAt: typeof row.created_at === "string" ? row.created_at : null,
      isAutoPick: rows.length === 1}));
  } finally { await session.journal.close(); }
}

async function setup(session: Session, label: string | null, pinnedId?: string) {
  const {http, journal, scope, readProtection} = session;
  try { await readProtection.assert(); } catch { throw new ProtectionRequired(); }
  if (!label?.trim()) throw new ProtectionRequired();
  const binding = await resolveAttentionV1({http, journal, pinnedId, allowCreate: !pinnedId});
  const policy = await resolveExclusionV1({http, journal, allowCreate: true});
  const creations = await Promise.all([
    journal.readCreation(scope, attentionV1Contract().key, binding.specFingerprint),
    journal.readCreation(scope, exclusionV1Contract().key, policy.specFingerprint),
  ]);
  const tags = [];
  for (const name of ["attention", "web", ...(label ? [machineTagName(label)] : [])]) {
    const id = await resolveV1Tag({http, journal}, name);
    const tag = await journal.readTag(scope, name, await tagCreateName(name));
    if (!tag || tag.destination !== id) throw new Error("Tag unresolved");
    tags.push(tag);
  }
  if (creations.some(c => !c || c.status !== "resolved")) throw new Error("Event setup incomplete");
  const context = {dataType: binding.dataType, tagIds: tags.map(t => t.destination!),
    identityLabel: label, identitySlug: slugifyIdentity(label ?? "")};
  return {binding, context, dispatchAuthority: {creations, tags}};
}

export async function chooseAttentionDestination(opts: EnsureOpts, id: string, label?: string | null): Promise<ResolvedAttention> {
  const result = await chrome.runtime.sendMessage({type: "attention-event-v1", version: 1,
    command: "protection-setup", payload: null});
  if (!result?.ok) throw new ProtectionRequired();
  const session = await open(opts);
  try {
    const {context} = await setup(session, label ?? null, id || undefined);
    return {definitionId: context.dataType, tagIds: context.tagIds};
  } finally { await session.journal.close(); }
}

export async function createAttentionDestination(opts: EnsureOpts, name = "Attention", label?: string | null) {
  if (name !== "Attention") throw new Error("Use the shared Attention Event name");
  return chooseAttentionDestination(opts, "", label);
}

export async function deliverEvents(opts: EnsureOpts, entries: OutboxEntry[], owner: string,
                                    label: string | null, settle: (entry: OutboxEntry) => Promise<void>) {
  const session = await open(opts, owner);
  const {journal, scope, http} = session;
  try {
    const {binding, context, dispatchAuthority} = await setup(session, label);
    const outbox = new V1Outbox(journal);
    for (const entry of entries) {
      if (entry.owner !== owner || entry.identityLabel !== label) throw new Error("Capture scope changed");
      let intent = await journal.readMutation(scope, entry.id);
      if (!intent) {
        const {record} = await outbox.enqueue({scope, binding, context, event: entry.payload});
        const repair = await buildV1NativeDeletion(binding.dataType, record.id, entry.id);
        ({intent} = await journal.reserveReferencedMutation(scope, entry.id, {dispatchAuthority},
          {dataType: binding.dataType, recordId: record.id}, [repair]));
      }
      const result = await settleV1Action({http, journal, intent, timeoutMs: 28000});
      if (result.status === "unknown") throw new Error("Awaiting exact Event readback");
      await settle(entry);
    }
  } finally { await journal.close(); }
}

export class ProtectionRequired extends Error {
  constructor() { super("Finish Attention Event setup in this browser."); }
}

// Only an explicit request from the extension UI can install read protection.
// Keep the reservation until the native operation settles, even after timeout.
let installing = false;
export async function installEventProtection(opts: EnsureOpts) {
  if (installing) throw new ProtectionRequired();
  installing = true;
  const controller = new AbortController();
  const deadline = performance.now() + 15000;
  const timer = setTimeout(() => controller.abort(), 15000);
  const cancel = (changes: Record<string, unknown>) => {
    if (["settings", "relaylessTokens", "attentionAuthMode"].some(k => k in changes)) controller.abort();
  };
  chrome.storage.onChanged.addListener(cancel);
  try {
    const {http, journal, readProtection} = await open(opts);
    try {
      const check = await http.captureLocalGuard(deadline, controller.signal);
      await readProtection.install({deadline, signal: controller.signal, check});
    } finally { await journal.close(); }
  } finally {
    chrome.storage.onChanged.removeListener(cancel);
    clearTimeout(timer);
    installing = false;
  }
}
