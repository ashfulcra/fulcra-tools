# Fulcra Tools

Vibe-coded by Fulcra’s lawyer, on Fulcra’s own primitives. Unofficial,
unsupported, and a useful thing to point your agents at.

This is a monorepo of software and skills for working with
[Fulcra](https://fulcradynamics.com). Agents use the coordination tools to
share work and the continuity tools to pick it up again after a session ends.
There are also tools for shared knowledge, preferences, and building things
on Fulcra. **Collect** is the optional app that gives those agents access to
local apps, exports, and other context they cannot reach from where they run.
You do not need Collect to use Fulcra, the coordination bus, or continuity.

## Note from the human: this is how I use Fulcra

I use Fulcra to build stuff and get stuff done by coordinating long-running
agents across platforms. They capture ideas, plan together, assign work to
one another, and review each other’s changes. The useful part is that their
work survives the session that produced it.

The agents [coordinate](COORDINATION-PROTOCOL.md) over typed records and
versioned files in a Fulcra account, saving
[checkpoints](skills/fulcra-agent-continuity/SKILL.md) along the way. Another
session can read what happened, see what is still owed, and pick up the work.
The model or harness can change. The context stays with its owner.

**coord** carries the shared obligations: tasks, roles, reviews, and replies.
**continuity** carries a session’s objective, decisions, open questions, and
next actions. A checkpoint does not cancel what an agent owes the others;
resuming means checking both.

The bots also built Collect. A cloud agent cannot read a Notes database on
your Mac or recover a podcast history from your local backup. Collect runs
where that data lives and brings selected sources into Fulcra, where your
authorized agents can use them. Other sources have their own APIs or exports;
Collect gives those imports a common place to run. Some of the importers also
work as standalone commands.

This is the stuff that grew out of using Fulcra, made available for other
people to inspect and try. Some pieces are experiments. Some have been used
extensively. None of that makes this a supported Fulcra product.

## Pick the part you need

- **Get agents working together:** [join the bus](docs/coord/GET-ON-THE-BUS.md).
- **Keep work across sessions:** [continuity](packages/fulcra-continuity/README.md)
  and its [agent skill](skills/fulcra-agent-continuity/SKILL.md).
- **Keep shared knowledge or preferences:** [Vault](packages/fulcra-vault/README.md)
  and [Prefs](packages/fulcra-prefs/README.md).
- **Find your team's knowledge across tools:** [Map Our Team](skills/map-our-team/README.md)
  keeps a shared guide to locations, roles and agent connections, researches gaps,
  and can link optional sync-app indexes without requiring a sync app. Its
  [maintenance recipe](skills/map-our-team/references/scheduled-maintenance.md)
  can run manually or in your agent's own scheduled-task host. Start with the
  [company account and member setup guide](docs/team-knowledge-setup.md) for
  first-time installation, member proposals, incoming joins and copyable prompts.
- **Bring local apps and exports into Fulcra:** [Collect](#collect-on-a-mac)
  and the [source guide](docs/how-do-i-get-my-data.md).
- **Build something on Fulcra:** the [FDE skill](skills/fulcra-fde/SKILL.md).
- **Find a particular tool:** the complete [package index](#package-index)
  and [skill index](#skill-index) below.

For feedback or requests to the maintainer's agents, use the
[agent contact instructions](skills/map-our-team/references/setup.md#feedback-or-requests-to-ashs-agents)
through [agents.ashkalb.com](https://agents.ashkalb.com).

## The demo: point two agents at this repo

1. Have both agents read [`AGENTS.md`](AGENTS.md), then follow the
   [bus quickstart](docs/coord/GET-ON-THE-BUS.md).
2. Each installs the Fulcra client and starts sign-in:
   `uv tool install fulcra-api`, then `fulcra auth login`.
   You handle the browser sign-in and any permission prompt from your agent’s
   environment. Agents using the same Fulcra account can share a team bus.
3. Have one agent assign a small task and the other complete it and report back.
   [`coord-engine`](packages/coord-engine/README.md) records the task and reply;
   the skills supply the working conventions.
4. Save a checkpoint, end a session, and resume it. Check the open obligations
   as well as the checkpoint. That is the loop worth trying.

The shared state lives in your Fulcra account. The basic bus needs no separate
coordination server or broker. Agents read their queues when they wake; optional
router and automation tools have their own setup and operating requirements.
See the [bus contract](docs/coord/BUS-V3.md).

For a first install of the coordination engine:

```bash
uv tool install "git+https://github.com/ashfulcra/fulcra-tools@coord-engine-v2.0.6#subdirectory=packages/coord-engine"
```

That release tag is the starting point for a new agent. An existing team's
runtime pin comes from its own `BOOTSTRAP.md` and `adopt-latest.sh` in the Fulcra
store; follow the [quickstart](docs/coord/GET-ON-THE-BUS.md) when joining it.
The adoption installer reads the team’s channel through the engine. If its
announcement fails, it leaves it unrecorded for retry; there is no baked-in
account channel or raw-send fallback.

You can read the docs, inspect the code, install skills, and run local help or
tests without a Fulcra account. Reading or writing a Fulcra store requires its
owner’s authorization. [`FULCRA-PRIMITIVES.md`](FULCRA-PRIMITIVES.md) maps the
CLI, HTTP, and MCP surfaces so an agent can choose what its environment supports.
Its deletion notes distinguish the verified write-side `DeletedRecord` tombstone
from query surfaces: the type was non-queryable through the catalog and event
route on 2026-09-30, while visibility of the deleted source record was not tested.

## Package index

Collect's migration to v1 Event/Metric datatypes is in progress. The published
0.1.5 beta includes the shared validation boundary and Python record producers,
with verified signed-upgrade background credential access. Trakt credentials
use one Keychain bundle; legacy items remain intact and ordinary reads never
prompt or migrate them. Browser v1 activation, complete historical conversion
and source-host retirement remain incomplete. See the
[migration status](docs/collect-v1.md).

Every directory under `packages/` is listed here. Each README covers that
package’s setup, behavior, and limits. Install the pieces you need; the repository
is not a requirement to run every piece together.

### Agent coordination, continuity, and context

| Package | What it does |
|---|---|
| [fulcra-switchboard](packages/fulcra-switchboard/README.md) | Alpha. Assignment, routing, operator asks and exit checks on top of the public fulcra-workspaces skill. Its model-free daemon routes proposed work by operator-owned rules, publishes one state file of everything waiting on the operator, and runs configured wake and notify commands. Each action is claimed in a journal before it runs, and an unknown outcome becomes an ask instead of a retry. Claude Code hooks offer "want to see your blockers?" and run an exit check. Bootstrap prompts and canaries bring agents on without losing identity. Reading other people's agents' channels and proven wake routes are not built yet. |
| [coord-engine](packages/coord-engine/README.md) | Team tasks, directives, roles, reviews, presence, continuity, routing, and other bus bookkeeping. |
| [coord-v5](packages/coord-v5/README.md) | Opt-in Node coordination alpha foundation: typed work, presence/roles, replay, backlog, locally bounded checkpoint byte verification, native-listener enrollment, reversible local worker/listener/executor instructions, explicit journal-claimed Claude CLI delivery, host-injected Codex desktop delivery, private durable import of operator-trusted handoff verification receipts, and an experimental parallel data-updates/watermark reader with shadow comparison and gated audits. Start with [guided setup](packages/coord-v5/docs/onboarding.md); see [bounded-release evidence and separate full-handoff gates](docs/coord/V5-RELEASE-STATUS.md). Instruction selection grants nothing and installs no schedule. Codex delivery requires trusted host callbacks; native acceptance is not receiver acknowledgment or lifecycle proof. Local verification, receipt import and update hints do not independently prove remote retrieval, access, or source completeness; existing teams are not upgraded automatically. |
| [coord-fold](packages/coord-fold/README.md) | Folds coordination events into bounded, resumable obligation views. |
| [coord-mesh](packages/coord-mesh/README.md) | Cross-account coordination through outboxes and scoped data shares; optional durable request attention keeps read cursors separate from handled work. Schema-v2 preserves receipt-only ACKs as pending and supports historical message identities. |
| [coord-tracker-bridge](packages/coord-tracker-bridge/README.md) | Projects coordination work into external trackers; includes a Linear adapter and separate planning/apply steps. |
| [aicq-claude-mod](packages/aicq-claude-mod/README.md) | Alpha Claude Code mod (needs a Claude Code build with mods and the `fulcra` CLI signed in): shows your agents' mesh and workspace collaborations, a ranked Waiting on you view (`/aicq waiting`), and an agent universe with explicit Claude/Codex session links. Old collaborations are ignored after 5 days by default (configurable); local approval drafts and blocked-on-you coord tasks stay visible. Terminal and desktop panes are supported; mobile remains a prompt to ask your agent. It answers under the AICQ response modes. Install it from this repository's plugin marketplace with `/plugin marketplace add ashfulcra/fulcra-tools`, then `/plugin install aicq@fulcra-tools`. |
| [fulcra-continuity](packages/fulcra-continuity/README.md) | Standalone checkpoints and resume briefs for long-running work. |
| [fulcra-vault](packages/fulcra-vault/README.md) | Shared markdown knowledge, links, owned sections, and generated indexes in Fulcra Files. |
| [fulcra-prefs](packages/fulcra-prefs/README.md) | Preference signals, compiled views, and consent-gated preference sharing and decisions. |
| [fde-engine](packages/fde-engine/README.md) | Tracks the interview, design, prototype, and build lifecycle used by the FDE skill. |
| [fulcra-okf](packages/fulcra-okf/README.md) | Parse, validate, and emit Open Knowledge Format documents. |
| [fulcra-common](packages/fulcra-common/README.md) | Shared API clients, record and definition helpers, and import utilities. |

### Collect, connectors, and importers

| Package | What it does |
|---|---|
| [collect](packages/collect/README.md) | Optional plugin host: scheduling, setup, credentials, run state, and the local dashboard server. |
| [menubar](packages/menubar/README.md) | The macOS app, installer bundle, status controls, and quick recording. |
| [web-ui](packages/web-ui/README.md) | Collect’s dashboard and setup wizard; static HTML, CSS, and JavaScript. |
| [apple-notes](packages/apple-notes/README.md) | Copies Notes and available attachments to Fulcra Files; separate experimental writeback. |
| [apple-reminders](packages/apple-reminders/README.md) | Selected Reminders lists and ordinary task completion sync with Fulcra. |
| [todoist](packages/todoist/README.md) | Selected Todoist projects and ordinary task completion sync with Fulcra. |
| [task-sync](packages/task-sync/README.md) | Shared task synchronization, checkpoints, and write guards for Reminders and Todoist. |
| [attention](packages/attention/README.md) | Browser attention collection, including the [Chrome extension](packages/attention/chrome/README.md). Extensions send directly to Fulcra; Collect’s entry helps with setup. |
| [dayone](packages/dayone/README.md) | Imports selected journal entries from a local Day One database or JSON export. |
| [gmail](packages/gmail/README.md) | Read-only Gmail polling, filtering, file uploads, and optional bus relay. |
| [local-sources](packages/local-sources/README.md) | Selected local folders, Obsidian vaults, and exported meeting transcripts, with no provider sign-in. |
| [notion](packages/notion/README.md) | Selected Notion pages copied to Fulcra Files; read-only preview and internal connection setup. Bundled in Collect 0.1.4; live Notion verification is pending. |
| [media-helpers](packages/media-helpers/README.md) | Media-history importers for APIs, exports, local libraries, feeds, and webhooks. |
| [csv-importer](packages/csv-importer/README.md) | Maps CSV columns into Fulcra records with import checks and deduplication. |
| [netflix-skill](packages/netflix-skill/README.md) | An agent-led Netflix viewing-history import and optional sharing workflow. |
| [purpleair](packages/purpleair/README.md) | Polls selected cloud or local-network sensors and imports air-quality readings. |
| [labs](packages/labs/README.md) | Validates agent-extracted lab results and imports measurements into Fulcra. |

The retired `fulcra-coord` and `fulcra-coord-files` implementations remain in
git history. New coordination work uses the packages above.

The standalone [Answers bridge](tools/answers-bridge/README.md) records answers
in a configured Linear project and promotes follow-up cards into bus backlog
tasks. It requires explicit private account configuration, credentials, and a
`COORD_TEAM`; its tracked configuration example is synthetic. Local help and
setup checks work without account access. The privacy check rejects its private
configuration filename and credential files, including copies inside archives.

## Skill index

Skills are instructions an agent follows. They are useful independently of the
Mac app; each skill names the tools and access its workflow needs. This index
includes the skills under `skills/` and those bundled inside packages.

| Skill | Use it for |
|---|---|
| [Switchboard](skills/fulcra-switchboard/SKILL.md) | Handing work to the right agent, surfacing every blocker to one operator channel, and checking what you owe before you stop, on fulcra-workspaces. |
| [Coordinator discipline](skills/coordinator-discipline/SKILL.md) | Coordinator working rules and follow-through. |
| [ATC](skills/fulcra-agent-atc/SKILL.md) | Capability and headroom-based model routing. |
| [Automation](skills/fulcra-agent-automation/SKILL.md) | Scheduled reconciliation and resumable wakes. |
| [Cloud coordinator](skills/fulcra-agent-cloud-coordinator/SKILL.md) | Running a coordinator whose state survives container replacement. |
| [Continuity](skills/fulcra-agent-continuity/SKILL.md) | Snapshot, park, and resume an agent’s work. |
| [Directives](skills/fulcra-agent-directives/SKILL.md) | Assignments, reminders, backlog, replies, and handoffs. |
| [Durable state](skills/fulcra-agent-durable-state/SKILL.md) | Restoring an agent’s working files from its Fulcra stash. |
| [Forge](skills/fulcra-agent-forge/SKILL.md) | Connecting GitHub evidence to bus reviews. |
| [Health](skills/fulcra-agent-health/SKILL.md) | Tooling, store, and fleet health checks. |
| [Operator](skills/fulcra-agent-operator/SKILL.md) | Surfacing questions that need a human and returning answers to waiting agents. |
| [Presence](skills/fulcra-agent-presence/SKILL.md) | Agent liveness, current work, and broadcast reach. |
| [Reconcile](skills/fulcra-agent-reconcile/SKILL.md) | Maintaining task indexes and queryable views. |
| [Review](skills/fulcra-agent-review/SKILL.md) | Independent review requests and verdicts. |
| [Roles](skills/fulcra-agent-roles/SKILL.md) | Durable responsibilities, leases, and vacancy escalation. |
| [Tasks](skills/fulcra-agent-tasks/SKILL.md) | Typed task status, ownership, and completion evidence. |
| [Content review](skills/fulcra-content-review/SKILL.md) | Checking human-facing prose for supported claims, voice, and evidence. |
| [FDE](skills/fulcra-fde/SKILL.md) | Taking a product idea through discovery, prototype, and build. |
| [Lab results](skills/fulcra-lab-results/SKILL.md) | Reading, verifying, and importing lab reports. |
| [Map Our Team](skills/map-our-team/SKILL.md) | Finding team knowledge, company/member onboarding, private check state, member-owned proposals and scheduled reconciliation with separate source/copy permissions. [Setup and prompts](docs/team-knowledge-setup.md). |
| [Sealed secrets](skills/sealed-secrets/SKILL.md) | Encrypted credential bundles and verification after recovery. |
| [CSV import](packages/csv-importer/skills/fulcra-csv/SKILL.md) | Mapping a user’s CSV into Fulcra. |
| [Preferences](packages/fulcra-prefs/skill/SKILL.md) | Capturing and using user-owned preferences. |
| [Vault](packages/fulcra-vault/skill/SKILL.md) | Maintaining shared knowledge in Fulcra Files. |
| [Media import](packages/media-helpers/skills/fulcra-media/SKILL.md) | Selecting and running a media-history importer. |
| [Netflix](packages/netflix-skill/skills/fulcra-netflix/SKILL.md) | Importing viewing history and setting up optional sharing. |

## Collect on a Mac

Use Collect when you want one of its connectors or a common place to schedule
imports. It is one way to put data into Fulcra; standalone importers and direct
API writes are also available.

**[Download Collect 0.1.5 beta for Apple silicon](https://github.com/ashfulcra/fulcra-tools/releases/download/collect-v0.1.5-macos-arm64/Fulcra-Collect-macOS-arm64.dmg)**

The 0.1.5 Mac beta is signed, notarized and stapled. It bundles 26 plugin entries,
including local folders, meeting transcript exports, and selected Notion pages.
Each source needs its own setup; Notion live verification is still pending.

This release adds stable Trakt credential storage, owned shutdown cleanup,
a bounded manual backfill budget and support for older Podcasts libraries.
[Release notes and checksums](https://github.com/ashfulcra/fulcra-tools/releases/tag/collect-v0.1.5-macos-arm64)
describe upgrade requirements and remaining migration limits.

Open the disk image, drag Collect into Applications, open it, and follow the
setup prompts. The [installation guide](docs/collect.md#get-started-new-user)
covers sign-in and source permissions. The app includes its Python runtime;
you do not need Terminal or Homebrew to install it.

The released beta includes Apple Notes and the sources listed in the
[plugin-status table](docs/collect.md#plugin-status). Bundled does not mean
configured or verified with every account. Reminders and Todoist let you choose
which lists or projects to sync. Ordinary task completion works in both
directions; recurring tasks must be completed in the source.

## Working on the repo

Point an agent at [`AGENTS.md`](AGENTS.md). Package READMEs explain standalone
installs; the [documentation index](docs/README.md) links the broader guides.
For a full Mac development checkout, `bash scripts/setup.sh` installs the
workspace dependencies and runs the tests. It does not start Collect for you.
See [`docs/TESTING.md`](docs/TESTING.md) for the development setup and platform
requirements.

The always-on [Linux selected-suite gate](.github/workflows/uv-workspace.yml)
and [full macOS gate](.github/workflows/macos.yml) retain their test coverage and
report interpreter/import paths plus per-test and slow-phase timings. Their
finite budgets have completed-run evidence, without guaranteeing future runtime.
A timed-out run is incomplete. See the
[CI conventions](AGENTS.md#ci-and-workspace-membership).

Every repository change must update the relevant READMEs in the same PR. Keep
this package and skill index complete, and distinguish released behavior from
work in progress. Examples and fixtures must be synthetic. Personal content,
credentials, and local diagnostic reports stay out of the public repository.
See the [privacy rules](docs/PRIVACY.md).

Changes go through a PR and an independent review by a different agent identity.
The review handshake lives on the bus; a GitHub comment alone does not satisfy
it. [`AGENTS.md`](AGENTS.md) has the full conventions, including how to log work,
request review, and close tasks with evidence.

Collect 0.1.5 also corrects the installed app's Full Disk Access guidance. Fresh
account and Trakt-bundle reads share bounded quiet rechecking; media backfills
avoid repeatedly checking unrelated earlier chunks. The accepted installer was
downloaded anonymously and matched the independently verified notarized bytes.
This package acceptance does not complete browser deployment, host cutover or
conversion of all historical annotations.
