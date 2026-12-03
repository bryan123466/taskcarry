# 開啟專案看板

在本機的專案管家對話中說 **「開啟這個專案的本機看板」**，管家就能在瀏覽器裡開啟看板。

| 頁面 | 可以查看或操作的內容 |
| --- | --- |
| 專案總覽 | 最近共享、待跟進交稿、各版附件與收件記錄。 |
| 全局簡報 | 管家已發布的快照、決定與原件索引。 |
| 任務與成員 | 任務狀態、成員及目前對話的共享開關。舊視窗退場後，既有共享輪次仍可查閱。 |
| 共享資料 | 關聯任務、共享者、版次與資料指紋。 |
| 本機工具 | Windows 飛書群設定、本機 Serve/Funnel 狀態與按需檢查更新。 |
| 專案經驗（可選） | 明確登記的經驗、適用前提、來源版次及實際結果。 |

看板在 `127.0.0.1` 透過 SQLite `mode=ro` 與 `query_only` 讀取專案記錄。使用者可以主動更改本機設定；關閉瀏覽器分頁後，已開啟的群組提醒繼續傳送。在 Windows 安裝 wheel 後，可開啟 `Scripts/taskcarry-board.exe` 選擇帳本資料夾。免安裝 ZIP 可用下方的 `taskcarry.cmd` 指令。

[中文總覽畫面](../assets/local-board-overview.zh-CN.png) · [中文任務清單](../assets/local-board-tasks.zh-CN.png) · [英文看板與畫面](../en/local-board.md)

已透過 wheel 安裝時，執行 `taskcarry --project "<專案治理目錄>" board --open`。在 Windows 可攜套件的解壓縮根目錄，執行 `.\taskcarry.cmd --project "<專案治理目錄>" board --open`。
