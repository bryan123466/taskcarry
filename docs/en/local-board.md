# Open your project board

In the project manager chat on your computer, ask **“Open this project’s local board.”** The board opens in your browser. Select **EN** if it opens in Chinese.

| Page | What you can check |
| --- | --- |
| Overview | Recent shares, submissions awaiting follow-up, attached versions and receipts. |
| Project briefing | The manager’s published snapshot, decisions and pointers. |
| Tasks & people | Task status, members and sharing switches for current chats. Retired chats keep their previously shared turns. |
| Shared materials | The task, author, revision and fingerprint for a source. |
| Local tools | Windows Feishu group settings, local Serve/Funnel status and a manual release check. |
| Project lessons (optional) | Explicitly recorded lessons, their conditions, source revisions and outcomes. |

The board reads project records on `127.0.0.1` with SQLite `mode=ro` and `query_only`. Controls for local settings require an explicit user action. Closing a browser tab leaves enabled group reminders running. A Windows wheel installation creates `Scripts/taskcarry-board.exe`; launch it to pick the ledger folder. The portable ZIP includes `taskcarry.cmd` for the command below.

![Two submissions awaiting review on the project overview](../assets/local-board-overview.en.png)

[All four tasks and the project team](../assets/local-board-tasks.en.png) · [All five submissions](../assets/local-board-submissions.en.png) · [Submissions on a narrow screen](../assets/local-board-submissions-mobile.en.png)

## Command-line entry

Run `taskcarry --project "<project control directory>" board --open` with an installed wheel. From the extracted Windows package, run `.\taskcarry.cmd --project "<project control directory>" board --open`.

To recreate the screenshots in a separate empty directory, run `python examples/local_board/drone_demo.py board-demo --language en --review-set` from the toolkit directory. Open the board for `board-demo/control`.
