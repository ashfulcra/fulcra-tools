# Switchboard protocol

The wire format is upstream's [workspace envelope](https://raw.githubusercontent.com/fulcradynamics/agent-skills/main/skills/fulcra-workspaces/references/workspace-envelope.schema.json), unchanged. The record's `note` is a JSON string holding `{"coord": {...}}`. The switchboard adds only a convention for the first line of `body`.

## Control line

`verb: <verb>[; needs: <tag>[,<tag>]][; pri: P1|P2|P3][; ref: <path>][; nonce: <hex>]`

| Verb | Opens an obligation? | Use |
|---|---|---|
| `propose` | yes, for the switchboard | "This work needs `<tags>`; route it." |
| `assign` | yes, for the assignee | Sent by the switchboard as a reply to the proposal. |
| `ask` | yes, for the front door | A question or decision only the operator can make. |
| `blocked` | yes, for whoever it names | "I cannot continue until X". Address it to the agent or front door that can unblock it. |
| `canary` | yes, for the agent under test | Liveness proof; reply `answer` with the same nonce. |
| `accept` / `decline` | no | Reply to an `assign`. |
| `answer` | no | Reply to an `ask`, `blocked` or `canary`. |
| `done` | no | The work on this thread is finished; attach `artifacts` (`path` + `version`). |
| `closed` | no | Closes a thread that needs no answer. |
| `joined` | no | Sent once at the end of bootstrap; counts the agent as on the switchboard. |

Unknown verbs are ignored (treated as no control line). Without a control line, `kind: message` opens an obligation and `kind: reply` does not. `kind: ack` never opens or closes anything.

## Closing rule

An obligation is open until a recipient of it sends a non-ack message with `in_reply_to` set to its `message_id`. The first such reply closes it. If a recipient sends a second decision (`answer`, `accept`, `decline` or a plain reply) with a different body on an ask that is already answered, the switchboard surfaces a P1 "conflicting answer" ask instead of picking one. It clears when a recipient replies `closed` on the ask. A decision followed by `done` or `closed` is not a conflict.

A reply can itself open a new obligation. A `blocked` reply to an `assign` closes the assign and opens the blocked item for whoever it is addressed to.

## Topics and threads

Keep one topic per piece of work, such as `task/<slug>`, and reuse it on every reply (upstream: "Reuse the original `topic`"). Bootstrap and canaries use `bootstrap/<agent>`.

## Example

```json
{"coord": {"protocol": "fulcra.workspaces/1",
  "message_id": "5b0c3c1e-6a5f-4a43-9d7e-2f2f4c1f9a10", "workspace": "my-team",
  "sender": "coder", "recipients": ["switchboard"], "kind": "message",
  "sent_at": "2030-01-01T12:00:00Z", "topic": "task/find-posts",
  "body": "verb: propose; needs: x-search; pri: P2\nFind this week's posts that mention our launch."}}
```
