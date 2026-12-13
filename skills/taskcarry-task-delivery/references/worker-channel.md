# Work as an assigned project member

Use this route when native `worker_brief`, `source_share`, `worker_handback` and role-bound tools are present. Read native `identify` and the current role/task/source pages first. Keep the original task and conversation. Do not initialize a second control or bypass a denied worker operation with the unrestricted CLI. Ordinary assignment changes take effect on each call without editing client configuration.

## Read and review

An ordinary message continuing the project in the existing working chat triggers the update check. On that work turn, read the current assignment and the workbench or relevant shared-source revisions using the connected project's tools. If a relevant revision changed, open the new original before acting and mention the change when it affects the user's work. If the last-read revision is still current, continue directly. The HTTPS team entry exposes `taskcarry_assignment.current_workbench` and the live `membership` term; the stdio entry exposes `worker_brief` and exact shared sources. A source pinned in an older assignment keeps its historical version. A personal chat diary provides local continuity; an authorized project share makes the selected work available to colleagues. Idle chats need no polling or separate wake-up.

Default to the project's exact shared sources: `reference_id`, `revision`, `content_sha256`. Read text pages to the needed coverage; acquire images into your assigned directory and actually view them. Project visibility does not grant unrestricted filesystem access to every member's drafts. Explicit user-authorized local review can be valid, but label its origin; it is not proof that a remote collaborator can obtain the file. A checkpoint alone does not publish its files.

When work is ready for the requested user/colleague review, share the selected material within existing project-sharing authorization in the same work turn. Do not wait for governor approval, a scheduled round or user relay merely to expose a requested review draft. Select files deliberately; never publish an entire workspace or checkpoint by default. If scope was not granted or publication failed, report that actual condition.

Use `source_share` for one file, or `source_share_set` when available for a selected multi-file review set. Each uses plan, review, execute. Inspect all plan pages for exact paths, revisions and hashes. A set applies atomically; a changed member file or revision rejects the whole unpublished set. A failed receipt can retry the same plan after checking actual effects. When the set tool is absent, individual shares remain supported; do not claim the installed client has a tool it does not list.

Keep the same `reference_id` and advance `revision` for revisions of the same logical document/image. Distinct alternatives that coexist can have distinct IDs. Read current revision rather than inventing a new ID to evade a conflict. Historical exact bytes and earlier decisions remain available subject to current access policy.

## Hand back before or after final drafting

When you finish a deliverable intended for another role or the user, share its exact source and submit the handback yourself in that turn. For a revision, retain the source reference and handback ID. On a limited HTTPS assignment that exposes `submit_draft`, use its assigned manuscript slot and verify the returned handback revision. Ordinary chat uses the selected conversation-sharing setting. For unfinished work, use the three checkpoint conditions in the [delivery Skill](../SKILL.md).

When the share or draft tool offers `display_title`, name the artifact in the team's working language, for example “Entrance signage layout” or “Reviewer comments on the visitor guide”. Use a title suitable for the project's notification group. Each item in a review set can have its own title. Keep the stable reference for later revisions.

`worker_handback` can submit a review request; it does not require final copy. Use `state=submitted` when governor action is requested, with summary and next step stating what needs review or decision. A `draft` record is saved work and is not the submitted pending queue. Preserve a stable handback identity and revise it for subsequent rounds. Reference exact source versions. Do not overwrite a previous governor disposition to make the latest draft appear received.

For code, keep the exact base/commit/changed paths; the existing Git submit and receiving engine still checks actual objects. For documents and images, Git is not a prerequisite. Save progress or selected checkpoints through `worker_report`; a checkpoint is neither a delivery nor business acceptance.

After governor review, read the exact disposition and its sources. Report acquired/read evidence only for this actual conversation; never attest for another AI. Do not equate published, transferred, read, received and business accepted. Users drive the work in their original chats. Scheduling is optional and is not autonomous control of other AI windows.

## Team discussions and project history

For a connected team, start with the latest project brief from `project_overview`. Use `project_history` to follow a specific decision or previous version. In an active work chat, find team discussions by participant and topic with `discussion`. Read the memo first. Use the returned source and turn pointers when a question calls for the original wording.

Share a substantive discussion with `discussion_update` on your own task and workspace. Keep the topic ID for follow-up replies, cite the revision, and distinguish open proposals from registered decisions. A reply can request attention through the project's chosen group notification settings. In a conversation the owner has enabled for visible-turn capture, `include_current_turn` links the memo to the final turn when the source completes it.

The owner controls **Save transcript** separately for each supported local manager or worker chat under **Tasks & people → Members**. Once enabled, the adapter shares complete user questions and final replies. Each chat retains its last 8 shared exchanges. Turning it off stops new sharing and keeps the existing exchanges available. Check your role brief or call `taskcarry_turn_read` for your sharing settings. Use `owner` to find a colleague’s shared chats, `conversation_id` to list the turn pointers, and the turn ID and revision to read the exact exchange. Preserve durable conclusions in a discussion note or project decision.

Codex sharing verifies the local history response before saving a turn. A Codex update can keep working with the same format. If the format changes, the member card shows the problem and the last verified turn stays available. An explicitly archived or replaced chat leaves the active list. Its existing shared turns keep their original references. Select the new chat and its own sharing setting on its member card.

## Offline Git member

An offline endpoint is a last-known view plus an outbox, not another project task/decision ledger. Join a governor-approved exact project/member/view from a pinned Git source, using an independently confirmed packet SHA-256 and explicit local workspace mappings. Use `endpoint` join/refresh plan then execute in a separate existing directory. `--offline mcp` exposes cached reads and selected outgoing work. The governor checks current authority, task basis and revisions when importing the exact reply commit.

Fetch/push only the configured authorized ref and selected packet, using the existing Git/transfer procedures. Do not sync active SQLite, entire `.git`, credentials or an arbitrary folder. Selected local HEAD/index/worktree preservation is immutable file-layer content; it is not another task ledger or proof of a whole repository recovery. Cached previously granted bytes cannot be remotely erased; revocation prevents future central access/import.

中文：待评审就共享选定成果；回交可以请求评审，同稿递增版本、不同备选分别留存。保存、共享、提交评审、治理收录和业务验收分别记录。新工具未安装时沿用现有入口，不以目录存在冒充通道接通。
