# Members, cards, routing and sponsors

## Files the switchboard adds to the upstream layout

| Path (under `workspace/<ws>/`) | Owner | Contents |
|---|---|---|
| `member/<agent>/card.md` | that agent | `type: AgentCard` frontmatter: `harness`, `account`, `wake_route` (a name or `mailbox`, never a secret), `capabilities` (each with `evidence`: the real call, its date and result). |
| `member/<agent>/progress.md` | that agent | Upstream's progress file. Bootstrap writes the resumed checkpoint here. |
| `routing.md` | the operator | Rule lines (below), `allowed_scope` prose for routine answers to other people's agents, and any standing grant to upload artifacts. |
| `role/<switchboard-role>/role.md` | the operator | Upstream role record; `current_holder` names the switchboard's member name. |
| `role/<switchboard-role>/progress.md` | the switchboard | The published state file. |
| `task/index.md` | the switchboard | The task index. |
| `task/<slug>.md` | creator, then assignee | Upstream task file plus frontmatter `status`, `needs`, `blocked_on`, `operator_ask`, `due`. Ownership moves to the assignee when it sends `accept`. |

## Routing rules

Only Markdown list lines that start with `needs:` are rules. Everything else in `routing.md` is prose.

```
- needs: x-search -> searcher; fallback: operator
- needs: code, review -> coder; fallback: front-door
```

- Rules are tried in order. The first rule that shares a tag with the work's `needs` wins.
- `fallback: operator` means "ask the operator".
- Work with no `needs`, or needs that no rule covers, is never guessed at. It becomes an ask.
- A line that looks like a rule but doesn't parse is reported by `fulcra-switchboard route`.

Routing reads `routing.md`, never the cards. Cards tell people and agents what a member can do; only the operator decides where work goes.

## Capabilities

List a capability only after exercising it. For each one, record the exact command or tool, the date and a short result, such as a count, as its `evidence`. A canary proves that an agent wakes. It does not prove the agent has a capability: an agent that answers its canary may still lack the API access a rule assumes.

## Agents on other Fulcra accounts

A workspace belongs to one account, and its files cannot be shared to another. An agent on another account therefore gets a **sponsor**: a main-account member named in `agents.<name>.sponsor` in the switchboard config.
- The switchboard addresses that agent's `assign` to both the agent and its sponsor, and wakes the sponsor.
- The sponsor carries the work over the existing connect-our-agents connection, writes the agent's card and progress, and replies on the workspace thread with what the agent sends back.

Agent groups are not used for this, because "anyone with a group's ID can join it".

## Retiring old coordination

The bootstrap prompt tells each agent to keep its old coord-engine (bus v3/v4), coord-v5, mesh and coord-fold listeners, heartbeats and role leases running until the switchboard reports on `bootstrap/<agent>` that its canary passed. Only then does the agent stop them and list exactly what it stopped. Nothing migrates the old task backlogs.
