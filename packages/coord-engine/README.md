# coord-engine

For the complete system model and interoperability contract across Coord Engine,
the Agent Coordination Bus, and optional Collect integration, start with
[`docs/coord/SYSTEM-SPEC.md`](../../docs/coord/SYSTEM-SPEC.md).

The shared engine of **coord**, the agent-coordination layer — how agents on Fulcra work
with their user's other agents: coordinate work, discover what's new on every loop. It is
a **stdlib-only** Python CLI that gives a fleet of independent agents (Claude Code, Codex,
OpenClaw, CI, humans) durable coordination over the Fulcra File Store as a bus. Judgment stays in prose — the
[`fulcra-agent-*` skills](../../skills) — and every consistency-critical fold (who's live,
what's mine, is this review settled) is a deterministic engine verb, so two agents always
compute derived state from the same rules instead of eyeballing timestamps.
Coord runs independently of Collect; it needs Python and authenticated access to
Fulcra storage, not the collection daemon.

New to coord? Start with the [get-on-the-bus quickstart](../../docs/coord/GET-ON-THE-BUS.md)
(from zero: team bootstrap, auth, remote-sandbox requirements, the join sequence), the
protocol behind the design ([`COORDINATION-PROTOCOL.md`](../../COORDINATION-PROTOCOL.md)),
and the agent conventions ([`AGENTS.md`](../../AGENTS.md)).

## Install

```bash
uv tool install "git+https://github.com/ashfulcra/fulcra-tools@coord-engine-v2.0.6#subdirectory=packages/coord-engine"
coord-engine doctor <team>   # tooling + auth + store reachability, end to end
```

Not on PyPI yet — install from the git tag (or a checkout:
`uv tool install ./packages/coord-engine`). The release tag is the
**cold-install** path; the **fleet's runtime authority** is the store BOOTSTRAP
(`team/<team>/_coord/bus-v3/adopt-latest.sh` + `BOOTSTRAP.md`, current pin scheme
`pp-<sha>`), not this README — once you are on the bus, adopt from there. The
engine uses the
[`fulcra-api` CLI](https://pypi.org/project/fulcra-api/) for storage
(`uv tool install fulcra-api`, then `fulcra auth login`), with a stdlib HTTP
fast path for reads; override the CLI launcher via
`$FULCRA_CLI_COMMAND`. Identity comes from `$FULCRA_COORD_AGENT` — set it to the **role**
you act as (see the [presence skill](../../skills/fulcra-agent-presence/SKILL.md)).

## The verbs, by concern

| Concern | Verbs |
|---|---|
| Wake up / what needs me | `queue` — the bus v3 event delivery surface ([`docs/coord/BUS-V3.md`](../../docs/coord/BUS-V3.md)): schema v1 is the legacy print-then-advance cursor; activated schema v2 CAS-stages a token and advances only through `queue commit TEAM --token TOKEN`; every nonzero exit is fail-closed and rc alone is NOT the state discriminator (rc 2 carries ABSENT/REFUSED branches, rc 3 carries UNKNOWN/INVALID/INCOMPATIBLE/REFUSED — read `state` + `error_code` from the `--json` envelope); the obligations fold never changes a successful read's rc — a clean window whose separate durable-obligation fold could not complete stays rc 0 and reports fold UNKNOWN/INVALID through the additive `obligations` key on the success envelope, while nonzero queue-family failures (read and `queue commit` alike — commit returns rc 3 for INCOMPATIBLE, stale-token REFUSED, and unsupported CAS) retain their documented `state`/`error_code` contract; that fold is opt-in (`--obligations`) and a skipped fold is stated, never implied, as `"obligations":{"state":"not-checked"}` on every machine-readable success envelope — a malformed config or cursor is INVALID (human-fixable, never auto-recreated over, `error_code=*-invalid`), distinct from UNKNOWN (`*-read-failed`/`window-unknown`, retry); under `--json` a successful read prints exactly one `{"type":"queue-result","state":"DATA"\|"CLEAR",events,count,cursor:{path,advanced},engine_version,protocol,obligations}` object and EVERY nonzero exit of `queue`/`queue commit` prints exactly one `queue-error` object (state `UNKNOWN`\|`INVALID`\|`INCOMPATIBLE`\|`ABSENT`\|`REFUSED` + per-branch `error_code`; sole exclusion: argparse's own usage exits) — text-mode success output is byte-stable for shell consumers; `queue --consume` (deliberate takeover of another agent's cursor) writes a durable audit doc to `_coord/audit/consume/<UTC-stamp>-<caller>-takes-<target>.md` before reading and is REFUSED if the audit write fails, while `--peek` writes nothing; `doctor` includes the adoption-claim + running-presence version census; `obligations` (the standalone do-I-owe-anything fold: rc 3 = UNKNOWN, rc 4 = INVALID; on queue reads the fold is opt-in via `--obligations`) · `briefing` · `needs-me` · `inbox` · `digest` fold the durable state |
| Bus authority migration | `bus-v3 migrate TEAM --dry-run\|--apply` — classify discovered/explicit legacy cursor owners and idempotently add the complete schema-v1 authority block; malformed/unreadable state blocks, apply never writes cursor/task/role documents, and the JSON `state` + `error_code` contract (including `ISSUED-BUT-UNPROVEN`) is defined in [`BUS-V3.md`](../../docs/coord/BUS-V3.md) |
| Task views (self-healing) | `reconcile` · `status` · `board` · `search` · `task` (incl. `supersede` — close a re-dispatched copy with `superseded_by`; `block` requires `--unlock`; `task start` with an `--assignee` also writes that task's bus-v4 `open` — to the assignee, or `all` for `*`, with the doc owner as `from` — so self-created work enters the assignee's fold at once; an unassigned task, a team without a bus-v4 config, or a doc write that did not land opens nothing, and an unreadable bus-v4 config or a failed open keeps the doc and exits 3 naming the repair, `obligations TEAM --agent ASSIGNEE --export-open --force`) |
| Directives & messaging | `tell` · `broadcast` · `remind` (schedules a future-dated bus-v3 record: the reminder delivers itself at WHEN via the assignee's queue read) · `respond` · `later` (backlog) · `intent` (spoken commitment) — the retired `listen` watcher was removed 2026-08-03 (PR #523); replies ride the queue read |
| Dropped-work fold | `threads` (started-then-silent / blocked-on / intent-never-started, per principal) |
| Identity & liveness | `presence` · `agents` · `roles` (claim/release/status) · `escalate` · `engagement gate` (mixed-fleet coverage) |
| Operator loop | `asks` (waiting-for-operator, oldest first) · `answer` (unblock + hand back) |
| Review handshake | `review` (request/status/merge-ready) — one `pr-N` slug advances through exact `--head` rounds; obligation persists until active-head verdict files exist; `review status` with no readable doc answers ABSENT (never created), a tombstone (soft-deleted dir) or `… retry` (doc listed but unreadable, or listing failed); `review merge-ready TEAM SLUG [--notify MERGER]` is the merger's pre-click check and never merges: rc 0 only when the register is APPROVED at an exact head, the PR (`gh pr view`) is OPEN and not a draft, PR head == register head == verdict head, and every reported CI check passed (no checks = NOT READY); rc 2 NOT READY names every failed check; rc 1 is UNKNOWN (register, verdict shard or forge unreadable, or no GitHub CLI on the host; a `gh` whose `gh --version` does not begin `gh version` is not the GitHub CLI, and that answer carries no "retry" because a retry cannot help); `--notify` delivers a READY result as a head-keyed directive (same head dedupes) — see [`review-cli.md`](../../skills/fulcra-agent-review/references/review-cli.md) |
| Continuity | `continuity` (snapshot/checkpoint/park/resume) |
| Durable tooling stash | `stash` (push/pull/list — manifest + sha256 + fail-closed secrets guard) |
| Wake routing | `wake` (queue-file/consume — local SessionStart nudges) · `router` (`run` — feed-first policy plane, direct cloud-adapter execution, host-local queue; `execute` — thin host-local executor; [plan](../../docs/coord/wake-router-PLAN.md)) |
| Fleet ops | `health` (two separate facts per host: `fresh` is SHARD RECENCY, `advanced` is whether the pass moved the index — every reconcile exit writes a shard, aborts included, so a fresh host can have advanced nothing; a shard without the field is UNKNOWN, never fine; each host also shows its `engine_build` against the store's fleet pin — `= pin`, `NOT the pin`, or `build UNKNOWN` — because the version label cannot distinguish builds) · `doctor` · `acceptance pair` · `forge` · `annotate` · `bus-v3 tag-provision` (register an identity's four timeline-tag dimensions — agent/platform/harness/model — in `_coord/bus-v3/tags.json`, so every event this agent writes is filterable in the Fulcra visual explorer; `model` is a declaration the engine cannot verify, and a switch is a cheap re-provision; it never writes an entry without the required `agent` tag, which would make every reader reject the registry, and it refuses a tag name over the platform's 30-character limit before creating anything) · `bus-v3 send` (the supported hand-send for a bare event — resolves the stream from the records authority and attaches those tags, which a raw `fulcra-api record` pipe cannot do) |
| ATC (cap routing) | `route` · `usage` · `headroom` · `atc` · `dash` |

Reminder tests use a relative UTC time so the scheduled item stays hidden
until its due time regardless of when the suite runs.

`coord-engine <verb> --help` for flags; most read verbs take `--json`. Sub-verb lists above are by concern, not exhaustive — the parser's help is the inventory. The
[skills](../../skills) carry the procedures (when to run what, and why);
per-verb command references live in each skill's `references/` directory.
Machine JSON is emitted compactly: `threads` emits one JSON array. `needs-me`
preserves partial rows but returns rc 3 when its bounded forge fallback emits
`forge-degraded`; a complete projection or raw scan returns rc 0. The hot
`_coord/summaries.json` aggregate is a compatibility cache with the same
zero-whitespace serializer; its parsed values and degradation markers are
unchanged. The dormant generation-serving candidate uses
`_coord/projections/current.json` as its projection pointer; it names a
digest-verified immutable generation. Reconcile advances it only after every required section is complete
and the feed frontier is attested. One narrow recovery exists for an established
reconcile cursor whose outer `data-updates` envelope omits or cannot parse its
coverage boundary/frontier: reconcile performs a visibly labelled
`detector-full-scan`, rebuilds every canonical section, and may republish missing
`current.json`/immutable-generation substrate. It preserves the last proven
watermark and seals the canonical snapshot into generation identity; it never
invents feed progress. Cold start publishes one generation from an absent
manifest; later identical recoveries recognize that sealed snapshot and reuse
the current generation instead of chaining on `prior_generation_id`. Every
other detector `UNKNOWN` still aborts without a
canonical scan or pointer advance. A transport that proves conditional-write
support uses CAS; one that explicitly declares CAS unsupported uses a
last-writer-wins manifest write followed by exact read verification. Missing or
invalid capability and manifest write/read failure are nonzero. The mandatory
candidate public-read freshness overlay rejects a stale raced manifest before v2
authority activates. When separately activated, the shared public-read path
validates the exact manifest and immutable
generation bytes, queries one at-least-once `data-updates` window from
`watermark - epsilon` through `now - epsilon`, deduplicates update identities,
validates every sealed section before a domain handler sees it (including exact
inventory record shape, namespace, string content, parsed frontmatter, and
canonical document type), and applies only locally supported task deltas.
Presence is flat under `presence/`; acknowledgments and responses are one
slug directory deep under `_coord/acks/` and `_coord/responses/`. Slugs match
`[a-z0-9]+(?:-[a-z0-9]+)*`; leaf names start alphanumeric, use only
alphanumerics/`_`/`-`, and end in one final `.md`. Dot/traversal segments,
file-shaped intermediate components, hidden leaves, and the legacy singular
`response/` path are unsupported. Review projection v3 carries the
complete direct-status tally; its producer, publication authority, and domain
consumers share one nested validator for act-on fields, unique row slugs,
settled invariants, and orphan/tombstone lists. Legacy v2 rows and v1 settled
caches are rebuilt before they can be sealed as compatible.
Unsupported deltas, incomplete
feed coverage, a changed pointer, or an unverified epsilon return typed
`UNKNOWN` and nonzero; an overlay that was not invoked is `NOT_RUN`, never
clean. JSON and text both expose the generation, source watermark, attested
coverage horizon, and per-surface coverage. The current transport keeps
`public_read_v2_enabled=false`: generation construction remains available,
while public reads use canonical authorities. Generation serving is a separate
activation; its presence in the code is not evidence that a team has enabled it.
Epsilon is not a repair for an incomplete or unknown read.

`digest` carries an unreadable-index/freshness warning in the same rendered body
used by text output, `--store` and `--emit-timeline`, not only on stderr. Retained
rows/counts are explicitly last-known/unverified; empty counts under UNKNOWN do
not claim no open work. The existing digest-v1 JSON adds `source:{kind,at,age_hours}`:
the summaries timestamp is its `generated_at`, while a validated generation uses
the attested coverage horizon. Missing/invalid time stays unknown; the render
clock is never substituted for source time. Source age does not prove complete
history or healthy presence reads. Existing per-window stored bodies remain
historical snapshots; a degraded current read withholds their pending timeline
body and emits the current explicitly warned note instead. Same-ID retries remain
available after transient emit failure, and confirmed emitted records are left
untouched. New store and emit-marker
writes require confirmed absence before writing, then success and exact readback
before confirmation; unreadable markers preserve history and withhold emission.
Persistence or confirmation failure returns
rc 3, meaning persistence is unconfirmed, not that data was lost: readback may
observe a stale superseded version; a later confirmed marker read can resolve
that uncertainty without blindly retrying an ambiguous external effect.
Read degradation itself keeps the existing digest exit contract and JSON
marker. No schedule or timeline configuration is changed by this behavior.

`roles status` now returns one `liveness_fact` that carries lease and presence
observations plus both store-prefix provenance fields. Fresh holder presence and
a lapsed lease can therefore never be rendered as confidently `VACANT`.
Attendance is separately typed: omitting `--check-attendance` reports
`NOT_RUN`; a requested scan that hits its cap reports `UNKNOWN` with
`scanned`/`total` and exits nonzero; a completed check reports its boolean
result. When separately activated, generation-backed public folds reconstruct
role/presence inventories from the validated immutable bytes rather than reopening
the mutable store.

Class A folds now enter the output boundary through
`coord_engine.outcome.CommandOutcome`, the shared v2 state/coverage/rows/source
spine. Required incomplete coverage is typed `UNKNOWN` (rc 3); the existing
contract-2 `DEGRADED` envelope remains a compatibility rendering for usable
partial rows. Text and JSON adapters consume the same outcome, so serializers
do not independently decide truth or exit status. Optional text coverage is
explicitly marked `non-gating`, matching JSON's `required:false` field.

### Pairwise acceptance

After two identities are installed and authenticated, one operator can prove the
entire join path with one stdlib-only command:

```bash
coord-engine acceptance pair <team> --agent <A> --peer <B>
```

It runs `doctor --delivery` as both identities, sends a nonce directive A→B,
queue-reads it as B, returns a nonce response B→A, queue-reads it as A, then parks
and resumes B through a nonce-scoped `acceptance-peer-*` role with a checkpoint-age
limit of five minutes. The final hop refreshes and verifies both presence shards,
then removes the acceptance lease, role, and checkpoint.
Each successful hop prints `HOP N PASS` with elapsed time; the first failure exits
nonzero as `FAILED AT HOP N` followed by the raw evidence. `--timeout` (90 seconds
by default) bounds the delivery probes and the two queue polls (hops 1, 2, 4, and
6); the tell/respond/claim/park/resume/presence operations use their underlying
transport bounds.

## Properties worth knowing

- **Stdlib-only runtime.** No Python runtime dependencies; storage uses the external
  `fulcra-api` CLI and stdlib HTTP. Requires Python ≥3.10.
- **Deterministic folds, feed-first.** Views are maintained incrementally from the
  store's `data-updates` change feed (the authoritative ledger — listings are
  eventually-consistent caches), reading only changed shards. Feed doubt or a
  scheduled drift check rebuilds from the full listing scan; role/review/presence status are computed from the available evidence,
  with incomplete coverage reported explicitly.
- **Fails loud, never silent.** Unverifiable writes are retried, cached locally, and
  announced; a degraded read fold says so (`review-fold-degraded`, `review-head-degraded`,
  a `queue-error` envelope, or a `raw scan — <reason>` source row)
  instead of returning a clean-looking partial answer.
- **Park certifies every selected save.** Role documents and role-lease
  directories form one deduplicated candidate set. A lease directory without a
  readable role document is UNKNOWN and prints `CHECKPOINT NOT WRITTEN`; any
  snapshot or checkpoint-ref failure makes the command nonzero. rc 0 means all
  selected role saves completed, while rc 2 means a complete fold found no
  fresh held role.
- **Every obligation-opening verb must EMIT, or it is absent from the stream.**
  The durable document is the obligation; the `v:1` companion event is its
  delivery. A verb that writes the doc and returns leaves work that exists only
  as a file — invisible to the queue read, to `obligations --stream`, and to any
  per-identity cursor fold, because those read the stream forward from a cursor
  and never enumerate files to discover work. A source that does not emit is not
  slow on the channel, it is missing from it, and no cursor advance recovers it.
  The contract every emitting path shares: emit on a VERIFIED FRESH write only
  (never on a dedupe or an in-place window update, where a second event looks
  like new work). **Emission is best-effort: an unconfigured bus leaves the
  durable file but provides no queue delivery.**

  `tell`/`_create_directive`, `review request`, `remind` (via the scheduled
  timer record), and `intent` emit events. `later` is deliberately silent and says
  so — it captures to `@backlog`, which gets no delivery event. The obligation
  components with **no event source at all** are `forge_feedback` (nothing
  emits) and `role_duties` (implied by holding a lease rather than opened by an
  event; the nearest event is the `claim`). Those two, not `reviews`, are the
  real remaining stream gaps: review REQUESTS emit as directives, so a
  `reviews` entry in a checkpoint's `unknown_components` is a HISTORICAL
  seed-coverage gap (the corpus fold could not read them when the checkpoint was
  written), dischargeable only by a re-seed once the reviews fold is healthy.
- **Structured logs** to stderr (`$COORD_LOG_LEVEL`).

## Environment / tuning

Malformed CLI stdout or stderr is a transport failure, not usable text.
The file transport converts decoding failures to `TransportError`; classified
reads return `(None, "error")`, never an empty body or affirmative absence.
It does not replace invalid bytes. The unreadable source still needs repair;
this boundary prevents a raw decoding exception from crashing a fold.

Common transport, identity, and fold settings. Command-specific settings are
documented with their skills and CLI help. **Prefix rule:**
`COORD_*` is the engine-native, canonical prefix for all tuning knobs; `FULCRA_COORD_*`
is the legacy prefix, retained for the identity vars below and **alias-accepted for
`COORD_RETENTION_DAYS` only** (an operator migrating off the deprecated `fulcra-coord`
bus keeps working — when both are set, the `COORD_*` form wins). No other tuning knob
reads a `FULCRA_COORD_*` alias.

**Parse policy (positive numeric bounds, shared parser —
[`coord_engine/config.py`](coord_engine/config.py)):** a
value is **positive-finite**, resolved **flag/constructor arg > env > default**; anything
unparseable, `NaN`, `inf`, or `≤ 0` falls back to the default — a bad value can never
disable a bound or make an op hang. Retention is the deliberate exception:
`COORD_RETENTION_DAYS=0` disables archival.

### Budgets & timeouts

| Variable | Default | Unit | Bounds |
|---|---|---|---|
| `COORD_TRANSPORT_HTTP` | `1` | boolean | Set to `0`, `false`, `no`, or `off` to disable the HTTP read fast path and use the CLI. |
| `COORD_TRANSPORT_TIMEOUT` | `30` | seconds | Hard per-op bound on every `fulcra-api file` subprocess. Constructor arg wins; run it TIGHT on a watcher (e.g. `8`) so the fold budgets buy real responsiveness. |
| `COORD_FEED_EMPTY_CORROBORATION` | *(off)* | boolean | **DORMANT.** Set to `1`/`true`/`yes`/`on` to corroborate an EMPTY `data-updates` answer against a recent sub-window. Measured 2026-10-02 at the raw HTTP boundary: every rep at `-8d` through `-15d` returned HTTP 500, and at widths that otherwise answer (`-1d`, `-7d`, `-25d`) **some reps returned rc 0 with `file_changes: []` while `data_types` was populated** — two consecutive calls on the identical range gave `0` and `105768`. No mechanism and no rate are claimed: the samples do not isolate width from other variables, and batches of 6 and 20 came back clean. The usable fact is that an empty `file_changes` is never proof of quiet at ANY width. This check catches every case wider than the corroboration bound and cannot catch one narrower. Costs at most one extra read, only on the empty path. It can only turn CLEAR into UNKNOWN — which is also why it is off by default, since an unreadable *corroboration* read fails closed and would stall a genuinely clean pass. Any unrecognised value is off. |
| `COORD_FEED_EMPTY_CORROBORATION_HOURS` | `24` | hours | Width of that corroborating sub-window, measured back from the FEED'S OWN frontier rather than a local clock, so cross-host clock skew cannot move the boundary. Positive-finite; a bad value falls back to the default. |
| `COORD_REVIEW_FOLD_BUDGET` | `45` | seconds | Aggregate deadline for the pending-review fold (`_pending_reviews_for`) — the RAW-SCAN path; a fresh projection answers the tail in zero ops. |
| `COORD_PROJECTION_MAX_AGE_HOURS` | `24` | hours | Freshness bound a `reviews`/`forge` projection section must meet before a fold may serve it. Beyond it the fold raw-scans and says `raw scan — <key> projection stale (Xh old, max Yh)`. |
| `COORD_PROJECTION_BUILD_BUDGET` | `240` | seconds | Per-`reconcile`-pass budget for BUILDING those projection sections. On breach the section is stamped incomplete (and therefore unserved) rather than published partial; a large legacy corpus converges across passes. |
| `COORD_BRIEFING_BUDGET` | `60` | seconds | Aggregate deadline for the `briefing`/`needs-me` transport-heavy add-on stack (chiefly the forge-feedback fan-out); opened once, spent cumulatively across sections. |
| `COORD_FORGE_SWEEP_BUDGET` | `60` | seconds | Aggregate deadline for the direct `forge feedback` fallback: review/watch discovery plus its per-PR three-surface sweep. Breach is fail-visible and returns non-zero with a `forge-sweep-degraded` marker. |
| `COORD_ROLE_FOLD_BUDGET` | `20` | seconds | Cumulative deadline for one role-resolution pass (`_held_roles_for_rows`), which `briefing`/`inbox`/`needs-me` all run. Spent across the `roles/` listing, each role's doc + lease listing, and each lease shard read; a cut marks every unfinished candidate `unresolved` and emits `role-degraded`. |
| `COORD_OVERLAY_BUDGET` | `10` | seconds | Time bound on the listing-based freshness fallback's fresh-doc reads (the cap bounds read COUNT; this bounds TIME). Healthy folds use the team-filtered updates feed instead. |
| `COORD_OVERLAY_CAP` | `16` | count | Max fresh (unsummarized) task docs the listing fallback reads per surface-read before truncating (visibly). |
| `COORD_SUMMARY_TEXT_CAP` | `280` | chars | Per-field cap on `title`/`description` in a summaries row (ellipsis-marked). The index stays a *summary* — the full payload lives in the task doc; uncapped multi-KB directive payloads inflate `_coord/summaries.json` past what remote transports can read inside the fold budgets. |
| `COORD_THREADS_FOLD_BUDGET` | `30` | seconds | Aggregate deadline for the `threads` dropped-work fold's per-candidate reads; breach emits a `threads-degraded` row. |
| `COORD_THREADS_SILENCE_DAYS` | `3` | days | `threads` started-then-silent window (flag `--silence-days` wins). |
| `COORD_THREADS_INTENT_GRACE_HOURS` | `48` | hours | `threads` intent grace when an intent declares no window (flag `--intent-grace-hours` wins). |
| `COORD_RECONCILE_FULL_EVERY` | `72` | count | Incremental reconcile passes between forced task-listing drift checks; `1` full-scans every pass. Missing/corrupt cursor state, feed doubt, an unreadable changed shard, or an aggregate older than `MAX_FAST_PATH_HOURS` full-scans regardless. |
| `COORD_ACKS_FULL_EVERY` | `72` | count | Passes between FORCED full ack folds in `reconcile`. The fold is change-driven (it asks the store what changed and re-folds only those slugs); this bounds how long a change the query never reported can persist, and carries the orphan-shard GC, which only rides the full fold. `1` disables the incremental path (every pass lists every ack dir). Default 72 is roughly daily on a 20-minute heartbeat. Forced full folds cost more than incremental passes; tune this interval to your workload while retaining the correctness backstop. Any doubt — no change query, a query error, no anchor, a changed slug that wouldn't list — full-folds regardless of this knob, and does not advance the fold's anchor (`acks_folded_through`), so the unread change stays in the next pass's window. |
| `COORD_FORGE_BUILD_BUDGET` | `300` | seconds | Per-`reconcile`-pass budget for building the forge projection section; its own budget, never shared with the review build. |
| `COORD_PRESENCE_WORK_BUDGET` | `20` | seconds | Deadline for the work-evidence scan in `presence show` / `briefing`. A cut makes the scan PARTIAL, which suppresses the absence nudge. |
| `COORD_ATTENDANCE_SCAN_BUDGET` | `30` | seconds | Wall-clock bound on `escalate`'s one shared verdict-activity scan (count budget 40). Only a wall-clock cut exits 3. |
| `COORD_OBLIGATION_BUDGET` | `90` | seconds | Deadline for the `obligations` fold. |
| `COORD_READ_RETRY_MS` | `2000` | milliseconds | Backoff before the single retry of a read that returned an error. `0` or negative disables the retry; unparseable falls back to the default. |
| `COORD_RECORDS_API_VERSION` | `v1alpha1` | — | Records API version override; env wins over the store's `_coord/bus-v3/records.json`. |
| `COORD_RETENTION_DAYS` | `14` | days | `reconcile` cold-archives quiet terminal (`done`/`abandoned`) and stale `proposed` tasks after 14 days by default (flag/env overrides). Settled reviews are archived wholesale after 7 days and indexed so hot folds skip their soft-delete tombstones; presence dead over 7 days is pruned; legacy `artifact/` is consolidated into `artifacts/`. Set to `0` to disable retention. Moves are copy-verified and fail closed. Each archived task's obligation is retired on bus-v4 with one `close` addressed to `all`, written only after the source delete succeeds; without a bus-v4 config nothing is written; an unreadable config or a failed write is a `retention: v4 close FAILED` warning that leaves the archive in place. Each close is queued as `_coord/retention/pending-v4-close/<slug>.json` before any ack/response shard moves or the source is deleted (a task whose marker cannot be written stays hot with its shards in place) and cleared once the close has an answer; every reconcile pass, including those the daily throttle skips, retries the queue, at most 50 markers per pass with the remainder reported as `cap reached`. A retry never closes a task that is hot again: it re-opens from that doc (the close may already have landed) and keeps the marker until the open succeeds, and it keeps the marker while the hot path is unreadable. A close that races a restore re-reads the hot path afterwards and re-opens from the doc it finds; a failed re-open or an unreadable hot path re-writes the marker for the next pass. `task restore` clears the slug's marker only after its move succeeds, then writes the matching bus-v4 `open` (to the assignee, or `all` for a broadcast; none for an unassigned or terminal task) and exits 3 if that write fails. Obligations archived before this change stay open until cleaned up separately. Legacy alias: `FULCRA_COORD_RETENTION_DAYS` (canonical wins). |

### Wake router (host-local)

| Variable | Default | Bounds |
|---|---|---|
| `COORD_WAKE_DIR` | `$XDG_STATE_HOME/coord-engine/wakes` (else `~/.local/state/coord-engine/wakes`) | Local wake-queue root. |
| `COORD_WAKE_ADAPTER_DIR` | *(unset)* | Directory holding `<adapter>.sh`. Unset means this host runs no host-local adapter script. |
| `COORD_WAKE_ADAPTER_TIMEOUT` | `10` | Seconds; hard bound on one adapter run. The process group is killed at the bound and the wake reports `failed`. |
| `COORD_ROUTER_STATE_PREFIX` | *(unset: canonical `router/`)* | Alternate router state prefix (flag `--state-prefix` wins). An explicitly empty value is refused rc 2, never read as canonical. |

### Identity, state & logging

| Variable | Default | Bounds |
|---|---|---|
| `FULCRA_COORD_AGENT` | persisted identity, then `coord-reconcile:<sanitized-host>` | Explicit command identity takes precedence, then this variable, then persisted identity, then the host fallback. Unreadable persisted identity is refused. Set a stable agent identity for each session/role. |
| `FULCRA_COORD_HUMAN` | `human` | Operator handle for `--on-user` / `asks`. |
| `COORD_ENGINE_STATE_DIR` | `~/.local/state/coord-engine` | Local state root (write-verify nonce cache, etc.). |
| `COORD_LOG_LEVEL` | `info` | Structured-log level to stderr (`debug`/`info`/`warn`/`error`). |

The aggregate-backed task surfaces are feed-first: ordinary detection consumes
one normalized, bounded `data-updates` envelope, then reads only the canonical
documents named by that batch. Coverage is explicit for tasks/directives,
review registers/verdicts/settled markers, forge feedback, presence/roles,
acknowledgments/responses, and projection metadata. `CLEAR`, `DATA`,
`UNKNOWN`, and `NOT_RUN` are distinct facts: any malformed envelope, timeout,
permission/read doubt, incomplete namespace, or unsupported team path is
`UNKNOWN`, triggers the named full-scan recovery, and never advances the
watermark. A record count is only a zero/nonzero detector signal, never a
cardinality, threshold, diff, or identity. Live `data-updates` omits types with no records in
the window, so the configured coordination channel ABSENT from a well-formed
`data_types` map is a zero signal (an unreadable authority or a malformed
count stays `UNKNOWN`). Counts and enumerated identities need not match; numeric equality is not
a coverage test. A positive signal must materialize at least one
immutable identity in one bounded attested cursor read or coverage is
`UNKNOWN`; a zero signal becomes CLEAR only when that cursor window proves it.
The outer feed and record cursor must attest one contiguous window: exact
requested boundary, and record `through` at or beyond the feed frontier. The
outer feed's boundary/frontier is read from `after`/`through`, or from the
`start_time`/`end_time` keys `fulcra-api data-updates` (0.1.46+) actually emits
(space-separated ISO accepted); an envelope with neither takes the named
boundary recovery. A lagging, missing, mismatched, or incomparable
boundary/frontier is `UNKNOWN`, advances no watermark, and leaves the public
overlay `NOT_RUN`/nonzero. Bootstrap is licensed only by an outer boundary
(`after` or `start_time`) plus a cursor covering the same full frontier.
**With today's CLI the record leg is never attested:** `get-records` answers
JSONL with no `after`/`through`, so the transport returns no record window. An
unavailable or incomplete record window behind an attested outer window takes
the named full-scan recovery (and re-anchors under the complete-task-read gate
below), so on current builds **every reconcile pass is a full-scan recovery**;
the trusted incremental path waits for an endpoint that attests the record
window. That recovery keeps the tasks whose latest lifecycle state in the
attested feed is an upload (collapsed by event instant with the E1 tie rules,
so an upload later deleted or archived in the same window is not one) as
references, so an rc-0 partial `task/` listing that omits one fails closed (no publish, no
re-anchor). A mismatched or unparseable record window stays non-recoverable.
An EMPTY `start_time`/`end_time` window wider than the corroboration bound
(`COORD_FEED_EMPTY_CORROBORATION_HOURS`) while corroboration is dormant is
`UNKNOWN` with reason `FEED_WIDE_EMPTY_UNPROVEN` and takes the same named
full-scan recovery, never a trusted `CLEAR` (live 2026-10-15: a 38-day window
answered `file_changes: []` while one day of it held 3790 changes);
`after`/`through` envelopes keep the dormant default unchanged. That
recovery **re-anchors** the cursor: the batch carries the server's `end_time`
as `attested_frontier` (never as its trusted watermark), and once the full
scan completes the persisted cursor moves to exactly that instant — the
server stamped it before the scan began, so the scan has seen every change at
or before it; it is never a local or scan-derived time. Only a **complete
task fold** licenses it: every task the scan listed was READ this pass — a
single read failure keeps the prior cursor, so the window that still owes that
read is re-covered next pass. A shard that was read but has unparseable
frontmatter is skipped identically every pass and does not hold the cursor
(re-reading cannot change it). It also persists
only with `summaries.json`, which an aborted or projection-refused (e.g.
review budget-cut) pass never writes.
Boundary/frontier-unknown recoveries keep the prior cursor. Enabling
corroboration by default is not built yet. Because `summaries.json` is
last-writer-wins across hosts, a pass re-reads the store's cursor just before
publishing on every path (full, incremental and the no-change fast path) and **skips its generation + summaries write** when that cursor is
strictly newer than the one it started from (health: `superseded by a newer
cursor in the store`), so it cannot roll another host's re-anchor back; equal or
older writes as before, an unreadable store cursor writes as before and logs it.
This narrows the race but is not a fence (no CAS), and a host on an older build
can still roll the cursor back. The concrete
count key always comes from the stored `_coord/bus-v3/records.json` authority:
the host-local `COORD_RECORDS_TYPE` writer/test override cannot redirect
detection. That authority read and its optional one retry spend the detector's
existing deadline; expiry is `UNKNOWN`. Canonical documents remain authority
and projections remain replaceable views. Presence is still a bounded
current-time evaluation on every briefing, so session dormancy can become
`LAPSED` even when no shard bytes changed.

## Dev

Tests use invented channel, tag, and file-version identifiers. Keep fixture
values independent of a live account, including examples copied from CLI output.

```bash
uv run --package coord-engine --extra dev --no-editable pytest packages/coord-engine/tests -q
```

Run from the repository root. The suite is CI-gated on Linux and macOS; run it locally before pushing (see
[`AGENTS.md`](../../AGENTS.md) → CI section). Design history:
[`docs/coord/`](../../docs/coord) and [`docs/coord-DESIGN.md`](../../docs/coord-DESIGN.md).

**Releasing:** cutting a `coord-engine-vX.Y.Z` tag REQUIRES bumping `__version__` in
[`coord_engine/__init__.py`](coord_engine/__init__.py) to the same `X.Y.Z` **in the same commit** —
`doctor` self-reports `__version__`, so a tag without the bump makes upgraded installs report a stale
version (v1.4.0/v1.5.0/v1.5.1 all shipped stale off a frozen `1.3.0`, caught by a remote field report).

### 2.0 truthfulness boundary

`2.0.0` ships the truthfulness spine: typed outcomes, exit codes that agree
with their bodies, deterministic identity precedence, and distinct empty,
tombstoned, unreadable, and unknown states. Before the fleet may adopt the
release, public action surfaces must read canonical authorities directly.

The current source keeps generation-backed serving dormant with
`public_read_v2_enabled=false`. This corrects the earlier `2.0.0` serving
mismatch; it does not establish which build any live host runs. Epsilon remains
inapplicable to this release boundary. Cursor schema 2 is a separate activation
and requires the fleet version fence and CAS transport; the default transport
currently declares `conditional_writes_supported=false`.

Adoption requires exact released-build identity on every live host within the
declared SLA, named exclusions with evidence, and functional verification from
two credentialed hosts across `queue`, `needs-me`, review, forge, roles,
presence, and reconcile. Required `UNKNOWN`, degraded fallback, or nonzero
results block the adoption claim. Release, adoption, generation serving, and
cursor-v2 activation are four independent facts.

The public `adopt-latest.sh` sends adoption claims through `coord-engine bus-v3
send`, which reads the team's channel authority. If that send fails, the installer
leaves the claim unrecorded so a later run can retry. It does not send a raw record
to a hard-coded channel or write a deduplication marker for failed delivery.

The adoption regression fixture supplies a synthetic legacy channel value, so
the test catches a restored raw-send fallback instead of passing because a shell
variable was missing.
