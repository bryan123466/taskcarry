# Updating and Continuation

Already running an earlier version of TaskCarry (such as `v0.2.0`), moving to a new computer, or picking up after a compacted chat? Follow this guide — **your existing tasks, revision history, and custom rules stay intact.**

---

## 1. Check First, Upgrade Only When Ready

TaskCarry strictly separates **checking for a release** from **installing it** — checking never overwrites your live setup, and offline checks report as unverified rather than falsely claiming you're up to date.

Two ways to check for a new official release:
- **In the Local Board (one click):** Open Local Board → **`Local tools → Check for Updates`** to compare your running version against official GitHub Releases on demand;
- **In your Manager Chat:** Return to your existing **Manager Chat** and say:
  > **"Check if a newer TaskCarry release is available and help me assess whether to upgrade."**

---

## 2. Smooth Upgrade from an Earlier Version (e.g., `v0.2.0` → `v0.3.0`)

Always upgrade **inside your original Manager Chat** — do not spin up a second manager:

1. **Download into a fresh version folder:** Grab the official release archive from GitHub Releases and extract it into a **new, separate folder** (keep the older folder untouched until verification finishes).
2. **Ask your original Manager Chat to guide the upgrade:** Send the extracted path to your **Manager Chat**:
   > **"I downloaded the new TaskCarry package at `[new package path]`. Please assess and smoothly upgrade this project while preserving my custom rules and history."**
3. **Review the plan & build an isolated runtime (including board launcher & chat hooks):**
   - Your Manager Chat verifies package checksums, prepares an isolated new runtime alongside the old one, and previews any diffs against your customized skills, rules, or configs so you approve before anything changes;
   - Also have your Manager Chat verify that your **desktop Local Board launcher (`taskcarry-board.exe` shortcut) and per-workspace chat callback hooks** point to the newly adopted version folder so existing roles, bound chats, and sharing toggles carry forward cleanly *(if upgrading from an early single-turn preview, the previously shared turn carries over and rolls up to the latest 8 turns going forward)*.
4. **Fully restart affected AI apps & verify loaded versions:**
   - **Fully restart the AI apps** hosting your Manager Chat and working chats (on Windows, quit completely from the bottom-right system tray before reopening; on macOS, use `⌘+Q` to quit and reopen);
   - Return to the original chats and ask: *"Verify the TaskCarry version you actually loaded and confirm my existing tasks and shared sources are intact."*
   - *Note:* Installing a new package does not automatically hot-swap already-open chats — **always confirm the version reported back after a full restart.**

### Upgrading a Multi-Computer Team
1. **Upgrade the host computer (Machine A) first:** Complete the 4 steps above on Machine A and confirm both your Manager Chat and Local Board read existing tasks and revisions cleanly.
2. **Smoothly upgrade the second computer (Machine B / C):**
   - Extract the same new unified package on Machine B / C into a **new, separate folder** (do not overwrite the older package folder);
   - Return to **any connected working chat on that computer**, send it the new package path, and say: **"I downloaded the new TaskCarry package at `[new package path]`. Please inspect it and smoothly upgrade this machine's member connection and chat callbacks while keeping my existing role, session, credentials, and config scope."**
   - **Fully restart the affected AI app once** and verify the loaded version — your existing member credentials, submitted deliverables, bound session, and Machine A's Local Board sharing toggle all stay intact, with **no need** to request a new `/join` invite from Machine A.

---

<a id="move-project"></a>

## 3. Moving to a New Computer or Recovering After an OS Reinstall

1. **Keep verified backups beforehand** (a private Git remote is the easiest day-to-day safety net — see [Operation Manual · Advanced 1](operation-manual.md#advanced-1-most-recommended-long-running-project-hardening-scheduled-sweeps-private-git-backup--restore-drill)).
2. **Restore into a blank folder (this project's sole ledger) in read-only `standby`:**
   - First follow **[Getting Started · Path A (Steps 1–2)](getting-started.md#path-a-start--manage-projects-on-your-computer-3-steps)** on the new computer to unzip the latest TaskCarry package into a **fixed folder (shared toolkit — note its path)**, then create a **blank folder (this project's sole ledger)** and start a new chat on that folder in your AI app;
   - Do **not** initialize a blank project — tell that fresh chat: **"I downloaded TaskCarry at `[package path]`. Please follow the instructions inside to install the runtime, then restore my existing project into read-only `standby` from my private Git remote (or backup archive at `[backup path]`) instead of creating a new ledger."**
   - To prevent split-brain writes across two computers, restored replicas **boot in read-only `standby` by default** so you can inspect your history safely first.
3. **Confirm data, then complete single-writer handoff directly:**
   - Once you verify your tasks, shared revisions, and project lessons are intact, tell the new computer's Manager Chat: **"History is verified — complete the single-writer handoff so this computer takes over."**
   - **If the old computer is dead, wiped, or retired:** You do not need to touch it at all — finish the handoff on the new machine and re-enable any cross-machine entries or Feishu alerts from the new Manager Chat.
   - **If the old computer will come back online later (preventing stale writes):**
     1. **Cut off old access from the new PC first:** Have the new Manager Chat disable or reissue any old remote member credentials and remote entries;
     2. **Disable this project's old entries & MCP on the old PC once booted:**
        - **No need to shut down your Tailscale app itself** (other Tailscale services stay unaffected) — only stop this project's old remote forwarding entry and any old host-level scheduled sweeps;
        - If Windows Feishu alerts were enabled on the old PC, remember the notifier runs as a **separate background process independent of MCP** — open the old project's Local Board → `Local tools → Feishu group alerts → Disable & clear credentials` (or have the old Manager Chat stop it);
        - Disconnect this project's old MCP entry on the old PC (ask the old Manager Chat to confirm migration and disable its MCP config, or manually disable/remove the old TaskCarry MCP entry in your AI app settings);
        - Finally, **archive the old Manager Chat** and rename the old governance folder (e.g., append `-archived`) so you never accidentally write to it again.

---

## 4. Continuing When a Chat Compacts, Crashes, or You Switch AI Apps

> **When should you proactively start a fresh chat?** While working along one steady stream, you don't need to restart chats out of fear of compaction — your checkpoints, exact revisions, and project lessons stay safe in the ledger. However, if a long chat becomes **noticeably sluggish, repeats the same mistake twice, or you're pivoting to a major new phase**, switch cleanly to a fresh window below — **no need to message the sluggish old chat for a handoff essay** (saved checkpoints, shared revisions, and any enabled recent 8 turns carry straight over; just make sure any last-minute local file edit is saved to disk).

**Never reinstall TaskCarry or reset your project ledger just because a chat window hit compaction or broke — hand the role straight to a fresh chat:**

### Case 1: A Working Chat Gets Sluggish, Compacts, Crashes, or You Want a Different AI (3-Step Handoff)

1. **Ask your Manager Chat for a continuation invite:**
   - Tell your **Manager Chat**: *"Please continue `[task name / role]` in a fresh chat, keeping the original working folder and task — give me a continuation invite."*
   - Your Manager Chat generates a short continuation invite carrying the original working folder, role and task, current workbench, latest checkpoint, and upcoming deliverable IDs/revisions (or a `/join` invite for a remote role).
2. **Open a fresh chat on the original working folder and paste the invite:**
   - Start a fresh chat on the **original working folder** and paste the invite right in — **when that app already has the MCP connection loaded, no reconfigure or restart is needed** *(if switching to an AI app or computer not yet connected to this project, follow the normal one-time onboarding flow: see **[Getting Started · Connect Working Chats](getting-started.md#step-3-fully-restart-once-to-activate--connect-your-working-chats)** and **[MCP Activation Steps](operation-manual.md#3-activating-mcp-after-setup--permission-guidance)** for a new local app, or **[Getting Started · Path B](getting-started.md#path-b-join-an-existing-team-project-on-another-computer)** for another computer)*.
3. **10-second check & route future workbenches to the new chat:**
   - Once the new chat confirms its role, last saved progress, latest shared revisions, and next step, have your Manager Chat publish the workbench to the new chat and name the old chat it replaces (`replaces_thread_id`). The old switch leaves the member card. Previously shared exchanges remain readable, and the new chat has its own sharing setting.
   - **No need to message the old chat or revoke the role:** archive it or keep it for reference *(only revoke old credentials via `membership_inactive` when retiring a remote computer)*.

> *Verification note: This 3-step same-role fresh-chat continuation has been live-verified on Codex Desktop.*

### Case 2: What If the Manager Chat Itself Compacts or Won't Open?
- **Replacing the Manager Chat on the same computer:** Start a fresh chat on your original project ledger folder in your AI app, and say: **"The previous Manager Chat is unavailable. Read the existing TaskCarry state and task history in this folder and take over as this project's Manager Chat without re-initializing over the existing database."** If you had scheduled sweeps attached to the old Manager Chat, disable them so they don't duplicate, and **archive the old Manager Chat**.
- **If the entire host computer died:** Follow **[Section 3](#3-moving-to-a-new-computer-or-recovering-after-an-os-reinstall)** to restore from backup on your new computer and complete single-writer handoff.

Need status definitions or troubleshooting? See the **[Operation Manual](operation-manual.md)**.
