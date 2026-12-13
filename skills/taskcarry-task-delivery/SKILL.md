---
name: taskcarry-task-delivery
description: Preserve task checkpoints or deliver stable project work through TaskCarry. Use at a clear break in unfinished work or when an artifact is ready to hand back.
---

When relevant previous work or a new correction can help this task, follow
[conditional project experience](references/conditional-experience.md). Query
only the needed scope, check current conditions and source versions, and record
an actual useful outcome when one exists. Do not demand a feedback form after
every read or turn a business suggestion into an executable recovery command.

# Task continuity and delivery / 接续与交付

Choose the action by what this turn produced.

- **Question or discussion / 日常问答** — Answer in the chat. When sharing is enabled, teammates can read the latest eight shared exchanges. Ordinary discussion needs no separate ledger entry. Share a discussion memo when explicitly requested.
- **Unfinished work / 阶段断点** — Save a `checkpoint` only when one of these conditions applies:
  1. You must pause or switch chats with checklist items still open.
  2. A failing test, an external dependency, or a pending user decision blocks further work.
  3. An intermediate artifact needs to be preserved so work can resume from it.

  Record what is done and where to resume using the checkpoint action exposed for your role. Continue routine edits without a checkpoint.

- **Finished artifact for a teammate or the user / 成品交付** — The author shares the exact version of the image, final copy, report or code package and submits a `worker_handback` in the same turn. On revision, reuse the artifact reference and handback ID, read their current revisions and submit the changed version. An existing receipt for identical content can be reused. An explicitly assigned review draft can also be handed back for review. The receiving party records its own review or acceptance.

When using an assigned governor/worker MCP channel, follow the [member workflow](references/worker-channel.md) first. Use its scoped tools and original task; do not fall through to unrestricted legacy task/register/submit calls that are absent from the member endpoint. The legacy route below remains for existing unbound installations.

On each substantive continuation, read the configured workbench current entry and its immutable view, then query Core for the original task and latest checkpoint. A view is guidance, not another task database. Keep effective professional instructions and responsibility. Report actual view consumption and native tool evidence when requested; an entry update does not initialize a project, receive history or adopt code. Use `facts` to retain corrected decisions with source/revision and predecessor relationships rather than overwriting historical understanding.

Read `taskcarry_context` for the named task, then continue from its evidence and next step. Keep source-qualified identity when several state sources contain the same local task ID. Read related effective decisions and their source/version before changing affected work; follow pagination and missing-evidence markers. Older stores may need explicit `upgrade` of derived indexes; that does not install a package. Users can give work directly in this chat; ordinary work need not pass through governance first. Reuse the stable task identity; register a genuinely missing task with `taskcarry_task`. Keep workstreams separate; a paused or quiet task is not necessarily overdue.

When recording a task note, checkpoint or delivery, include the actual findings, selected outputs, decision sources and next conditions that matter for continuation. Distinguish current verified state from last known state. Keep suggestions and unconfirmed understanding drafts separate from effective decisions. A correction retains its source and identifies affected tasks. Use supported fields; do not invent task revision APIs. For another chat, provide the smallest relevant saved references or a filled-in handoff if the host cannot read them.

A new chat opened in the same work folder with a [same-role invitation](../taskcarry-project-setup/references/onboarding.md#switch-a-worker-to-a-fresh-chat-in-the-same-workspace) verifies its original binding and starts with the current workbench and the references in the invitation. If the old chat failed mid-operation, also follow the [chat recovery procedure](../taskcarry-project-setup/references/onboarding.md#continue-an-original-task-when-its-chat-cannot-continue) and inspect actual effects before retrying. A recovered old chat reads the latest handoff before writing.

At a checkpoint boundary above, use `taskcarry_checkpoint` on an unbound installation. Select exact task-owned relative paths and record the next step and relevant decision. Checkpoints preserve saved work and selected Git layers; they do not capture unsaved editor buffers or declare delivery. Ordinary file checkpoints do not need Git. Avoid secret, unrelated and generated dependency files. Start `taskcarry_restore` into an empty independent destination. After interruption, inspect the original operation and target effects before the supported retry; never clear a nonempty target or overwrite later user changes just to retry.

For an authorized stable delivery, make a precise local Git commit, determine its base, and use `taskcarry_submit` with the exact changed path set. Supply cumulative lineage only when the newer commit covers the older delivered work from the same task; a later timestamp alone is insufficient. The delivery points to frozen commit content, so subsequent workspace edits remain independent.

Use the assigned real work directory and Git relationship verified during onboarding. A task ID or chat name does not isolate concurrent writes. `preserve` can plan and save exact selected files locally while retaining unrelated index/worktree state; its commit is not automatically a submitted stage or a remote backup. Selected paths with pre-existing staged intent require specific review instead of silently folding it into a save. Ordinary source directories and large external files remain valid references, with content coverage explicitly stated.

Large reference artifacts can use `taskcarry_artifact` with content identity and an optional backup path. A recorded location is not proof of an available, matching backup. Ordinary document saving does not create a Git stage or implement general non-Git delivery/intake. Record ignore/dismiss decisions only when the user made them. Sharing progress does not authorize merging every workspace or messaging other chats.

中文：保存、提交、交付、接收和业务验收分别报告。普通工作不等待治理事务。只有清单未完要暂停或换窗、测试或依赖卡住或待用户拍板、阶段半成品需要留档接续时，才存检查点。成品当轮沿原编号交回，后续修订保留版本关系。
