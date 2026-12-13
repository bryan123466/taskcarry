<a id="scheduled-governance-that-stays-focused"></a>
<a id="choose-the-smallest-useful-arrangement"></a>
<a id="copy-into-the-existing-governance-chat"></a>
<a id="morning-summary-and-optional-observation"></a>
<a id="verify-the-connection-you-will-actually-use"></a>

# Scheduled governance in the original chat

[Three-step setup](getting-started.md) · [Feedback examples](user-feedback-examples.md) · [Technical contracts](../GOVERNANCE_API.md)

Use a manager chat to review new work when you return. If you choose scheduled governance, the host can run a report slot and one or two review slots in that same chat. Check the actual configuration, trigger, execution and delivery separately.

## The two kinds of slot

When you paste the invitation into a chosen chat, it leaves a receipt in this project. The manager picks it up during the next progress review or morning report. For example, “The inventory chat joined. It has recorded 12 exhibits and is waiting for the venue to confirm their dimensions.” The same receipt is announced once. You choose any further chats to invite and which results the project adopts. With manual governance, ask the manager “Which chats have joined?” to run the same check.

During an update, verify the running Core and read back the project rule used by the existing manager. The setup preview and `doctor` show the entry path, running version and Git source. After reloading, run the check in the chat that will do the work. [Update guide](updating.md)

| Slot | Work and user feedback |
|---|---|
| Morning report | Review selected current sources, facts, decisions, dependencies and health; continue authorized missing effects; check the official release channel and recovery coverage; save meaningful changes and deliver a concise report with necessary decisions and next work. |
| Absorption | Understand changed source revisions, retain evidence and judgments, update affected workbench views and verify consumption. No substantive change normally remains quiet. Necessary decisions or real failures can be surfaced without repeating already delivered questions. |

Each turn uses a bounded `cycle` with the original task, owner and exact resources. It distinguishes observed, understood, published and consumed, retaining an original continuation point if interrupted. Known issue/fix evidence is evaluated for applicability; recording a fix does not install it. Health needs recent evidence. Only real delivery receipts count toward follow-up on distinct dates.

Finding an official release does not authorize installing it. Private transfers use separately selected destinations and scope. This user-project schedule does not publish to the TaskCarry developer repository or silently dispatch messages to unrelated chats.

## Weekly review of older deliveries

The manager can use its existing Monday morning slot to check up to three previously received file versions with no recorded downstream use. Start with the earliest actual receipt. Identify each file by its reference, revision and content fingerprint. Check read receipts and later work that cites or uses that exact version. Exclude the author's own reading and the manager's intake review. Mark incomplete coverage as unknown.

Read each selected original against the promise made when it was received. Record whether the original judgment held, whether the material subsequently went out of date, and any missing evidence. Report the actual sample count, including zero, and the number of distinct handbacks. Record an extra manual review separately from the scheduled run and skip previously checked versions next time.

For a local operating fault with a known remedy, apply the authorized repair and verify the result. For a tool defect, share the conditions, expected result and observed failure with engineering. After the corrected package is in use, repeat the original check before retiring the workaround.

## Four evidence levels stay separate

| Evidence | What actually happened |
|---|---|
| Configuration readback | Every slot has the expected original chat, cwd, daily time/timezone, active state, fixed runtime and full prompt hash. |
| Natural trigger | The configured slot actually arrived at its scheduled time; a manual test is recorded separately. |
| AI execution | The original-chat AI read the relevant context, performed the authorized cycle and retained actual results. A delivered reminder alone does not prove execution. |
| Report delivery | The report actually reached its intended user location, with a delivery receipt. An internal result file alone is not delivery. |

TaskCarry prepares exact schedule plans; the host's native tools create/read them. Missing host support remains a concrete setup gap, not a hidden operating-system timer replacement. The environment must be available as required by its host. Current native tool visibility and actual execution determine acceptance; a prompt cannot grant permissions or wake AI by itself.

`complete_governance_ready` means required configuration, first-cycle and recovery checks passed. `natural_trigger_verified` requires all selected slots' actual triggers and execution; `closed_loop_verified` also requires complete governance readiness. Report slots include actual delivery. Awaiting the first natural trigger is not a failed run or grounds for fabricating evidence.

## Durable instruction for governance

> Continue this original governance chat using current project rules, its workbench view and original tasks. Reserve one bounded cycle with exact ownership/resources. Read only selected sources; understand revisions before updating facts, decisions and dependencies. Verify actual effects before resuming missing steps. Preserve professional instructions and WIP when publishing affected workbench entries, and distinguish publication from consumption. Check applicable issue/fix, evidence-qualified health, official release applicability and selected recovery coverage; do not install or upload without applicable authorization. Save meaningful local changes. In a report slot deliver the concise project report and record actual delivery; in an absorption slot stay quiet if unchanged. Preserve the original cycle and next step when waiting, do not revive completed history, and do not repeat necessary questions merely because the same day had another run.

The installed daily-governance Skill and `onboarding` schedule plan provide the exact profile-specific prompt. Use their generated prompt/hash for configuration, rather than treating the summary above as an acceptance receipt. See [complete feedback scenarios](user-feedback-examples.md) and [maintenance](governance-maintenance.md).

## What happens when a release is available

Governance explains the value for this project and offers maintenance now, a later window or skipping this candidate. After approval it preserves project data and original chats, verifies the actual running entry and keeps a rollback path that preserves work done since the change. A project can authorize private trials in advance and keep public release approval separate. [Core maintenance procedure](core-update-maintenance.md)
