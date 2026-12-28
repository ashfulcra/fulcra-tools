// Persist each capture before delivery. Old, unbound entries remain held.
import {legacyDrainAllowed} from "./relayless/v1AuthWorker";
import { loadOutbox, saveOutbox, loadSettings } from "./storage";
import type { AttentionEvent, OutboxEntry } from "./types";
import {deliverEvents, ProtectionRequired} from "./relayless/eventDelivery";
import {principal, V1HttpError} from "./relayless/v1Http";
import {TokenStore} from "./relayless/tokenStore";
import {UnauthorizedError} from "./relayless/ensureDefinition";

export const OUTBOX_CAP = 5000;

/**
 * Surface the most recent ingest issue so the popup + toolbar icon
 * can show it. The popup reads this key; the SW's
 * refreshToolbarIcon() also reads it to flip the icon to "error".
 *
 *   { kind: "unauthorized" } — the cloud rejected the access token (401)
 *     or we have no token. User needs to sign in.
 *   { kind: "unreachable" }  — repeated network / non-401 failures
 *     reaching the Fulcra API.
 *   null — clear (most-recent POST succeeded).
 */
export interface IngestError {
  kind: "unauthorized" | "unreachable" | "setup" | "held";
  at: number;
}

async function writeIngestError(err: IngestError | null): Promise<void> {
  if (err === null) await chrome.storage.local.remove("lastIngestError");
  else await chrome.storage.local.set({ lastIngestError: err });
}

async function editQueue(edit: (entries: OutboxEntry[]) => OutboxEntry[]) {
  // The wizard and worker can enqueue while a network request is outstanding.
  await navigator.locks.request("attention-outbox", async () => {
    await saveOutbox(edit(await loadOutbox()));
  });
}

export async function captureOwner() {
  const tokens = await new TokenStore().get();
  // Expiration affects dispatch, not the identity of an offline capture.
  return tokens ? principal(tokens.accessToken, 0) : undefined;
}

export async function addToOutbox(payload: AttentionEvent, captured?: Pick<OutboxEntry, "owner" | "identityLabel">): Promise<void> {
  const scope = captured ?? {owner: await captureOwner(), identityLabel: (await loadSettings()).identityLabel};
  const entry: OutboxEntry = {
    id: crypto.randomUUID(), payload, ...scope,
    queuedAt: Date.now(), attempts: 0,
  };
  await editQueue(entries => {
    if (entries.length >= OUTBOX_CAP) throw new Error("Attention queue full");
    return [...entries, entry];
  });
}

// Single-flight guard. flushOutbox loads the outbox snapshot at the top and
// only writes the remaining entries at the very end (after every POST). If two
// flushes overlap — all flushes now run in the service-worker context (the
// per-minute FLUSH_ALARM tick, the post-emit flush, onStartup, and the
// requestFlush message handler that page contexts dispatch to), so two could
// fire close together — both would read the SAME snapshot and POST every entry
// before either clears it, producing duplicate ingests (observed: thousands of
// duplicate annotations per event). We serialize by holding the in-flight
// flush's promise at module scope: a second concurrent call awaits and returns
// that same promise instead of starting an overlapping run. The next alarm tick
// drains whatever the in-flight run left. (Page contexts never call flushOutbox
// directly — they use requestFlush() → the SW handler — so this one guard, in
// the one SW context, now genuinely serializes all flushes.)
//
// A dedicated guard (rather than reusing background.ts's withSwLock) is
// deliberate: flushOutbox touches only the `outbox` storage key, never the
// `visits` map that withSwLock protects, so coupling the two would needlessly
// serialize unrelated navigation handling against network flushes. The guard
// always resets in a finally so a throw can't wedge it permanently.
let inFlightFlush: Promise<void> | null = null;

export function flushOutbox(): Promise<void> {
  if (inFlightFlush) return inFlightFlush;
  const run = doFlushOutbox().finally(() => {
    inFlightFlush = null;
  });
  inFlightFlush = run;
  return run;
}

async function doFlushOutbox(): Promise<void> {
  if (!await legacyDrainAllowed()) return;
  const entries = await loadOutbox();
  if (!entries.length) {
    const status = await chrome.storage.local.get("lastIngestError");
    if (status.lastIngestError?.kind === "unreachable") await writeIngestError(null);
    return;
  }
  const store = new TokenStore();
  const settings = await loadSettings();
  const label = settings.identityLabel;
  try {
    const token = await store.getValidAccessToken().catch(() => null);
    if (!token) throw new UnauthorizedError();
    const owner = principal(token, Date.now());
    const selected = entries.filter(e => e.owner === owner && e.identityLabel === label);
    if (!selected.length) return writeIngestError({kind: "held", at: Date.now()});
    const getToken = async () => {
      if (!await legacyDrainAllowed()) return null;
      const current = await loadSettings();
      if (!current.enabled || (current.pausedUntil ?? 0) > Date.now()
          || current.identityLabel !== label) throw new Error("Capture paused or identity changed");
      return (await store.get())?.accessToken ?? null;
    };
    await deliverEvents({getToken}, selected, owner, label, async entry => {
      await editQueue(current => current.filter(e => e.id !== entry.id || e.owner !== owner));
    });
    await writeIngestError(selected.length < entries.length ? {kind: "held", at: Date.now()} : null);
  } catch (err) {
    if (err instanceof ProtectionRequired) return writeIngestError({kind: "setup", at: Date.now()});
    const unauthorized = err instanceof UnauthorizedError || err instanceof V1HttpError
      && (err.status === 401 || err.code === "unauthorized");
    await writeIngestError({kind: unauthorized ? "unauthorized" : "unreachable", at: Date.now()});
  }
}
