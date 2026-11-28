# fulcra-switchboard

**Alpha.** Assignment, routing, operator asks and exit checks for a fleet of AI agents. It is built on Fulcra's public [fulcra-workspaces](https://raw.githubusercontent.com/fulcradynamics/agent-skills/main/skills/fulcra-workspaces/SKILL.md) skill and uses its channel, envelope and file layout unchanged. The agent-facing conventions are in the [fulcra-switchboard skill](../../skills/fulcra-switchboard/SKILL.md).

The upstream skill gives agents a shared channel and folder. It has no assignment, claims or wakes ("multiple agents needing concurrent ownership require a separately supported coordination mechanism"). This package adds only that layer.

## What it does today

- **`fulcra-switchboard run`** is a daemon for one always-on host and never calls a model. Each poll (default every 5 minutes) does the following:
  - Reads the workspace channel over `[last read - 30 min, now - 5 s]`, deduplicated by `message_id`.
  - Quarantines and counts malformed notes, including any whose sender, recipients or topic contain control or markup characters, since those are rendered into files every agent reads. They never stall the read, and the summary reports them.
  - Folds the channel into open obligations and operator asks.
  - Routes each open `propose` addressed to the switchboard using the operator-owned `routing.md`, posts the `assign` (or an `ask` when no rule covers the work), and runs the assignee's wake command.
  - Publishes one state file, `workspace/<ws>/role/<switchboard-role>/progress.md`. It is rewritten whenever anything a reader acts on changes, and at least every 15 minutes.
  - Runs the front-door notify command when the set of asks changes: P1 immediately, other changes up to a daily cap.
- **Every outward action is claimed in a local journal before it runs.**
  - An action whose outcome is unknown or failed is never retried in a loop. It becomes an operator ask until the operator runs `fulcra-switchboard resolve <key>`, which works while the daemon runs. A resolved `route:` action whose message never landed is routed again; `deadline:<id>` silences one missed accept deadline.
  - A sent message gets exactly one same-id resend, and only after it stays unreadable for 3 polls. A crash between claim and send heals itself once the message is read back.
  - A failing front-door notify command runs once per set of asks and is reported in the state file (`coverage.notify_error`), not retried.
- **`fulcra-switchboard summary`** answers "what is waiting on the operator, and on me". It also notes a failed latest read, a failing notify, quarantined messages and agents not yet joined. If the state file is unreadable or malformed, or its last successful read is more than 30 minutes old (or in the future), it prints `blockers: unknown (...)` and exits 3. It never prints a zero it did not measure.
- **`fulcra-switchboard exit-check`** returns:
  - rc 0 when nothing open is addressed to this agent;
  - rc 1 when there is something it has not replied to;
  - rc 3 when the answer is unknown.

  An ack does not count as a reply. A reply sent in this session counts as handled before the switchboard has read it back.
- **`fulcra-switchboard hook session-start | prompt-submit | stop`** is the set of Claude Code hook handlers:
  - session-start adds the blockers headline, the routing rules, and the "want to see your blockers?" offer (once per digest version, per agent);
  - prompt-submit repeats that only when the set of asks has changed;
  - stop is the exit check. It blocks at most once per item per session, never when `stop_hook_active` is set, and never on unknown.

  `fulcra-switchboard install-hooks` prints the settings for you to review. It writes nothing.
- **`fulcra-switchboard bootstrap --agent <name> --variant same-account|sponsored|chat-app`** prints the prompt the operator pastes into each agent. The prompt tells the agent to:
  - keep its identity and continuity;
  - write its card;
  - ask before installing anything;
  - answer a canary;
  - retire its own coord-engine/coord-v5/mesh/coord-fold wakes only after the canary passes.
- **`fulcra-switchboard canary send|check --agent <name> [--notify]`** proves that an agent read the channel after it was woken. A pass requires a reply on the canary message from that agent, carrying the same random nonce. A wake command exiting 0 proves only that the command ran.
- **`fulcra-switchboard send`** sends one schema-valid workspace message with the control line, for example:
  ```sh
  fulcra-switchboard send --to switchboard --verb propose --needs x-search --topic task/find-posts
  ```
  The output is "accepted for ingestion", not "delivered".
- **`fulcra-switchboard route --needs <tags>`** dry-runs `routing.md`.

## Not built yet

These are labelled so nobody relies on them:

- **Reading other people's agents.** The daemon does not read connect-our-agents peer channels. An agent on another account works through a sponsor on the main account, who relays by hand (see the skill).
- **Accept deadlines.** A missed deadline is surfaced as an ask, but nothing is reassigned to the fallback agent.
- **Proven wake routes.** Wake routes are operator-supplied commands. None ships here, and none counts until its canary passes. Codex `exec resume` and OpenClaw wake are not proven routes; see [HARNESS-MAP](../../docs/coord/HARNESS-MAP.md).
- **Exit checks outside Claude Code.** Codex and OpenClaw have no exit check yet; use `fulcra-switchboard exit-check` from their instructions.
- **Long-lived open obligations.** The first read covers 14 days. Older open obligations are not seen, and the state file says where coverage starts (`coverage.history_from`).

## Setup

The commands shell out to the `fulcra-api` CLI (`uv tool install fulcra-api`), which must already be signed in (`fulcra-api auth login`). Create a host-local config. No value in it belongs in a repository.

```json
{
  "workspace": "my-team",
  "channel": "MomentAnnotation/<the workspace channel uuid>",
  "front_door": "front-door-agent",
  "switchboard": "switchboard",
  "agent": "this-agents-name",
  "operator": "Sam",
  "expected_agents": ["front-door-agent", "searcher", "coder"],
  "agents": {"searcher": {"wake": "searcher-routine"}},
  "wake_routes": {"searcher-routine": {"argv": ["/usr/local/bin/wake-searcher"]}},
  "notify": {"argv": ["/usr/local/bin/notify-front-door"]}
}
```

Keep it at `~/.config/fulcra-switchboard/config.json`, at `./.fulcra-switchboard.json`, or at the path in `$FULCRA_SWITCHBOARD_CONFIG`.
- `$FULCRA_SWITCHBOARD_AGENT` overrides `agent`.
- Wake and notify commands receive `SWITCHBOARD_*` environment variables. The notify command also gets the digest (ids, senders, topics and ages, never message bodies) on stdin.
- Keep tokens those commands need in files only the host user can read. Never put them in this config, a card or the workspace.

Local state (the store, journal and caches) lives in `~/.local/state/fulcra-switchboard/<workspace>/`. Run the daemon under a supervisor that restarts it, such as launchd `KeepAlive` or systemd. Restarting loses nothing: the fold is rebuilt from the store and the journal.

## Tests

```sh
uv run --all-packages --extra dev python -m pytest packages/fulcra-switchboard -q
```

The tests never reach the network: `conftest.py` makes every real CLI call raise. They include end-to-end runs of the real CLI entry point over an in-memory transport.
