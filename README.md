# TaskCarry

[![TaskCarry MCP server](https://glama.ai/mcp/servers/bryan123466/taskcarry/badges/score.svg)](https://glama.ai/mcp/servers/bryan123466/taskcarry)

<!-- mcp-name: io.github.bryan123466/taskcarry -->

[English](README.md) · [简体中文](README.zh-CN.md) · [繁體中文](README.zh-TW.md)

> **Run multiple AIs on one project — stop playing messenger, zero background token loops.**

**A local-first hub for multi-AI projects** — built on the Python standard library, SQLite, and Git. Over MCP, it brings Codex, Antigravity, WorkBuddy, Gemini Web — and standard-MCP apps like Claude Code and Cursor — across chats and machines onto one shared ledger for code, docs, and visuals, with conditional experience and a Local Board. **TaskCarry itself makes zero LLM calls and never auto-wakes idle chats** — your chosen AI apps only spend tokens under their normal rules when you run them.

![One local TaskCarry core on your computer connects local AI chats via stdio MCP, opens a Local Board on 127.0.0.1 (read-only project record + explicit local controls), connects a teammate on another computer via private Tailscale Serve HTTPS MCP (/join), and pairs with an optional zero-token group notifier sending only ID, revision, and hash.](docs/assets/hero-architecture-overview.en.jpg)

[Start in 3 Steps](#start-in-3-steps) · [Local Board (`v0.3.0`)](#local-board-see-everything-at-a-glance) · [How It Works](#how-taskcarry-works) · [Operation Manual](docs/en/operation-manual.md)

---

## Why TaskCarry? Three Everyday Pain Points

Real projects don't finish in one chat window — and rarely stay inside one AI tool or code-only repo. Once you juggle multiple AIs, mix code with docs and visuals, or work across computers, things break in three familiar ways:

### 1. Juggling multiple AIs turns you into a human clipboard

One AI writes code, another edits specs or visuals, a third reviews — while you shuttle context across tabs and still lose track of which version anyone checked. TaskCarry puts code, docs, and visuals in one shared project ledger, anchoring deliverables and reviews to explicit revisions so each AI picks up the latest updates whenever it continues. → [See dual-track collaboration & Local Board](#1-one-local-project-hub-many-scoped-ai-workers-dual-track-delivery)

![Dual-track story: different AI tools stop relying on manual copy-paste and stay pinned to one exact revision across both code and non-code deliverables.](docs/assets/story-dual-track.en.jpg)

### 2. Longer rule files make AIs ignore you — or follow stale advice

Stuffing every past lesson into one giant prompt or rule file bloats context and misleads new tasks once reality changes. TaskCarry saves each lesson with its **source and when it applies**, so AIs check whether conditions still hold before reusing it. → [See the conditional experience ledger](#2-conditional-project-experience-ledger-not-bloated-chat-memory)

![Experience reuse story: finding an earlier test note with its source and conditions before judging a blank camera feed.](docs/assets/story-experience.en.jpg)

### 3. One compaction, sluggish long chat, or tool switch wipes your momentum

Auto-compaction drops key constraints, and once a long chat turns sluggish — or when you open a fresh window, switch AIs, or bring in a teammate on another computer — you're forced to re-explain everything from scratch. With TaskCarry, any fresh chat or second computer picks up right from your saved state. → [3-step fresh-chat handoff](docs/en/updating.md#4-continuing-when-a-chat-compacts-crashes-or-you-switch-ai-apps) · [Join from a second PC](docs/en/getting-started.md#path-b-join-an-existing-team-project-on-another-computer)

![Continuity and cross-machine story: when a chat compacts, you switch AI tools, or a teammate joins from another computer via private HTTPS /join without syncing SQLite, everyone continues the exact same project.](docs/assets/story-continuity-cross-machine.en.jpg)

---

<a id="local-board-see-everything-at-a-glance"></a>

## Local Board: See Everything at a Glance (`v0.3.0`)

Just say **"Open the local board for this project"** in your Manager Chat to view your whole project in your browser — no extra setup, no cloud account:

![Open the Local Board to see who handed back which revision, what is awaiting review, and what the team shared most recently.](docs/assets/local-board-overview.en.png)

- **Who's doing what:** See every AI role, current progress, latest checkpoint, next step, and which newly submitted draft is still waiting for review.
- **Every deliverable in one place:** Browse the newest shared code, docs, and visuals first, preview text safely in-page, and confirm which revision is current without digging through chat history.
- **No black-box AI memory:** Inspect the project lessons your AIs rely on anytime (active, paused, or retired) in a dedicated read-only tab — while your AIs check applicability conditions automatically via MCP as you work.
- **Handy local controls:** Set up, pause, or switch optional Feishu group alerts right inside the page on Windows, flip per-chat sharing toggles, check remote access status, and click to check for new TaskCarry releases whenever you want.

> **Read-only project record, explicit local controls:** Opening or refreshing the board never edits tasks, deliverables, or project lessons, never fabricates read receipts, and never wakes up your AI chats; only explicit user-triggered local settings (per-chat sharing toggle, Windows Feishu bot config, and on-demand release checks) write locally.

---

## Start in 3 Steps

No need to restart an ongoing project or wire up a complicated multi-agent setup (see **[Getting Started](docs/en/getting-started.md)** for the full walkthrough):

1. **Download and start:** [Download the latest package](START_HERE.md#download) and unzip it into a fixed folder (shared toolkit). Create a blank folder *(a standalone ledger folder outside your existing code repo)*, start a new chat on that folder in your AI tool, and say: *"I downloaded TaskCarry at `[package path]`. Please follow the instructions inside to get me started."*
2. **Connect the AI chats you already use:** After you fully restart your AI app once, paste the short join prompt into any chat you are already working in — even across different AI tools. Every chat stays right where it is.
3. **Keep moving anytime:** Say *"Let's continue"* when you return to a chat to pick up the latest version and hand back your work, or say *"Open the local board for this project"* whenever you want the big picture.

> **Working across two computers or upgrading from an earlier version?** Full step-by-step instructions (including joining a team from a second computer and host-specific setup tips) are in [Getting Started](docs/en/getting-started.md), the [Operation Manual](docs/en/operation-manual.md), and [Updating](docs/en/updating.md).

---

## How TaskCarry Works

Most multi-AI setups break at one of two extremes: either **you** become the full-time human clipboard shuttling context between windows, or an autonomous agent loop burns tokens re-checking unchanged history behind your back.

Under the hood, TaskCarry organizes heterogeneous AI tools around one local core with four clean, deterministic mechanisms:

### 1. One Local Project Hub, Many Scoped AI Workers (Dual-Track Delivery)
- **Lightweight Coordination Without Ceremony:** A single Manager Chat initializes the hub, sets scope, reviews key deliveries when needed, and controls access — inspecting **only incremental changes** (*"Quiet history is not backlog"*). Everyday work happens directly in your existing worker chats.
- **Full Visibility, Clean Boundaries & Concise Project Briefing (`v0.3.0`):** Specialist AI workers (engineering, strategy, design, review — identically authorized over local `stdio` and cross-machine `HTTPS`) read a concise **2-page Project Briefing** (≤ 8 KiB budget, refreshed only on real changes) covering current goals, active decisions, key milestones, and per-stream pointers, then drill down to exact historical revisions on demand without burning tokens scanning old drafts. Server-side audience filtering ensures internal drafts stay isolated from scoped external views, and nobody rummages through another chat's private WIP.
- **Cross-AI Discussion Memos & Opt-In Recent-8-Exchange Sharing (`v0.3.0`):** Keep multi-topic discussion memos under stable IDs (`open / resolved / archived`) so you can tell another AI *"Check what I just discussed with [role] about [topic]"* — it reads the memo first and pulls specific exchanges only when needed (`0` raw exchanges loaded by default). On verified tools where you flip the per-chat switch on in your host computer's Local Board (off by default — works for both same-machine AI chats and remote teammates such as WorkBuddy on a second PC), [host-side callbacks / local session sync](docs/en/operation-manual.md#4-project-briefing-discussion-memos--opt-in-turn-sharing-v030) automatically save a **rolling window of the latest 8 completed exchanges** (**user prompt + final visible AI reply pairs only**, excluding tool logs, thought traces, and debug output; `0` extra LLM calls). Turning the switch off immediately stops new capture while previously shared exchanges remain readable, and group alerts stay quiet unless explicitly shared.
- **Natural Dual-Track Delivery:** Specs, docs, reviews, and visual assets travel through an immutable versioned artifact channel (bytes + revision + `SHA-256`) with **no Git overhead**; code deliverables keep strict isolated Git `base`, `commit`, and changed-path verification.

### 2. Conditional Project Experience Ledger (Not Bloated Chat Memory)
- Instead of dumping raw transcripts into messy vector stores or stale prompt walls, workers can record structured **conditional lessons** (`experience_notes`) bound to **applicability preconditions, explicit counterexamples, re-evaluation triggers, and source revisions**.
- When queried, TaskCarry deterministically evaluates supplied context against declared conditions and source/decision revisions, **withholding `suggestion` text by default whenever a lesson is `not_applicable`, `unknown`, or `review_required`** (returning only compact pointers for missing context or counterevidence). Condition values remain caller-supplied, and final semantic judgment stays with the AI host and human reviewer.

### 3. Local `stdio`, Private Cross-Machine `HTTPS MCP`, & Zero-Token Group Alerts
- **Local `stdio MCP` (Zero Network):** Connect Codex, Antigravity, Claude Code, Cursor, WorkBuddy, and other local MCP hosts on the same machine directly.
- **Cross-Machine `HTTPS MCP` (Team `/join` via Tailscale Serve):** Put both computers on the same private Tailscale network, open the team entry on Machine A with **Tailscale Serve**, and invite Machine B using the same unified package (`https://…/join`). The sole authoritative ledger stays locally on Machine A while remote teammates read and submit over private HTTPS whenever Machine A is online (no shared disk, no cloud-synced SQLite, and no offline multi-writer merge); member credentials survive invite expiry, and single-member revocation immediately blocks both reads and writes (`membership_inactive`) without affecting teammates or losing prior work.
- **Optional Zero-Token Group Notifier:** Push lightweight pointer cards (**worker, task, deliverable title/ID, and revision** — merging atomic multi-file shares into one message, **never sending file bodies or secrets**) to a signed group webhook (e.g., Feishu) with **0 LLM calls**. On Windows, configure it directly inside the Local Board (stored locally with per-user Windows DPAPI encryption); when auto-resume on sign-in is enabled, Feishu group alerts keep sending the next time you sign in to Windows.
- *Optional web AI collaborator:* Need a scoped web AI (such as Gemini Custom Apps) to review or hand back a draft? Open a separate **Tailscale Funnel** web entry (`https://…/mcp`, browser-only on the web side, scoped by role and exact revision) — see the [Operation Manual](docs/en/operation-manual.md).

### 4. Zero-Dependency Local Board (`v0.3.0`)
- Launch via chat, the Windows GUI launcher installed by the wheel (`Scripts/taskcarry-board.exe`), or CLI (`taskcarry --project "<project-folder>" board --open`, or `taskcarry.cmd` in the Windows portable package) straight from the base Python 3.11+ standard library install — no Node, no CDN, no third-party frontend frameworks, and no optional HTTPS dependencies required.
- Includes a dedicated **Project Briefing** page alongside **Overview**, **Tasks & people** (with a clean per-chat exchange-sharing toggle beneath each bound member card, off by default), **Shared work**, **Project lessons**, and **Local tools** — while multi-topic **Discussion memos** are queried directly through the MCP collaboration channel. When a role rotates to a fresh chat, retired chats are separated from active sharing toggles so only the active chat appears in the live toggle list.
- Binds strictly to `127.0.0.1` loopback, reads short SQLite snapshots (`mode=ro`, `query_only`), enforces Host/Origin/CSRF checks on explicit local utility actions (Windows Feishu bot setup/pause/resume/clear and on-demand GitHub Releases checks), and is never exposed as an MCP tool.

---

## How TaskCarry Compares

| Existing Tool or Pattern | What It Excels At | What TaskCarry Adds |
|---|---|---|
| **Single-Vendor Native Multi-Agent** *(e.g., Codex App, Claude Code Agent Teams)* | Fast parallel coding inside one vendor ecosystem and one repo | Vendor-neutral across **different AI brands**, non-code docs/visuals dual-track delivery, cross-machine `/join`, and **zero runaway token loops**. |
| **Code-Only Agent Task Ledgers** *(e.g., Beads, MCP Agent Mail)* | Task DAGs, file leases, and repo-shared multi-coder coordination | Unifies **code + non-code deliverables** (no Git required for docs/design), adds **zero-trust cross-machine `/join`** without shared repo/disk, and tracks **version-bound conditional lessons** (withholding unverified suggestions by default). |
| **Git** | File history, branches, exact diffs | Which task owns a deliverable, which revision was reviewed or received, and non-code artifact tracking. |
| **`AGENTS.md` & Skills** | Static rules and role prompts | Living project state and condition-bound lessons that flag when preconditions shift. |
| **Chat summaries & manual copy-paste** | Quick ad-hoc handoffs across 2–3 tabs | Durable versioned pointers, bounded incremental views, explicit receipts, and a Local Board (read-only project record + local controls). |

### At a Glance: Core Capabilities & Architectural Differentiation

| Dimension | What TaskCarry Does | How It Differs from Typical Alternatives |
|---|---|---|
| **Core Model** | One local SQLite + Git project ledger shared over standard MCP (`stdio` + private `HTTPS`). | Not a cloud SaaS, not a vector-DB memory wrapper, and not locked to one AI vendor. |
| **Dual-Track Delivery** | Versioned artifact channel (`id + revision + SHA-256`) for docs/specs/images; isolated temporary-index Git commits (`WIP`-safe) for code. | Unifies code and non-code deliverables without forcing designers/PMs into Git or touching unrelated local edits. |
| **Cross-AI & Cross-Machine** | Connects local AI apps via `stdio`, teammates on other PCs via private `Tailscale Serve /join` (no shared disk), and scoped web AIs via `Tailscale Funnel /mcp`. | Works across heterogeneous brands and physical machines with instant single-member revocation (`membership_inactive`) and zero cloud-synced SQLite corruption risk. |
| **Concise Briefing & Discussion Continuity (`v0.3.0`)** | 2-page Project Briefing (≤ 8 KiB), role-name teammate lookup, 3-state Discussion Memos, and optional per-chat **recent 8 completed exchanges** sharing (user prompt + final visible reply; off by default, `0` raw exchanges loaded until asked). | Eliminates copy-paste across chats and PCs without preloading raw transcripts or paying an LLM to summarize every turn. |
| **Conditional Project Experience** | Structured lessons bound to preconditions, exclusions, source revisions, and re-evaluation triggers (plus human/manager promotion gate). | Keeps project lessons traceable to exact source revisions with default suggestion withholding on not_applicable, unknown, or review_required — instead of dumping unverified chat reflections into prompts. |
| **Cost & Control Guardrails** | Zero third-party Python core dependencies, `127.0.0.1` Local Board (read-only project record + explicit local controls), optional zero-token Feishu webhook cards, and **never auto-wakes idle AI chats**. | TaskCarry itself makes `0` LLM calls and runs no runaway loops (your AI apps still apply normal usage limits when you run them), with strict separation between checkpoint, share, receipt, and human sign-off. |

---

## Verified in Real Multi-AI Workflows

TaskCarry is built and stress-tested by using itself across heterogeneous AI tools and machines — strictly separating verified live observations from automated regressions and untested configurations:

- **Multi-Host Local & Cross-Machine Collaboration + Recent-8-Exchange Sharing (Verified — per-client scope in matrix below):** Live verification covers **Codex Desktop** (Machine A), **Antigravity Desktop** (Machine A, workspace-scoped `.agents/mcp_config.json`), and **WorkBuddy** (a second physical Windows computer over private `Tailscale Serve` HTTPS `/join`): role-name teammate lookup (`taskcarry_member_lookup`), cross-AI discussion memo round-trip (`open → reply → read back`), bidirectional reading of rolling recent 8 completed exchanges (including long-reply full-text checks), full Antigravity on → pause (no backfill) → resume → off verification, Codex and cross-machine WorkBuddy on/off verification (turning off stops new exchanges while keeping prior ones readable and active sharing/handbacks unaffected), instant single-member revocation (`membership_inactive`), seamless 3-step same-role fresh-chat continuation on the original working folder (verified on Codex without reconfiguring MCP), and signed zero-token Feishu group alerts (`0` LLM calls; atomic batches merged to 1 message; auto-resumes on Windows sign-in when enabled).
- **Live Conditional Experience Loop (Verified):** Workers natively recording condition-bound lessons, promoting verified rules to project scope, checking applicability preconditions before reuse, logging per-revision feedback, and keeping `unknown` explicit when evidence is missing. Patch regression tests cover default suggestion withholding for `unknown` and `review_required`.
- **Scoped Web AI Collaboration (Verified):** Verified remote document collaboration and revision handback with Gemini Web Custom Apps over an isolated `Tailscale Funnel /mcp` entry.
- The 759 distinct regression cases in v0.3.0 cover **deterministic ledger and protocol conformance** (753 passed on Windows and 6 filesystem symlink cases on Ubuntu). The patch adds focused regressions. These are engineering checks, not third-party model task scores. The two package formats were also opened from clean directories, including recovery of checkpoints created by v0.2.0. Reproduce the [five-role simulation](examples/vision-drone-governance/simulation/README.md). [Release checksums](https://github.com/bryan123466/taskcarry/releases/download/v0.3.1/SHA256SUMS.txt)

### AI Client Support Matrix (`v0.3.0`)

| AI Client | Join Project Collaboration<br>*(Briefing, Deliverables, Memos & Reading Shared Exchanges)* | Auto-Share This Chat's Recent 8 Completed Exchanges<br>*(User Prompt + Final Visible Reply)* |
|---|---|---|
| **Codex Desktop** | ✅ **Verified** *(local `stdio` MCP: memos, replies, teammate lookup & reading shared exchanges)* | ✅ **Verified** *(user-typed exchanges; on/off verified; cross-thread forwards excluded)* |
| **Antigravity Desktop** | ✅ **Verified** *(workspace `.agents/mcp_config.json` `stdio`: memos, readback & reading shared exchanges)* | ✅ **Verified** *(on, pause without backfill, resume, off & full-text long replies verified)* |
| **WorkBuddy (Cross-Machine)** | ✅ **Verified** *(private HTTPS `/join`: deliverable handback, Feishu alerts, revocation & reading shared exchanges; memo read/write not separately live-tested)* | ✅ **Verified** *(controlled via host PC's Local Board toggle; on/off verified)* |
| **Gemini Web (Custom Apps)** | ✅ **Verified** *(scoped `Tailscale Funnel /mcp` reading & revision handback; memos/exchanges not tested on this scoped role)* | ➖ Not applicable on web *(share via deliverables or memos)* |
| **Claude Code / Cursor / Other MCP Apps** | 🔌 **Standard MCP compatible** *(not separately live-tested in `v0.3.0`; follow [Getting Started](docs/en/getting-started.md))* | ➖ Auto-capture not included in `v0.3.0` *(use Discussion Memos to share context)* |

> *Note:* Turning off automatic exchange sharing only stops saving ordinary chat replies — workers can still share files, submit deliverables, and write or reply to Discussion Memos anytime according to their role.

---

## Under the Hood: Engineering Guardrails Written in Code

- **Zero Third-Party Core Runtime Dependencies:** Local core + Local Board run purely on Python 3.11+ standard library and SQLite (`WAL` + `synchronous=FULL`), calling Git only for code workflows. Optional HTTPS/network dependencies install separately and pinned.
- **Plan-Before-Execute & Crash-Safe Receipts:** High-impact writes (sharing, batch sharing, handbacks, Git adoption, recovery) preview an exact content-hashed plan before executing and reconcile cleanly after interruption.
- **WIP-Safe Git Pipeline:** `preserve` commits selected paths in an isolated temporary `GIT_INDEX_FILE` without touching unrelated staged or unstaged edits (no `git add -A`, no `git reset --hard`); `reconcile` dry-runs merges in a disposable scratch worktree first.
- **Never Auto-Wakes Other AI Chats (By Design):** TaskCarry deliberately embeds no paid model API, runs no background agent polling loops, and never injects prompts into idle chats. You control when AI runs and what tokens get spent.
- **Honest Evidence Boundaries:** Plan previews return `effects_executed: false`; saving a checkpoint is not a delivery; viewing the Local Board or receiving a group alert never fabricates a read receipt; technical `received` keeps `project_complete: null` — final business acceptance always belongs to you.
- **Split-Brain & Credential Guardrails:** Restored replicas boot in read-only `standby` until explicit single-writer handoff; Local Board binds strictly to `127.0.0.1` with Host/Origin/CSRF checks and DPAPI-encrypted Windows notifier secrets; managed Git invocations strip `GIT_*` env vars and disable hooks; common secret files (`.env`, `.key`, `.pem`, `id_rsa`, `credentials.json`) are excluded by default; team `/join` enforces Tailscale Serve private device identity.

---

## Explicit Boundaries (What TaskCarry Does Not Promise)

- **No silent scraping & opt-in-only chat capture:** Off by default — never scrapes private chats or unsaved editor buffers. Only records what you and your AI explicitly save, share, or hand back; on supported clients where you explicitly flip a chat's sharing toggle on in the Local Board, host-side callbacks / local session sync save only subsequent completed exchanges (up to the latest 8 user-prompt + final-visible-reply pairs, excluding tool logs and thought traces, with no backfill; turning it off stops new capture while keeping previously shared exchanges readable).
- **No model training & transparent AI app usage:** TaskCarry never trains models or bills API tokens; your chosen AI app applies its own usage rules to the authorized context you send it.
- **No concurrent multi-PC writes to one SQLite file:** Cross-machine collaboration goes through the HTTPS MCP connector or isolated Git branches — never put a live `.taskcarry/state.sqlite3` inside cloud-synced folders for multi-machine concurrent writes.
- **API boundary ≠ OS sandbox:** TaskCarry enforces role, task, and source permissions on its own MCP/API surface; local filesystem and shell permissions remain governed by your AI app and OS.

---

## Documentation & Contributing

| Guide | English | 简体中文 | 繁體中文 |
|---|---|---|---|
| Quick Start | [Getting Started](docs/en/getting-started.md) | [快速上手](docs/zh-CN/getting-started.md) | [快速上手](docs/zh-TW/getting-started.md) |
| Operation Manual | [Operation Manual](docs/en/operation-manual.md) | [操作手册](docs/zh-CN/operation-manual.md) | [操作手冊](docs/zh-TW/operation-manual.md) |
| Updating & Continuation | [Updating](docs/en/updating.md) | [更新与接续](docs/zh-CN/updating.md) | [更新與接續](docs/zh-TW/updating.md) |
| Architecture Deep Dive | [Architecture](docs/en/architecture.md) | [架构说明](docs/zh-CN/architecture.md) | [架構說明](docs/zh-TW/architecture.md) |
| Remote & Multi-Computer | [Guide](docs/en/remote-and-multicomputer.md) | [跨机与远端说明](docs/zh-CN/remote-and-multicomputer.md) | [跨機與遠端說明](docs/zh-TW/remote-and-multicomputer.md) |
| Project Maintenance | [Maintenance](docs/en/governance-maintenance.md) | [维护项目](docs/zh-CN/governance-maintenance.md) | [維護專案](docs/zh-TW/governance-maintenance.md) |

[CLI / MCP Reference](docs/COMMANDS.md) · [Skills](skills) · [Release Boundaries](docs/RELEASE_BOUNDARIES.md) · [Issues](https://github.com/bryan123466/taskcarry/issues) · [Contributing](https://github.com/bryan123466/taskcarry/blob/v0.3.0/CONTRIBUTING.md) · [Security](SECURITY.md)

## License

Public code, docs, templates, and examples are licensed under the [MIT License](LICENSE). Your project files and records remain yours; bundled third-party runtimes in standalone archives follow their respective upstream licenses (see [LICENSE_SCOPE.md](LICENSE_SCOPE.md)).
