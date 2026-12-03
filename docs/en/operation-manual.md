# TaskCarry Operation Manual

> **What this manual is for:** Your everyday **product manual and quick reference** once TaskCarry is up and running.\
> Need first-time installation or remote joining steps? Start with **[Getting Started](getting-started.md)**. Upgrading an existing installation? See **[Updating and Continuation](updating.md)**.
>
> **One guiding rule:** Keep talking to your AI tools the exact way you already do. You never need to memorize magic phrases or micromanage tool calls on every turn — routine collaboration habits are built right into the kernel and bundled skills. **Whenever you need a project-level change or have a TaskCarry question, just ask your Manager Chat.**

---

## 1. Work Normally: What TaskCarry Already Handles for You

These behaviors are wired into TaskCarry's bundled skills and kernel rules — **no prompting checklists required**:

| Built-in Behavior | What Happens Naturally as You Work |
| :--- | :--- |
| **Up-to-Date Resume** | When you return to a connected chat, your AI checks for newer workbench instructions or shared revisions first so it never builds on stale drafts. |
| **Milestone Checkpoints** | When you pause or wrap up a stage, your AI records a local checkpoint and next step automatically — keeping rough WIP drafts private until you're ready to share. |
| **Versioned Sharing & Receipts** | Finished docs, specs, and visual assets publish to the shared channel under stable IDs with incrementing revisions (`rev 1 → rev 2`) and a clear receipt line at the end of the reply. |
| **WIP-Safe Isolated Git Delivery** | Code deliveries commit only allowed paths through a temporary Git index, leaving your unrelated staged or unstaged edits untouched. |
| **On-the-Fly Project Lessons** | Condition-bound lessons are queried and checked automatically by AIs over MCP as you work — no bloated prompt files to maintain by hand. |

> *You stay in control:* If you ever want to stop immediately and save a breakpoint, or keep a draft strictly local for now, just say so naturally.

---

## 2. Project-Level Actions You Initiate (Non-Routine Changes)

Speak up only for **project-level decisions** an AI cannot infer on its own (adding chats, moving a role to a different AI, inviting another computer, migrating the hub, or revoking access). **Every action below is natively supported** — just tell your **Manager Chat** what you want:

| Project-Level Change | What to Tell Your Manager Chat | What Happens |
| :--- | :--- | :--- |
| **Add a new local working chat / role** | *"Add a local working chat for [role/task, e.g., frontend] and give me the join prompt."* | Generates a short join prompt you can paste into any new or existing local AI chat to join the same ledger. |
| **Quickly switch a role to a fresh chat or different AI** | *"Please continue `[task name / role]` in a fresh chat, keeping the original working folder and task — give me a continuation invite."* | Open a fresh chat on the original working folder and paste the invite for a 3-step handoff (no MCP reconfigure when already connected, no role revocation; live-verified on Codex Desktop — see **[Updating · Section 4](updating.md#4-continuing-when-a-chat-compacts-crashes-or-you-switch-ai-apps)**; for an unconnected app or second PC, see **[Local Onboarding](getting-started.md#step-3-fully-restart-once-to-activate--connect-your-working-chats)** / **[Path B](getting-started.md#path-b-join-an-existing-team-project-on-another-computer)**). |
| **Invite another computer, web AI, or remote bot** | *"Start the cross-machine team entry and create a `/join` invite"* (second PC)<br>or *"Open these shared docs for Gemini Web (or a remote bot)"* | Guides you through private `Tailscale Serve` (`/join`) or `Tailscale Funnel` (`/mcp`) with scoped access. |
| **Switch Manager Chat or move the project to another PC** | *"Help me back up and hand off project management to a new chat (or another computer)."* | Creates a verified backup, verifies an isolated read-only `standby` restore at the destination, then executes a clean single-writer handoff. |
| **Revoke a member's access / shut down remote entry** | *"Revoke access for [member/role]"* or *"Turn off the cross-machine entry."* | Immediately blocks reads and writes (`membership_inactive`) for that member while keeping teammates and prior work intact. |
| **Check for updates, upgrade, or verify recovery** | Click **Check for Updates** in **Local Board → Local tools**, or ask your Manager Chat:<br>*"Check for a new release and help me assess upgrading"* / *"Run a backup & restore verification."* | Separates version discovery from installation, preserving your rules and project history. |

---

## 3. Status & Receipt Reference

### 1. Delivery & Acceptance States

| Status | What It Means | What It Does / Does Not Guarantee |
| :--- | :--- | :--- |
| **Checkpoint Saved** | Local breakpoint and next step recorded. | Safe pause point — **not a delivery**; teammates cannot see unpublished drafts. |
| **Shared / Awaiting Review** | Published to the project channel with exact ID, revision, and hash. | Ready for other AIs or your Manager Chat to read — **not yet accepted**. If `rev 1` was received and `rev 2` just landed, `rev 2` stays clearly flagged as awaiting review. |
| **Received (`received`)** | Manager Chat reviewed that exact revision and logged technical receipt. | Confirms the exact revision was recorded; keeps `project_complete: null` — **not final sign-off**. |
| **Revision Requested** | Reviewer requested updates on that revision. | Author publishes `rev N+1` under the same ID with full history preserved. |
| **Final Sign-Off & Release** | Always decided explicitly by **you**. | Neither tool statuses nor group pings make release decisions for you. |

### 2. Receipt Footers in AI Replies

| Footer | Meaning |
| :--- | :--- |
| **`Shared with project · <Title> rev N (<id> rev N · <short-hash>)`** | Live in the project channel — any connected AI chat can pull that exact revision. |
| **`Saved, pending share`** | Saved locally or as a checkpoint only — **not yet published to the shared channel**. Ask the AI to share it if teammates need it. |

### 3. Membership & Project Lesson States

| Category | State | Meaning |
| :--- | :--- | :--- |
| **Access** | `active` / `until_revoked` | Active member; once joined remotely, credentials remain valid even after the short-lived `/join` link expires. |
| **Access** | `revoked` / `membership_inactive` | Revoked member; both reads and writes are rejected immediately, while prior deliverables remain preserved. |
| **Project Lessons** | `active` | Available for a worker to query. The worker supplies observed conditions and reviews a matching suggestion before use. |
| **Project Lessons** | `proposed` | Task-level draft lesson recorded by a worker, not yet promoted to project scope. |
| **Project Lessons** | `paused` | Temporarily paused after preconditions shifted or counterexamples appeared. |
| **Project Lessons** | `retired` | Legacy rule kept for audit history only; no longer applied by AIs. |

> **Project lessons (optional).** A worker explicitly records a lesson with its source revisions and conditions. On query, only a matching candidate includes a suggestion. For `not_applicable`, `unknown`, or `review_required`, the result gives pointers for checking the evidence. Use `experience_query section=get` with the exact ID and revision to review the full record within your access rights.

### 4. Project Briefing, Discussion Memos & Opt-In Turn Sharing (`v0.3.0`)

- **Project Briefing (~2 pages · ≤ 8 KiB budget):** Refreshed by your Manager Chat only when stream baselines or active decisions actually change (quiet cycles never create extra revisions, so it never bloats). Summarizes current goals, active decisions, key milestones, and per-stream pointers. Newly joined full members (identically authorized over local `stdio` and cross-machine `HTTPS`) read the briefing first and drill down to historical revisions on demand; server-side audience filtering runs before generating briefings, directories, board views, and search results so internal drafts stay strictly separated from scoped external views.
- **Cross-AI Discussion Memos (multi-topic, 3 states — queried via MCP):** Each topic keeps its own stable ID and increments revisions in place (so newer topics never overwrite older open ones) with three clear states:
  - **`open`:** Active discussion or open question;
  - **`resolved`:** Linked explicitly to an authorized decision ID and revision so readers can jump straight to the basis;
  - **`archived`:** Closed Q&A, withdrawn proposals, or shelved topics (still searchable and traceable in history).
  - Use Discussion Memos to capture topic conclusions, cross-window forwarded instructions, or open tradeoffs; in another AI app, say **"Check the discussion memo on `[topic]`"** to pull it and reply directly.
- **Per-Chat Opt-In "Share Recent 8 Turns" Toggle (off by default):**
  - Controlled centrally via the clean toggle beneath each bound member card in Machine A's Local Board (**Tasks & people** tab) — works for both **local multi-AI chats (Codex / Antigravity)** and **supported remote teammates (such as WorkBuddy on a second PC)**. Workers answer normally with zero reminders needed;
  - Saves a **rolling window of the latest 8 completed exchanges** with `0` extra LLM calls (the 9th drops the oldest), keeping **human user prompts and final visible AI replies only** (excluding tool logs, thought traces, terminal dumps, and cross-thread forwards);
  - **Strict switch timing:** Only affects completed exchanges started while the toggle is on (turning it off mid-turn blocks saving; turning it on starts from the next turn). Turning it off stops new capture while **up to 8 previously shared turns remain readable**; record important conclusions as Discussion Memos or decisions;
  - When the host archives a chat or the manager publishes its named successor, the retired chat leaves the member’s live switch list. Already shared turns keep their existing access. Set the new chat’s sharing separately.
  - Teammates look up shared exchanges by normal role display name (`taskcarry_member_lookup`) directly without hunting for conversation IDs (querying directories and memos loads **0 raw turns** by default, pulling exact turns only on demand); turning off automatic turn sharing never stops workers from actively sharing files, submitting deliverables, or writing/replying to Discussion Memos; routine turn capture and memo updates keep group alerts **quiet by default**, firing only on regular shared deliverables.
  - **How automatic capture works under the hood (for technical readers):** The MCP transport itself remains strictly passive. On adapted clients, Codex and cross-machine WorkBuddy use a host-side completion callback (`Stop` hook) that checks the member card's switch on Machine A after each completed exchange and stores only the human prompt and final visible reply when enabled (checking and submitting over the same private HTTPS channel on remote PCs); Antigravity uses a local session sync gated by that same switch. The entire pipeline makes **0 LLM calls** and never backfills history — and because automatic capture depends on client-specific callback/session adapters, other standard-MCP apps are not auto-captured in `v0.3.0` and share context via standard MCP Discussion Memos instead.

**AI Client Support Quick Table (`v0.3.0`):**

| AI Client | Join Project Collaboration (Briefing, Deliverables, Memos & Reading Shared Turns) | Auto-Share This Chat's Recent 8 Visible Turns |
| :--- | :--- | :--- |
| **Codex Desktop** | ✅ **Verified** *(local `stdio` MCP: memos, replies, teammate lookup & reading shared turns)* | ✅ **Verified** *(user-typed turns; on/off verified; cross-thread forwards excluded)* |
| **Antigravity Desktop** | ✅ **Verified** *(workspace `.agents/mcp_config.json` `stdio`: memos, readback & reading shared turns)* | ✅ **Verified** *(on, pause without backfill, resume, off & full-text long replies verified)* |
| **WorkBuddy (Cross-Machine)** | ✅ **Verified** *(HTTPS `/join`: delivery, Feishu alerts, revocation & reading shared turns; memo read/write not separately live-tested)* | ✅ **Verified** *(Machine A board toggle; on/off verified)* |
| **Gemini Web** | ✅ **Verified** *(Funnel `/mcp` remote reading & revision handback; memos/turns not tested on this scoped role)* | ➖ Not applicable on web *(use deliverables or memos)* |
| **Claude Code / Cursor / Other MCP Apps** | 🔌 **Standard MCP compatible** *(not separately live-tested in `v0.3.0`)* | ➖ Auto-capture not included in `v0.3.0` *(use Discussion Memos)* |

---

## 4. Using the Local Board (`v0.3.0`)

The Local Board is a read-only visual companion built for **users** on the Python standard library and bundled static assets — works out of the box from the base install (no Node, no cloud account, no optional HTTPS packages required).

### 1. Three Ways to Open It (Same Local View)
- **Via chat:** Say **"Open the local board for this project"** in your Manager Chat;
- **Windows GUI:** With the wheel installed, open `Scripts/taskcarry-board.exe` and choose the ledger folder. In the portable ZIP, use the CLI entry below.
- **CLI:** Run `taskcarry --project "<project-ledger-folder>" board --open` (`taskcarry.cmd` in the Windows portable archive).

> Each launch serves only the selected project and binds strictly to loopback `127.0.0.1`.

### 2. What Each Tab Covers
- **Overview:** Focuses on what matters right now — **who submitted which revision, what is awaiting review, and what the team shared most recently**.
- **Project Briefing (dedicated page):** Displays the latest **Project Briefing** maintained by your Manager Chat (~2-page snapshot with revision and timestamp) for an instant view of goals, active decisions, and stream baselines.
- **Tasks & people:** Track active tasks, latest checkpoints, next steps, and member access; **each bound member card includes a clean per-chat visible-turn sharing toggle underneath** (off by default; affects only subsequent completed exchanges).
- **Shared work:** Groups revisions by deliverable (latest first, expandable to history and review status), with search, author filtering, and bounded read-only text previews.
- **Project lessons:** Transparent read-only view of project rules (`active / proposed / paused / retired`), scope, and feedback history (showing both task-level drafts and project-wide rules).
- **Local tools:** Explicit user-triggered local controls — **Windows Feishu group alerts**, **local Serve/Funnel entry status**, and **on-demand official GitHub Releases check**.

> *Where to read Discussion Memos:* Multi-topic Discussion Memos live in the MCP collaboration channel (queryable by topic, participant, and revision from any connected AI) to keep the Local Board clean and uncluttered.

![Viewing role progress and toggling per-chat conversation sharing beneath each member card inside Local Board -> Tasks & people.](../assets/local-board-tasks.en.png)

### 3. Read-Only & Safety Guarantees
- Opening, refreshing, or previewing text uses short read-only snapshots — **never modifies tasks, deliverables, or project lessons** *(only explicit user-triggered local controls — per-chat sharing toggles, Windows Feishu bot config, and on-demand release checks — write locally)*;
- Viewing the board **never fabricates read receipts** and **never wakes AI chats**;
- GitHub is queried **only** when you click **Check for Updates**;
- Closing the browser tab or exiting the board **does not** stop active tasks or an enabled Feishu notifier.

---

## 5. Optional Advanced Capabilities (Ranked by Practical Value — Natively Guided by Your Manager Chat)

> Choose these options with your Manager Chat when you need them. Host scheduling, a private Git remote, HTTPS dependencies, Tailscale and a Feishu group bot each have their own setup.

### Advanced 1 (Most Recommended): Long-Running Project Hardening (Scheduled Sweeps, Private Git Backup & Restore Drill)

Once a project spans more than a week or multiple machines, start with these three:

1. **Optional Scheduled Light Sweeps in a Supporting AI App**
   - **What it does:** In AI apps with built-in scheduling/automations, you can have your Manager Chat run 1–2 lightweight daily sweeps — **automatically compiling new baseline updates, decisions, and newly promoted project lessons into refreshed workbenches for every worker**, so each working chat picks up the latest baseline on its next turn without manual relaying.
   - **Flexible automation stance:** TaskCarry **does not pre-enable** auto-waking other working chats or background polling by default (protecting you from surprise token spend). If your workflow calls for automated polling or autonomous loops, you can configure them in a supporting AI app or ask your Manager Chat to help set them up.

2. **Connect a Private Git Remote Backup**
   - **Why it helps:** ① Protects your baselines and stage history against disk failure or OS reinstalls; ② Serves as the formal branch/commit exchange path when **multiple computers collaborate on code** *(if cross-machine collaboration only exchanges docs, specs, reviews, or images, private HTTPS MCP `/join` alone is sufficient — a Git remote is optional)*.
   - **Large files & cloud-drive safety warning:** If you pass oversized reference assets between PCs via OneDrive, Google Drive, or another sync drive, **never let multiple AI chats write directly inside a synced folder** (even two local chats touching the same synced path can trigger conflicted copies or blow up sync caches). Have your AI generate large files locally, drop them into the sync drive yourself, and let the other AI **read them read-only or copy them into its own local folder before editing** — and never place a live `.taskcarry/state.sqlite3` inside a synced drive.
   - **How to enable:** Tell your Manager Chat *"Connect this project's baselines to a private Git remote."*

3. **Run an Occasional Isolated Standby Restore Drill**
   - After enabling backups, ask your Manager Chat to run an independent read-only `standby` restore check in an empty folder — proving you can recover cleanly on another PC with zero risk of split-brain writes.

---

### Advanced 2: Invite Another Computer to Join Your Team (`Tailscale Serve` + `/join`)

Only needed when **a second computer** works on the same project (same-machine multi-AI chats use local `stdio` with zero network setup).

#### How to Set Up a Private Tailscale Network (Tailnet)
1. Install the [Tailscale client](https://tailscale.com/download) on both Machine A (host PC) and Machine B;
2. **Using two of your own computers:** Sign in via the system tray on both PCs with the **same Tailscale account** — they automatically form one private Tailnet;
3. **Inviting a teammate's computer:** In the Tailscale Admin Console, go to **`Users → Invite users`** to add your teammate to your team Tailnet (or share the device), and confirm both devices appear online.

#### Start the Team Entry & Join
1. **Start the team entry on Machine A**
   - Tell Machine A's **Manager Chat**: *"Start the cross-machine team entry with Tailscale Serve and generate a `/join` invitation for another computer."*
   - Team `/join` verifies private Tailscale device identity (rejecting public forwarding; no shared disk, no cloud-synced SQLite).
2. **Claim the invite on Machine B (New Chat vs. Existing Chat)**
   - **Golden rules:** **Never** create a second Manager Chat on Machine B, and keep just one unzipped copy of the unified package per computer (note its path).
   - **Case 1 — Joining with a brand-new working chat on Machine B:**
     - We recommend creating a dedicated **blank folder (new worker's workspace)** and starting a new chat window on that folder in your AI app (see [folder shortcuts below](#2-how-to-start-a-chat-window-on-a-folder-in-major-desktop-ai-apps); we recommend not using the extracted package folder directly as a workspace). Send *"I downloaded TaskCarry at `[Machine B package path]`. Please follow the instructions inside and use this `/join` invite to connect this conversation as a member of the existing project: `[paste /join invite]`"*, approve the MCP config, **fully restart your AI app once**, and click Trust. **That window is immediately ready to work as your new remote worker.**
   - **Case 2 — Connecting an existing, in-progress chat on Machine B:**
     - No need to move your old chat! Return directly to **that existing working chat (no need to change its folder/workspace)** and give it both the extracted package path on Machine B and the `/join` invite from Machine A's Manager Chat (e.g., *"Follow the instructions in `[Machine B package path]` and use this `/join` invite to connect this conversation as a member of the existing TaskCarry project."*).
     - The package previews the file it will update for this chat. Confirm the project, role and service name. After applying the configuration, fully reopen the host if requested, return to the original chat and trust its member connection.
   - **Case 3 — Running 2+ separate roles or chats on Machine B:**
     - Keep just one unzipped copy of the package per computer, and ask Machine A's **Manager Chat** for a separate `/join` invite per role.
     - Claim each role either from a fresh chat window started on its own **blank folder (new worker's workspace)** or from its existing chat window (no need to change its folder/workspace), passing the same Machine B package path + its matching `/join` invite so each role keeps its own independent workbench and scope.
3. **Instant single-member revocation:** Tell Machine A's Manager Chat *"Revoke access for [member]"* — reads and writes immediately return `membership_inactive` without interrupting teammates or losing prior work.

---

### Advanced 3: Windows Feishu Zero-Token Group Alerts (Configured Inside Local Board)

Off by default. When enabled, any local or remote team member sharing a new deliverable or revision sends a lightweight card to your Feishu group (**worker, task, deliverable title/ID, and revision** — merging atomic multi-file shares into 1 message, **never sending file bodies or secrets**, with **0 LLM calls**).

**First-time setup (Windows):**
1. **Create a signed custom bot in Feishu:** Open your target group → `Settings` → `Bots` → `Add Bot` → `Custom Bot` → enable **Signature Verification**, then copy the **Webhook URL** and **Signing Secret** (never commit or share them).
2. **Enter credentials inside Local Board:** Open the Local Board on the computer sending notifications → **`Local tools → Feishu group alerts → Set up bot`**, paste both values into the masked inputs, verify the displayed project name, and click **`Save & enable alerts`**.

![Configuring the Feishu bot Webhook URL and signing secret inside Local Board -> Local tools -> Feishu group alerts -> Set up bot.](../assets/local-board-feishu-setup.en.png)

3. **Daily controls & behavior:**
   - Both credentials are encrypted locally per Windows user via DPAPI (never echoed in logs, CLI, or responses); configuring once on the host PC covers notifications for all local and remote members of that project;
   - **Pause alerts** preserves your setup and skips shares made while paused; **Resume alerts** picks up new shares without re-entering credentials;
   - **When auto-resume on sign-in is enabled, Feishu group alerts keep sending the next time you sign in to Windows**;
   - Use **Change bot** to switch groups, or **Disable & clear credentials** (with project confirmation) to clear local secrets.
4. **Opening the real file from a group ping:** Give the deliverable ID, revision, and short hash from the card to any connected AI chat to pull and verify the full file from the channel. **Always trust the project channel and Local Board — not whether a group alert arrived — as the source of truth.**

---

### Advanced 4: Invite Web AIs or Remote AI Bots (`Tailscale Funnel` + `/mcp`)

For **filesystem-less web AIs** (such as **Gemini Custom Apps**, as well as ChatGPT, Claude, or other web clients supporting custom remote HTTPS MCP) or **AI bots running on a remote server** (same protocol: public HTTPS `/mcp` + OAuth, zero local install required on the remote side).

> **How this differs from Advanced 2 (another computer):** Advanced 2 runs over private **Tailscale Serve** (requiring both PCs on your private tailnet with device identity verification); Advanced 4 runs over public **Tailscale Funnel** (TLS still terminates locally on your PC) and relies on explicit allowlists and role scopes.

1. **Ask your Manager Chat** (using Gemini Web as an example): *"I want to invite Gemini Web (or a remote bot) to this project, allowing access only to these specific shared docs, as a reader (or authorized to submit revisions)."*
2. **Review allowlist & risk boundary:**
   - Your Manager Chat generates an invitation card with the exact **per-object allowlist** (frozen revision or follow updates), role scope, and expiration, and helps open a dedicated **Tailscale Funnel** entry (`https://…/mcp`);
   - **Permission & risk note:** Start external web AIs or remote bots with a minimal allowlist and read-only/scoped review role by default. Granting full worker access lets that web client or remote bot directly read approved project shared sources and submit revisions — weigh that scope based on your trust in the platform or remote bot.
3. **Connect in the web client:** Paste the `https://…/mcp` URL into the web client's custom remote MCP settings (e.g., Gemini Web `Settings → Connected Apps → Custom Apps → Add`) and approve once in your browser.

---

## 6. Quick Practical Reference: Multi-Project Layout, Folder Shortcuts, MCP Activation & Troubleshooting

### 1. Managing Multiple Projects & Folder Layout (Toolkit, Ledger & Workspaces)

TaskCarry cleanly separates three folder layers — your **software toolkit**, each **project's sole ledger**, and your **worker workspaces** — making single projects and multi-project setups equally tidy:

| Folder Layer | What Lives Here | Recommended Setup |
| :--- | :--- | :--- |
| **1. TaskCarry Package Folder (Shared Toolkit)** | Extracted `START_HERE.md`, pinned runtime, and toolkit files | **Keep one fixed folder per computer** (note its path). Extract future releases to a new versioned folder; **we recommend not storing project ledgers or work outputs here**. |
| **2. Project Manager Folder (This Project's Sole Ledger)** | That project's SQLite ledger, workbench views, shared index, and local governance history | Create a dedicated **blank folder (this project's sole ledger)** per independent project and start its Manager Chat there. **We recommend not reusing a folder that other AI chat windows are already working in** (preventing accidental Git pushes of private governance records and avoiding Manager vs. Worker MCP conflicts in the same folder). |
| **3. Worker Folders (Workspaces)** | Actual folders where each role writes code, drafts docs, or saves assets | Leave **existing chats** in their **existing folders (original workspaces)** untouched; for **brand-new worker chats**, we recommend creating a dedicated **blank folder (new worker's workspace)** and starting a new chat window on it so each keeps its own clean workspace. |

**How should you split multiple projects? (One-line rule)**
- **Multiple streams or folders inside ONE larger project** (e.g., backend repo, frontend repo, design assets, and docs across 3–4 folders) that share decisions, files, and project lessons → **1 blank ledger folder + 1 Manager Chat** coordinates all of them.
- **Completely unrelated independent projects** (e.g., *Project A: E-commerce App* vs. *Project B: Personal Writing Tool* with separate goals, collaborators, backups, and Feishu groups) → **No need to redownload TaskCarry!** Reuse your computer's single toolkit path, create a **separate blank folder (each project's own sole ledger)** per project, and open a dedicated Manager Chat in each. Ledgers, lessons, Local Boards (auto-assigned distinct local ports), private Git backups, and Feishu alerts stay 100% isolated. *(The per-project and per-role connector name and the workspace route identify the right connection, including hosts with a shared user configuration.)*

### 2. How to Start a Chat Window on a Folder in Major Desktop AI Apps

Whenever [Getting Started](getting-started.md) or this manual says **"start a new chat window on a folder in your AI app,"** simply follow the steps for your app below (terminal CLI users simply `cd` into the target folder):

| AI App | Steps |
| :--- | :--- |
| **Codex** | **First press `Ctrl + O` (macOS `⌘ + O`) to add the target folder to the left sidebar and click Trust** → then click **New Chat** under that sidebar folder *(mount and trust the folder first so project-level MCP loads properly)* |
| **Antigravity** | Click **New Conversation** → choose **New / Add Project** → select the target folder *(an app "New Project" only attaches the folder — it does not create a second TaskCarry ledger)* |
| **WorkBuddy** | Click **New Chat / Start from Folder** → select the target folder |
| **Cursor / Windsurf<br>Trae / VS Code** | Menu `File → Open Folder` (`Ctrl + K` then `Ctrl + O`; macOS `⌘ + K` then `⌘ + O`), select the target folder and click Trust → then start a new chat *(including Cline / Roo Code plugins)* |
| **Claude Desktop** | Switch to the **Code** tab → click **Select Folder / Open Project** → select the target folder |

### 3. Activating MCP After Setup & Permission Guidance

Before writing, check the project, role, service name and exact file path in the preview. Codex uses project `.codex/config.toml`; Antigravity uses workspace `.agents/mcp_config.json`. WorkBuddy previews its selected project or user setting. Unrelated MCP entries are preserved. **Activate the connection in three steps.**

1. **Approve the config write** shown in the preview inside your setup or Manager Chat;
2. **Load the config (most reliable: fully restart your AI app once):** If your AI app explicitly supports hot-reloading MCP connections, you can refresh and jump to Step 3 to verify; most desktop AI apps do not refresh open windows automatically, so **a full app restart is the most reliable move** (closing only the window `×` often leaves the app running in the background; **on Windows, right-click the bottom-right system tray icon and quit completely before reopening; on macOS, press `⌘+Q` to quit and reopen**);
3. **Return to the original chat, click Trust if prompted, and verify live identity:** Ask the AI to verify its connection — **you are truly connected only when it accurately reports your project and role through its assigned connection (seeing a config file or stale tool cache on disk does not count)**.

**Two app-specific reminders:**
- **Codex:** Press `Ctrl+O` / `⌘+O` to add and trust the target folder in the sidebar first, start your chat under that folder, then fully restart Codex once after writing the config;
- **WorkBuddy:** A fresh installation defaults to workspace `.workbuddy/mcp.json`. An explicit or previously selected user scope, or a recognized existing user-level member connection, uses `~/.workbuddy/mcp.json`. Check the file named in the preview, fully reopen the host if needed, trust the matching connector and call `taskcarry_assignment`.

**Do you need to enable "Full Access / Unattended Permissions"?**
- **No — not required.** TaskCarry works under your AI app's default approval mode (you'll simply click Approve a few times during initial install, config writes, Git delivery, or launching the Local Board);
- If you prefer fewer prompts on a workspace you fully trust, you may optionally choose "Always allow TaskCarry MCP tools" or raise permissions for that workspace.

### 4. Connection or Visibility Issue? Check These 5 Layers in 1 Minute

| Layer | What to check | Quick fix |
| :--- | :--- | :--- |
| **1. Local Process** | Is the local MCP or network entry running? | Ask your Manager Chat for status, or check Local Board → Local tools. |
| **2. AI App Loading** | Did you fully restart the AI app (including quitting from the system tray / `⌘+Q`), click Trust, and write to the active config path? | Follow the 3-step activation above (Section 6.3) and check the app notes. |
| **3. Network Reachability (remote/web only)** | Is Machine A online? Does team `/join` use **Tailscale Serve** on the same private tailnet? Does web/bot `/mcp` use **Tailscale Funnel**? | Confirm the right entry is running on Machine A; never use a public Funnel URL for private `/join`. |
| **4. Auth & Membership** | Has the `/join` invite expired, or was this member revoked (`membership_inactive`)? | Request a fresh invite if unclaimed and expired; existing joined members stay valid until explicitly revoked. |
| **5. Source Scope** | Was the file only saved as a local checkpoint (not shared), or outside this role's allowlist? | Ask the author AI to share it, or verify exact ID & revision in Local Board → Shared work. |

> *Turned on "Share Recent 8 Turns" but teammates don't see a new exchange?* Check three things: ① Confirm the app is marked verified for auto-share in the [AI Client Support Table](#4-project-briefing-discussion-memos--opt-in-turn-sharing-v030) above; ② Confirm the turn started **after** flipping the switch on and was a completed human-typed question + AI reply (cross-thread forwards or interrupted turns are skipped); ③ If you just updated toolkit callback hooks, fully restart that AI app once and try a fresh turn.

<a id="move-project"></a>

### 5. Release Checks, Upgrading & Low-Level Commands
- **Check for updates:** Click **Check for Updates** in Local Board → Local tools, or ask your Manager Chat *"Check if a newer version is available"*; see **[Updating and Continuation](updating.md)** for upgrade steps.
- **CLI flags & manual fallback:** See **[Command Reference](../COMMANDS.md)** and **[Manual Setup](manual-setup.md)**.

[Move a project to another computer](updating.md#move-project)
