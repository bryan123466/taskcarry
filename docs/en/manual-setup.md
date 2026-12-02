# Manual setup and handoff fallback

[Quick start](getting-started.md) · [Operation manual](operation-manual.md) · [Updating and continuation](updating.md)

[Return to conversational onboarding](getting-started.md) · [简体中文](../zh-CN/manual-setup.md) · [繁體中文](../zh-TW/manual-setup.md) · [Command reference](../COMMANDS.md)

Use this fallback only for the step your governance assistant cannot complete. For a first installation, start with the [main guide](getting-started.md); for an existing installation, use [Update TaskCarry](updating.md). The paths below are synthetic examples to adapt consistently.

- [Install or inspect the fixed runtime](#install)
  - [Initialize only missing governance state](#governance)
- [Generate and load connection materials](#mcp)
  - [Connect a registered workbench](#workbench)
  - [Verify the actual window](#verify)
- [Transfer only missing old-chat context](#existing)
  - [Open a new work chat when needed](#agents)
- [Continue after interruption](#recovery)

<a id="install"></a>

## Install or inspect the fixed runtime

Inspect existing governance and its installed runtime first. Resume in place when they are usable. For a first installation, verify the whole ZIP. For an official package, use the separate `SHA256SUMS.txt` from its release. For an internal review package, use the whole-ZIP SHA-256 supplied separately with that delivery. Use PowerShell's `Get-FileHash` on the ZIP and compare all digits of the SHA-256. If the expected digest is missing or differs, verify the source before installing.

Extract the ZIP into an empty location and inspect its contents.

- If you see `TaskCarry/START_HERE.md` and `TaskCarry/toolkit/`, use that outer `TaskCarry` folder. The toolkit lives in the version folder under `toolkit/`.
- The older RC8 ZIP opens to a single `taskcarry-0.2.0rc8/` folder. For this layout, create an empty `TaskCarry/toolkit/` and place the extracted version folder inside.

In this example the extracted toolkit is `C:/TaskCarry/tools/TaskCarry`, the shared Python runtime is `C:/TaskCarry/runtime`, and this project’s manager folder is `C:/TaskCarry/control`. Substitute your actual locations and open the manager folder in your AI app.

With the Windows x64 package, use its launcher wherever the commands below invoke Python with `-m taskcarry`. After initialization, this command checks project status.

```powershell
& 'C:/TaskCarry/tools/TaskCarry/taskcarry.cmd' --project 'C:/TaskCarry/control' status
```

The portable package uses the wheel installation below. The version folder contains the release manifest, wheel and guides. It requires Python 3.11+. Git is needed for Git-backed saving.

Run these commands in PowerShell **only when the dedicated runtime does not already exist**. Installing the package does not create a new business project or authorize upgrading an existing runtime.

The commands below also check the included wheel against its entry in the version folder's `RELEASE_MANIFEST.json`. A missing or ambiguous entry, incorrect size or mismatched SHA-256 stops installation before creating the runtime. This check verifies consistency inside the package. Trust in the publisher depends on where you obtained the package and its whole-ZIP digest.

```powershell
& {
    $ErrorActionPreference = 'Stop'
    $taskcarryVersions = @(Get-ChildItem -LiteralPath 'C:/TaskCarry/tools/TaskCarry/toolkit' -Directory -Filter 'taskcarry-*')
    if ($taskcarryVersions.Count -ne 1) { throw 'Select the toolkit folder from the intended product ZIP.' }
    $taskcarryProductRoot = $taskcarryVersions[0].FullName
    $taskcarryManifest = Get-Content -LiteralPath (Join-Path $taskcarryProductRoot 'RELEASE_MANIFEST.json') -Raw -Encoding UTF8 | ConvertFrom-Json
    $taskcarryWheels = @(Get-ChildItem -LiteralPath (Join-Path $taskcarryProductRoot 'packages') -Filter '*.whl' -File)
    if ($taskcarryWheels.Count -ne 1) { throw 'Expected exactly one wheel in the selected product package.' }
    $taskcarryWheel = $taskcarryWheels[0]
    $taskcarryExpected = @($taskcarryManifest.files | Where-Object { $_.path -ceq ('packages/' + $taskcarryWheel.Name) })
    if ($taskcarryExpected.Count -ne 1 -or $taskcarryExpected[0].sha256 -notmatch '\A[0-9a-fA-F]{64}\z') { throw 'Missing or invalid wheel checksum in RELEASE_MANIFEST.json.' }
    $taskcarryActual = (Get-FileHash -LiteralPath $taskcarryWheel.FullName -Algorithm SHA256).Hash
    if ($taskcarryExpected[0].bytes -ne $taskcarryWheel.Length -or $taskcarryActual -ne $taskcarryExpected[0].sha256) { throw 'Wheel verification failed. Stop and obtain the correct product package.' }
    if (Test-Path -LiteralPath 'C:/TaskCarry/runtime') { throw 'Runtime already exists. Return to governance for inspection; do not reinstall.' }
    py -3 -m venv 'C:/TaskCarry/runtime'
    if ($LASTEXITCODE -ne 0) { throw 'Runtime creation failed. Inspect its actual state before continuing.' }
    & 'C:/TaskCarry/runtime/Scripts/python.exe' -I -X utf8 -m pip install --no-index --no-deps $taskcarryWheel.FullName
    if ($LASTEXITCODE -ne 0) { throw 'Package installation failed. Inspect its actual state before continuing.' }
    & 'C:/TaskCarry/runtime/Scripts/python.exe' -I -X utf8 -m taskcarry --project 'C:/TaskCarry/control' doctor
}
```

Before control initialization, doctor returns `NOT_INITIALIZED` without runtime details; this alone does not mean installation failed. After governance verifies that this control genuinely has no state and initializes it as described below, repeat the same doctor command to inspect the actual runtime and prerequisites. Interpret unavailable Git capabilities for the operation being attempted; do not recreate an existing store to clear a warning. Return the output to the governance chat and continue the same onboarding prompt.

<a id="governance"></a>

### Initialize only missing governance state

Governance first checks existing tasks, folders and prior outputs. When this control genuinely has no state, `init` creates governance state for it. That does not create a receiving baseline or prove that the business project is new. Ask governance to use the actual `init`, `workspace` and `task` contracts in the [command reference](../COMMANDS.md), preserving identities already present.

The optional [new-project scaffold](../../examples/windows_quickstart) is only for a confirmed new project. Its default is zero professional workspaces. It refuses existing destinations; after interruption, inspect actual results rather than deleting directories and rerunning. Existing projects use their real history and baseline.

<a id="mcp"></a>

## Generate and load connection materials

Save the reviewed JSON request as UTF-8 `C:/TaskCarry/control/setup-request.json` (the example input file, not the database). For the governance directory, its initial content is `{"mode":"preview"}`. Run:

```powershell
& 'C:/TaskCarry/runtime/Scripts/python.exe' -I -X utf8 -m taskcarry --project 'C:/TaskCarry/control' setup --input 'C:/TaskCarry/control/setup-request.json'
```

Review the proposed changes and conflicts. Within the authorized setup scope, change only `mode` to `install` and repeat the command. Keep the same candidate and parameters when resuming an interrupted install. Setup preserves modified user files and reports conflicts.

The generated `.taskcarry/codex.mcp.toml` is a **fragment**. In Codex, merge its selected `[mcp_servers.<name>]` table into the target chat's project-level `.codex/config.toml`: `C:/TaskCarry/control/.codex/config.toml` for governance, or `<registered-workbench>/.codex/config.toml` for that workbench. Preserve other settings and servers; do not replace the whole file or change global configuration. Keep the generated command/arguments: they use a fixed interpreter, isolated UTF-8 startup and the selected package location.

First check that the original chat's actual working directory matches the configured directory, and have governance supply its full path. Keep a chat already in the correct directory, with its history and original task identity. If the host has not opened and trusted that directory, complete these steps:

1. Press **Ctrl+O** in the current Windows Codex app; in other interfaces, choose **Open / Add project folder**.
2. Select the complete **original directory** supplied by governance. Do not create a replacement directory, copy files or **create a new chat**.
3. If a trust prompt appears, check the directory and confirm it. Record if no prompt appears.
4. Return to governance and reply, “I opened the specified directory,” stating whether a trust prompt appeared and whether you confirmed it. Governance uses the host's supported method to associate the original chat with that project and checks its identity, actual cwd and configuration.
5. Once governance confirms that configuration and associations are ready for all target directories in this batch, save ongoing work, then **quit and reopen Codex once** to load the new connections. Do not restart separately for each directory. Skip this step for connections already verified through native calls.
6. Return to the original governance chat and reply, “I restarted Codex,” then return to each original working chat to call native `taskcarry_doctor` and `taskcarry_status` as described below. Do not create replacement chats or reinstall.

This registers and trusts the configured original project directory while retaining the original chat and same control. In the Windows Codex validation for this guide, tools remained unavailable after trust and association, then native calls succeeded after restarting; this route therefore makes the restart explicit. Other hosts use their supported loading method, and successful connections need no repeated setup. Then follow [native verification](#verify) to check the actual version, interpreter, module, control, original task and latest checkpoint. Sidebar association or a completed restart does not replace these receipts. If calls still fail, retain the original error and let governance investigate the remaining gap.

For an original chat not attached to a project, first check its actual cwd and prefer supported association with that same directory while preserving its history. That label does not establish MCP availability: user or project settings and plugins may provide connections. Inspect actual tools without automatically editing user-level configuration. If directories differ, governance checks supported association or a continuation that preserves the history, using the same control. Writing a config in another folder does not connect the current chat. Setup does not choose a host folder, grant trust or reload the host. Follow the controls available in the current host; see the official [MCP configuration](https://learn.chatgpt.com/docs/extend/mcp?surface=app) and [configuration layers](https://learn.chatgpt.com/docs/config-file/config-basic).

Skills appear under `.agents/skills/`, including referenced method files. If not automatically discovered, explicitly read the needed `SKILL.md` and its references from that directory. Do not assume a new worktree inherits another directory's configuration. Verify each target window below; configuration files or a successful standalone stdio process do not prove native host loading.

<a id="workbench"></a>

### Connect a registered workbench

Group chats by real directory and reuse its workspace registration in the original control. Several active chats in one business directory share MCP and Skills while retaining their own original tasks. This is a **synthetic request**, not an instruction to create the example directory or tasks:

```json
{"mode":"preview","binding_mode":"directory","target":"<existing-project-directory>","workspace":"drone"}
```

Directory mode supplies `target` and `workspace` and omits `task_id`, so the directory does not pin every chat to one task. Target must match the registered workspace and its current Git identity. Save the verified request and run the preview command above, then review and install the same request with `mode: install`. Plan `connect` with the same `binding_mode: "directory"` and target; keep `--project` on the original control.

Existing single-task bindings can keep the default task mode, supplying `target`, `workspace` and `task_id` together; the task must exist in the same control. For example:

```json
{"mode":"preview","target":"<existing-project-directory>","workspace":"drone","task_id":"drone-software"}
```

Setup writes the directory's four Skills and references, MCP fragment and workbench materials. It does not create chats, tasks or another database. For shared-directory navigation, use `routing: "shared"` in the workbench plan; each target retains its actual `thread_id` and original `task_id`. The current chat selects its entry by its verified identity, never by picking the first task in the directory. Verify connection and record actual reading for each chat separately. Consider separate Git worktrees only when concurrent writes would conflict.

Historical source-only chats need neither MCP nor Git setup in their original windows. A plain document folder can also use control-bound CLI for checkpoints; do not invent Git registration just to save documents.

<a id="verify"></a>

### Verify the actual window

After host loading, ask that window to call native `taskcarry_doctor` and `taskcarry_status`. Check the actual version, interpreter, imported module, control and relevant task/workspace/checkpoint against the saved binding. Multiple servers require choosing the correct one. Do not accept a command-line result as proof that those native tools are exposed.

If MCP is unavailable, keep the raw error or missing-tool fact and use the fixed isolated CLI for authorized work:

```powershell
& 'C:/TaskCarry/runtime/Scripts/python.exe' -I -X utf8 -m taskcarry --project 'C:/TaskCarry/control' doctor
& 'C:/TaskCarry/runtime/Scripts/python.exe' -I -X utf8 -m taskcarry --project 'C:/TaskCarry/control' status
```

Record this as CLI evidence and leave native connection pending. For a tool update, preview/install managed files, review the active host config and reload separately; an installed version alone does not prove that an already running server changed. Uninstall removes unchanged managed files only, retaining modified files, governance data and active config that was merged manually.

<a id="existing"></a>

## Transfer only missing old-chat context

Use this route only when governance cannot read the relevant permitted history itself. Do not restart the original task. Paste into the **original work chat**:

```text
Prepare a minimal handoff for connecting this existing work to TaskCarry. Read current instructions and actual files. Report the project/task and its stable identity if known, actual working directory, Git root/branch/HEAD and WIP when applicable, confirmed decisions with sources, completed outputs and known acceptance, the exact unfinished position and next step. Separate facts, last-known information, suggestions and gaps. Retain the original work and history. Do not change files, register tasks or make a delivery for this summary.
```

Send the reply to **governance** with:

```text
Connect this handoff to our existing project. Verify the cited sources and real ownership, reuse known task/control identities and preserve WIP. Do not requeue already included results. Fill in only missing registration and connection steps under the onboarding authorization. Give me a ready-to-use continuation message for the original chat, with the verified control, runtime, task/workspace, Skill locations and next step. Identify what remains unverified.
```

Paste governance's completed message back into the original chat. Its connection check should load the relevant Skills, read the named task and effective decisions, and continue from the retained next step. This manual transfer is a fallback; it is not required after every piece of work.

<a id="agents"></a>

### Open a new work chat when needed

After agreeing a genuinely useful division, governance supplies the exact directory, responsibility, task identity and continuation content. If native chat creation is unavailable, open the new chat yourself in that directory and paste the prepared content. The number of new specialists may be zero. Preserve one main writer per task/write scope; inspect shared-directory conflicts before moving work.

<a id="recovery"></a>

## Continue after interruption

Say “Continue from the saved onboarding checklist; first check what actually happened.” Keep the original setup candidate and operation identity. A generated file, successful CLI check or saved schedule prompt proves only its own step. Changed user files or changed restore targets must be preserved, not overwritten to obtain a clean retry.

For ordinary checkpoints, start restore into an empty independent destination. If restore already produced effects and then lost its final receipt, let the supported recovery verify those effects and finish only missing bookkeeping. Do not manually empty the target. See the recovery Skill for the exact installed contract.

## Finish the complete checklist after a manual step

Return to the original governance chat and the same onboarding identity after each fallback action. Use `identify` before `init`; retain unknown or unsupported state. Existing local-path identities need an explicit `identity` plan before portable adoption; reading state never performs it automatically.

After registered-workbench `setup`, use a reviewed `connect` plan to merge project MCP settings. Then freeze and publish the selected governance view with `workbench`, using ignored private targets and preserving custom instructions and other services. Have the actual working chat read its current/view, original task and checkpoint, call native doctor/status and provide matching evidence. Trust/reload cannot be inferred from writing configuration. [Governance API](../GOVERNANCE_API.md) contains exact contracts; do not improvise database edits.

Complete local Git and verified author configuration, selected `preserve` saving, official update-source registration/check/assessment, the first bounded cycle and an isolated recovery rehearsal. Configure one morning report plus one or two absorption slots through the host, with exact native readback. Use `complete_v1` to report remaining standard items. Configuration, natural trigger, AI execution and report delivery stay separate; private remotes/cloud remain optional. The [feedback examples](user-feedback-examples.md) show the completion report.

An independently restored copy starts in standby. Its recovery receipt identifies `disabled_host_files`; old machine connection bytes are retained as evidence outside active configuration, then regenerated at the destination. Verify native bindings and explicit old-writer cessation before writer activation. A checkpoint-file restore is narrower than a full selected recovery set; see [the recovery reference](remote-and-multicomputer.md).
