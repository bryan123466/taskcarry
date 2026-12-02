# Work with other AI tools in one project

Keep working in your own AI chat. The project governor maintains shared progress and coordinates reviews. In a new chat, confirm that the active connection identifies your assigned role.

## Join on the same computer

You can start from the worker’s chat. Keep its existing work folder, or open an empty work folder for a new role. Say, “The project records are at [manager folder]. I’d like to join as a new member to work on [assignment].” If this role already has a local connection, verify the assignment and continue. Otherwise, the existing manager assigns the role and supplies the connection as described below.

Ask the governor to add an AI worker to a project already managed by TaskCarry, with its role, original task and existing work preserved. The governor binds the member and actual work directory, then plans and executes `worker_connect` to generate role-specific MCP materials and the bundled working method.

- Merge the selected JSON/TOML service into a client that supports local stdio MCP. Project-level Codex merging preserves unrelated servers, model settings and user edits; it does not change user-level configuration.
- Reload only as required by that client. In the actual original chat, call `identify` and read the role/task/source pages. A generated file alone does not prove a native connection.
- Ordinary assignment changes are checked on every server call; they do not require repeated configuration edits or restarts.

Workers can read the authorized global directory and shared originals, while writes stay within their assignments. Share selected work as soon as it is ready for the requested review within existing authorization. `source_share_set` plans an explicit multi-file set; inspect all plan pages before executing it. A handback can request review before finalization. Revisions of the same artifact keep their identity; earlier bytes and review decisions remain separate.

Later, say “Let's continue” in the same chat. The worker checks for changes to its workbench and shared project materials, reads relevant new revisions, and continues the task. You can close the chat between work sessions.

## Join a team from WorkBuddy on another computer

Use the same toolkit as the manager. If this computer needs a copy, extract it to a fixed location. Stay in the original working chat, or open a separate work folder in WorkBuddy for a new role. Tell it, “I extracted TaskCarry to [toolkit path]. I want to join a project already managed by TaskCarry.”

WorkBuddy previews the exact service name and configuration file. A fresh workspace defaults to `.workbuddy/mcp.json`. An existing selection or a host using the member’s user-level entry can reuse `~/.workbuddy/mcp.json`. Use the path in the preview. The service name distinguishes the project and role. After applying the change, fully reopen the host if prompted, trust that connection and call `taskcarry_assignment` in the working chat.

Team membership stays active by default. The manager may set a deadline to join. Members who joined in time keep working until the manager revokes access or a separately agreed end date arrives.

For a fresh chat in the same role, ask the manager for continuation of the existing assignment. Open a new chat on its original work folder and paste the continuation instruction. Verify the project, role, task, latest workbench and stopping point. The [continuation guide](updating.md) covers shared turns, which are separately controlled per conversation. Use `taskcarry_member_lookup` to resolve a teammate, read the discussion memo first and request an exact shared turn when useful.

## Join another computer through Git

The governor and local AI use the existing Git setup and transfer method for the authorized repository and branches:

1. Plan/execute `worker_exchange(operation=invite)` to associate the member with an actual repository, remote, exact input ref and packet path. Packet text or Git author names cannot grant authority.
2. Export selected exact sources and compact project/role directories. Export writes only the chosen packet. Commit that path and push the agreed ref under existing authorization; supply the full commit, packet SHA-256 and project/member identity.
3. On the other computer, use the same TaskCarry package and fetch the exact commit. In a separate existing endpoint directory, plan `endpoint(action=join_plan)` with independently checked identities/hash and explicit local workspace mappings, then execute. This creates a cache/outbox, not a second task or decision database.
4. Use `--project <endpoint-directory> --offline mcp` for cached text reads and local acquisition of images. Results are last-known observations, never a claim of the governor's current state.
5. Use `endpoint(action=reply_plan)` and execute to freeze selected sources, handbacks or this chat's reading reports. Commit/push only the agreed packet. Code contributions also name their exact base/commit/paths; the governor needs the actual Git objects.
6. The governor fetches, plans `worker_exchange(operation=import)` for the full commit and executes after review. Current scope, task basis and revision checks precede registration; normal governor review follows. Duplicate deliveries reuse exact records; late packets cannot overwrite newer decisions.
7. Export the resulting view. The worker fetches its exact commit/hash, uses `refresh_plan` and execute, and reads the disposition.

An authorized local AI can perform these steps; the user need not hand-author packet fields. The CLI uses the same engine, for example `python -m taskcarry --project <directory> endpoint --input <arguments-file>`. Credentials remain in the local Git credential system.

## Preserve work accurately

Optional local preservation captures only selected HEAD/index/worktree file layers with exact bytes, including line endings. A packet is not a whole repository backup. Project recovery retains the registered source versions, packets and selected layers; old invitations, member mappings and plans are inert in a restored replica until explicitly rebound.

The project records publication, acquisition, reading, receipt and business acceptance separately. Work continues when a user returns to a chat or starts an optional schedule. For a remote teammate or web AI, follow the private Serve or public Funnel steps in the [operation manual](operation-manual.md).
