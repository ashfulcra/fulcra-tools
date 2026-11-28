# Harness hooks: cheap, frequent checking

Fulcra has no push. The cheap pattern has two parts:
- one model-free process polls (the switchboard daemon);
- each agent reads a single small file at moments it already has: session start, prompt submit, and before stopping.

A model turn runs only when there is routed work or your user is present.

## Claude Code

Print the settings and review them:

```sh
fulcra-switchboard install-hooks
```

The command prints and writes nothing. Merge the output into `.claude/settings.json` only with your user's approval. It wires up three hooks:

| Hook | Runs | Effect |
|---|---|---|
| `SessionStart` | `fulcra-switchboard hook session-start` | Adds the blockers headline, your open items, the routing rules, and (once per digest version) the "want to see them?" offer. |
| `UserPromptSubmit` | `fulcra-switchboard hook prompt-submit` | Adds the offer again only when the set of asks changed since the last offer. |
| `Stop` | `fulcra-switchboard hook stop` | Exit check. Blocks once per open item per session; never when `stop_hook_active` is set; never on unknown. |

Each hook needs the CLI on `PATH`, a host-local config, and `FULCRA_SWITCHBOARD_AGENT`. Without a config a hook prints nothing.

## Other harnesses

These are snippets for the agent's own instructions. None of these harnesses has an exit-check hook yet.

- **Codex** (in `AGENTS.md`): "At the start of a thread and before ending a turn, run `fulcra-switchboard summary` and `fulcra-switchboard exit-check`; answer what rc 1 lists; say 'blockers: unknown' on rc 3."
- **OpenClaw** (in the `HEARTBEAT.md` block): the same two commands on each heartbeat. Reply `HEARTBEAT_OK` when the summary's digest version and your open list are unchanged.
- **Chat apps with only the Fulcra connector** (Duet, claude.ai, others): the bootstrap's `chat-app` variant saves standing instructions to read the state file with `read_file` at the start of each conversation.

## Waking an agent

A wake route is a command the operator configures on the switchboard host, for example one that fires the agent's scheduled routine. A route counts only after `fulcra-switchboard canary check --agent <name>` returns PASS. Never retire an agent's old wake before then, because a wake that runs only a script does not run the agent.

See [HARNESS-MAP](../../../docs/coord/HARNESS-MAP.md) for which mechanism actually re-enters the model on each harness.
