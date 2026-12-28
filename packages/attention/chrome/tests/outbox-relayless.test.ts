// @vitest-environment node
import {beforeEach, expect, test, vi} from "vitest";
import {actorFixture, ACCOUNT, TARGET, TAG} from "./relayless/v1ActionActorFixture";
import {EXTENSION_ID} from "./relayless/v1ReadProtectionFixture";
import {addToOutbox, flushOutbox} from "../src/outbox";
import {loadOutbox} from "../src/storage";

const WEB = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb";
async function signIn(owner = ACCOUNT) {
  const claims = Buffer.from(JSON.stringify({"fulcradynamics.com/userid": owner, exp: 4102444800})).toString("base64url");
  await chrome.storage.local.set({relaylessTokens: {
    accessToken: "synthetic." + claims + ".signature", refreshToken: null, expiresAt: 4102444800000,
  }});
}
beforeEach(async () => {
  await chrome.storage.local.clear();
  Object.defineProperty(navigator, "locks", {configurable: true,
    value: {request: (_: string, run: () => Promise<void>) => run()}});
});
async function fixture() {
  const f = await actorFixture();
  vi.stubGlobal("indexedDB", f.indexedDB);
  Object.assign(chrome.runtime, {id: EXTENSION_ID});
  Object.assign(chrome, {declarativeNetRequest: f.protection.dnr});
  vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
    const path = new URL(url).pathname;
    if (path.endsWith("/tag/name/attention")) return Response.json({id: TAG, userid: ACCOUNT});
    if (path.includes("/tag/name/machine") || path.endsWith("/tag/id/" + ACCOUNT)) return Response.json({id: ACCOUNT, userid: ACCOUNT});
    if (path.endsWith("/tag/name/web") || path.endsWith("/tag/id/" + WEB)) {
      return Response.json({id: WEB, userid: ACCOUNT});
    }
    return f.transport(url, init);
  });
  await chrome.storage.local.set({settings: {identityLabel: "Example"}});
  await signIn();
  await addToOutbox(f.entry.event);
  return f;
}
test("worker sends a native Event and settles after exact readback", async () => {
  const f = await fixture();
  await flushOutbox();
  const posts = f.calls.filter(c => c.init.method === "POST");
  expect(posts).toHaveLength(1);
  expect(new URL(posts[0].url).pathname).toBe("/ingest/v1/record/" + TARGET);
  expect(JSON.parse(String(posts[0].init.body))).toMatchObject({tags: [TAG, WEB, ACCOUNT], service: "web"});
  expect(await loadOutbox()).toEqual([]);
});
test("ambiguous ingest is reconciled without repeating the POST", async () => {
  const f = await fixture();
  f.state.mode = "lost";
  await flushOutbox();
  f.state.mode = "ok";
  await flushOutbox();
  expect(await loadOutbox()).toEqual([]);
  expect(f.calls.filter(c => c.init.method === "POST")).toHaveLength(1);
});
test("a different account cannot inherit a queued capture", async () => {
  const f = await fixture();
  await signIn(WEB);
  await flushOutbox();
  expect(await loadOutbox()).toHaveLength(1);
  expect(f.calls).toEqual([]);
});
test("an unbound legacy item cannot be relabeled by a fresh sign in", async () => {
  const f = await fixture();
  const [{payload}] = await loadOutbox();
  await chrome.storage.local.set({outbox: [{payload, id: "legacy", queuedAt: 0, attempts: 0}]});
  await flushOutbox();
  expect(await loadOutbox()).toHaveLength(1);
  expect(f.calls).toEqual([]);
});
test("incomplete readback leaves the original queue intact", async () => {
  const f = await fixture();
  f.state.persist = false;
  const original = await loadOutbox();
  await flushOutbox();
  await flushOutbox();
  expect(await loadOutbox()).toEqual(original);
  expect(f.calls.filter(c => c.init.method === "POST")).toHaveLength(1);
});
test("sign out and paused collection both retain queued data", async () => {
  const f = await fixture();
  await chrome.storage.local.set({settings: {enabled: false}});
  await flushOutbox();
  await chrome.storage.local.remove("relaylessTokens");
  await flushOutbox();
  expect((await chrome.storage.local.get("lastIngestError")).lastIngestError.kind).toBe("unauthorized");
  expect(await loadOutbox()).toHaveLength(1);
  expect(f.calls).toEqual([]);
});
