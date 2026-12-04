# Getting Started

Install TaskCarry once per computer. Use the same installation for each chat on that computer.

<a id="install"></a>

**Windows x64.** From the [latest release](https://github.com/bryan123466/taskcarry/releases/latest), download the ZIP ending in `-Windows-x64.zip` and extract it to a fixed folder. It includes Python and Git. Give your AI chat the extracted folder path.

**Python 3.11+ on macOS, Linux, or Windows.** Use a virtual environment in a folder you intend to keep. On macOS or Linux you can create it with `python3 -m venv .venv` and activate it with `source .venv/bin/activate`. Run these commands in the active environment.

```sh
python -m pip install taskcarry
python -m taskcarry --help
python -c "import sys; print(sys.executable)"
```

The last command prints the interpreter path. Give your chat that path wherever this guide asks for the **toolkit path**.

- [Start a project on this computer](#manage) if it will hold the project ledger.
- [Join an existing project from another computer](#join) if you have an invitation from its manager.

---

### 10-Second Guide: How to Start a Chat Window on a Folder in Major Desktop AI Apps

Whenever a step below says **"start a new chat window on a folder in your AI app,"** simply follow the steps for your app below (terminal CLI users simply `cd` into the target folder):

| AI App | Steps |
| :--- | :--- |
| **Codex** | **First press `Ctrl + O` (macOS `⌘ + O`) to add the target folder to the left sidebar and click Trust** → then click **New Chat** under that sidebar folder *(mount and trust the folder first so project-level MCP loads properly)* |
| **Antigravity** | Click **New Conversation** → choose **New / Add Project** → select the target folder *(an app "New Project" only attaches the folder — it does not create a second TaskCarry ledger)* |
| **WorkBuddy** | Click **New Chat / Start from Folder** → select the target folder |
| **Cursor / Windsurf<br>Trae / VS Code** | Menu `File → Open Folder` (`Ctrl + K` then `Ctrl + O`; macOS `⌘ + K` then `⌘ + O`), select the target folder and click Trust → then start a new chat *(including Cline / Roo Code plugins)* |
| **Claude Desktop** | Switch to the **Code** tab → click **Select Folder / Open Project** → select the target folder |

---

<a id="manage"></a>

## Path A: Start / Manage Projects on Your Computer (3 Steps)

### Step 1 · Create the project’s ledger folder

Create a new, empty folder outside the code repository. This folder holds the project ledger. Each project gets its own ledger and manager chat, and the computer can reuse the same TaskCarry installation.

### Step 2: Start a Manager Chat on that blank folder and send one sentence
Use the table above to open a new chat on the ledger folder. Substitute the ZIP folder or the Python interpreter path you noted during installation.

> “TaskCarry is installed at `[toolkit path]`. Please set up this folder as my project’s manager workspace.”

> *Tip:* Because the Manager Chat coordinates scope, setup, and reviews across the project, **use one of your stronger flagship models for this Manager Chat** — everything downstream will run much more smoothly.

The AI will ask whether you want to manage a project or join an existing one — choose **"Manage a project here"**. It previews every config change before writing (**works under default approval mode — full unattended permissions are not required**).

### Step 3: Fully restart once to activate + connect your working chats
1. **Activate MCP (universal 3 steps):**
   - Approve the previewed MCP config write;
   - **Fully restart your AI app once** (on Windows, quit completely from the bottom-right system tray before reopening; on macOS, press `⌘+Q` to quit and reopen — closing only the window is not enough);
   - Return to the original chat and click **Trust** if prompted.
2. **Connect any number of working chats (existing chats stay put; new roles get blank folders):**
   - Your **Manager Chat** gives you a short **join prompt**.
   - **Existing working chats:** Leave them in their **existing folders (original workspaces)** and paste the join prompt right in (1, 2, or more — even across different AI apps);
   - **Starting a brand-new worker chat:** We recommend creating a dedicated **blank folder (new worker's workspace)**, starting a new chat window on that folder in your AI app, and pasting the join prompt there.
   - After approving the member connection, fully restart that AI app, return to the same chat, and ask it to report the project and role through its new connection.
3. **Open the Local Board & optionally enable chat sharing (`v0.3.0`):**
   - Ask the manager to **open the local project board**. The Windows archive provides `taskcarry.cmd --project "<ledger folder>" board --open`. For a pip installation, use `python -m taskcarry --project "<ledger folder>" board --open` in the same environment.
   - **Chat turns stay private by default:** To let other AIs read a chat's latest 8 visible exchanges, flip the toggle beneath that member card in Local Board → **Tasks & people** (works for both local and supported remote teammates — no app restart needed).

---

<a id="join"></a>

## Path B: Join an Existing Team Project on Another Computer

> **⚠️ Prerequisites (~2 minutes):**
> 1. **Put both PCs on the same private Tailscale network (Tailnet):** Install [Tailscale](https://tailscale.com/download) on both PCs and sign in with the same account or join **[the same team Tailnet (setup steps)](operation-manual.md#how-to-set-up-a-private-tailscale-network-tailnet)**, confirming both show online;
> 2. **Generate a `/join` invite on Machine A:** Tell Machine A's **Manager Chat**: *"Start the cross-machine team entry with Tailscale Serve and generate a `/join` invitation for another computer."* (Verifies private device identity — no shared disk, no cloud-synced SQLite.)
>
> Machine A keeps the ledger and the manager chat. All roles on Machine B can use one local installation of TaskCarry.

### Step 1 · Locate TaskCarry on Machine B

If this computer still needs TaskCarry, use the [installation instructions](#install) above. Use the ZIP folder or interpreter path on **Machine B** when giving the invitation to a chat.

### Step 2: Claim the `/join` invite based on your setup
- **New role.** Open a new chat on an empty working folder for that role.
- **Existing chat.** Keep using it in its current working folder.
- **Several roles.** Ask the manager for a separate invitation for each role and paste it into the corresponding chat.

Give the selected chat both its local toolkit path and the invitation.

> “TaskCarry is installed at `[Machine B toolkit path]`. Join the existing project from this chat using `[paste Machine A’s /join invitation]`.”

Review the preview (project name, assigned role, config scope, and server name) and approve writing the local member MCP config *(trust the preview contract during normal onboarding — no need to audit source files)*.

### Step 3: Fully restart & trust once, then start working
After approving the settings, fully quit and reopen the AI app. On Windows, exit from the system tray if the app is still running. On macOS, use `⌘+Q`. Return to the same chat and click **Trust** if prompted.

> *Cross-machine recent-8-turn sharing (e.g., WorkBuddy):* Off by default after joining — whenever you want it on, flip that member card's switch inside Machine A's Local Board and keep chatting normally on Machine B/C.\
> *Need to revoke access later?* Tell Machine A's Manager Chat *"Revoke access for [member]"* — reads and writes immediately return `membership_inactive` without interrupting teammates or losing prior work (see [Operation Manual · Advanced 2](operation-manual.md#advanced-2-invite-another-computer-to-join-your-team-tailscale-serve--join)).

---

## 10-Second Connection Check

Ask any connected chat one plain question:
- **Ask your Manager Chat:** *"Which working chats have joined, and what is each one working on?"*
- **Ask a Working Chat:** *"Check my role, current task, and latest shared sources."*

Ask the chat to use its native TaskCarry connection. When it reports the expected project and role, the connection is working. For app-specific settings, reload or trust prompts, see [MCP activation by AI app](operation-manual.md#3-activating-mcp-after-setup--permission-guidance).

---

## Everyday Lifesaver: Chat Sluggish, Compacted, or Switching AIs? (3-Step Handoff)

Whenever a long chat turns **sluggish, hits compaction, won't open, or you want a different AI to take over**, **never reinstall TaskCarry, never revoke the role, and no need to message the sluggish old window** — switch cleanly in 3 steps:

1. Tell your **Manager Chat**: *"Please continue `[task name / role]` in a fresh chat, keeping the original working folder and task — give me a continuation invite."*
2. Open a fresh chat on the **original working folder** and paste the invite right in *(when that app already has the MCP loaded, no reconfigure or restart is needed; if switching to an unconnected app or second PC, complete the normal one-time onboarding above)*.
3. Do a 10-second check on role, saved progress, and latest shared revisions, then let your Manager Chat route future workbenches to the new chat — done.

> Full steps (including replacing an unavailable Manager Chat) in **[Updating & Continuation · Section 4](updating.md#4-continuing-when-a-chat-compacts-crashes-or-you-switch-ai-apps)**. *(3-step same-role fresh-chat continuation live-verified on Codex Desktop.)*

---

## Recommended Next Upgrades (Optional)

Every feature below is natively supported — just ask your Manager Chat when ready. Click any item to jump straight to its section in the **[Operation Manual](operation-manual.md)**:

1. **[Most Recommended · Long-Running Hardening](operation-manual.md#advanced-1-most-recommended-long-running-project-hardening-scheduled-sweeps-private-git-backup--restore-drill):** Scheduled light sweeps in supporting AI apps, private Git remote backup (disaster safety + cross-machine code branches), and occasional standby restore drills;
2. **[Windows Feishu Zero-Token Alerts](operation-manual.md#advanced-3-windows-feishu-zero-token-group-alerts-configured-inside-local-board):** Configure right inside Local Board → Local tools (`0` LLM calls);
3. **[Web AIs & Remote Bots](operation-manual.md#advanced-4-invite-web-ais-or-remote-ai-bots-tailscale-funnel--mcp):** Scoped allowlist access via `Tailscale Funnel /mcp` for Gemini Web, other remote-MCP web apps, or remote bots.

---

## Do You Need to Change How You Talk to AI?

**No — keep working with your AI chats the exact way you already do.**
- **Stage checkpoints, versioned sharing under stable IDs, WIP-safe Git commits, and on-the-fly conditional experience checks as your AI works** are already built into TaskCarry's skills and rules — no need to memorize commands or micromanage every turn;
- **Fast Onboarding Briefing & Cross-AI / Cross-Machine Continuity (`v0.3.0`):** Newly joined full members read the concise 2-page Project Briefing first and drill down to historical sources on demand; to pick up a conversation in another AI or on another PC, simply use the teammate's normal role label and say **"Check what I just talked about with `[role]`"** (reads the latest 8 shared visible turns) or **"Check the discussion memo on `[topic]`"** — no need to memorize internal binding IDs ([see Operation Manual · Section 3.4](operation-manual.md#4-project-briefing-discussion-memos--opt-in-turn-sharing-v030));
- Ask your **Manager Chat** in plain language only for project-level changes (adding chats, moving a role to a new AI, bringing in another PC, or revoking access).

### Two More Guides You'll Likely Need Later
- **[Moving to a new computer or reinstalling your OS?](updating.md#3-moving-to-a-new-computer-or-recovering-after-an-os-reinstall):** Restore into read-only `standby`, verify history, then complete single-writer handoff;
- **[Managing multiple independent projects on one computer?](operation-manual.md#1-managing-multiple-projects--folder-layout-toolkit-ledger--workspaces):** Keep one toolkit package and give each independent project its own blank ledger folder and Manager Chat.

Need status definitions or troubleshooting? See the **[Operation Manual](operation-manual.md)**. Upgrading an earlier TaskCarry setup? See **[Updating and Continuation](updating.md)**.
