# TaskCarry

[English](README.md) · [简体中文](README.zh-CN.md) · [繁體中文](README.zh-TW.md)

> **讓多個 AI 協作同一個專案 —— 不再當傳聲筒，絕無背景自動燒額度循環。**

**一個本地優先的多 AI 專案中樞**——基於 Python 標準函式庫、SQLite 與 Git。透過 MCP 把跨視窗、跨電腦的 Codex、Antigravity、WorkBuddy、Gemini 網頁端，以及標準 MCP 相容的 Claude Code、Cursor 等 AI 應用程式組織到同一本本地總帳，統一承接程式碼、文件與圖片產物，沉澱條件經驗，並配有本地看板。**TaskCarry 自身 0 模型呼叫、絕不背景自動喚醒閒置 AI**——你選用的 AI 應用程式仍只在你主動使用時依各自規則計費。

![One local TaskCarry core on your computer connects local AI chats via stdio MCP, opens a Local Board on 127.0.0.1 (read-only project record + explicit local controls), connects a teammate on another computer via private Tailscale Serve HTTPS MCP (/join), and pairs with an optional zero-token group notifier sending only ID, revision, and hash.](docs/assets/hero-architecture-overview.en.jpg)

[三步開始](#三步開始) · [本地看板（`v0.3.0`）](#本地看板一眼看清全域進度v030) · [整體架構](#整體架構與技術機制) · [完整操作手冊](docs/zh-TW/operation-manual.md)

---

## 為什麼需要 TaskCarry？三個每天都在發生的痛點

稍微正式一點的專案，既不可能在單一聊天視窗裡做完，也很少只靠單一 AI 或只寫程式。只要同時開多款 AI、專案裡既有程式碼又有規格文件與設計圖，或者需要跨電腦協作，總會卡在三個地方：

### 1. 幾款 AI 一起幹活，你卻成了全職傳聲筒

一款寫程式、一款改文件與配圖、一款做審閱——你被迫在視窗間來回複製貼上搬運上下文，還常傳漏條件、對不上到底在看哪一版。TaskCarry 把程式碼、文件與圖片收進同一本權威總帳，把交付與審閱綁定到明確版次，每次續工都能直接對齊最新修訂。→ [檢視雙軌協作與本地看板](#1-一個本地專案中樞多個輕量-ai-協作者雙軌交付)

![Dual-track story: different AI tools stop relying on manual copy-paste and stay pinned to one exact revision across both code and non-code deliverables.](docs/assets/story-dual-track.en.jpg)

### 2. 規則與避坑越寫越長，AI 卻無視或按舊經驗帶偏

把教訓全塞進提示詞或規則檔案，檔案越堆越厚，AI 要麼視而不見，要麼套用已經過時的經驗。TaskCarry 把每條經驗連同**出處與適用條件**一起記下來——前提變了就先核對，預設扣留未經核對的建議。→ [檢視條件經驗帳本](#2-條件專案經驗帳本不是越積越髒的-ai-記憶)

![Experience reuse story: finding an earlier test note with its source and conditions before judging a blank camera feed.](docs/assets/story-experience.en.jpg)

### 3. 對話一壓縮、聊久變慢想換窗，或一換 AI，進度與踩過的坑全清空

長對話自動壓縮容易把關鍵約束壓沒；聊久了明顯變慢想換個清爽新視窗、換款 AI，或者讓另一台電腦上的隊友接手，又得從頭解釋一遍。用 TaskCarry，任何新對話與第二台電腦都能直接從已儲存的進度接著往下推。→ [3 步快速換新窗](docs/zh-TW/updating.md#四長對話壓縮失憶打不開或想換款-ai-怎麼辦) · [跨電腦加入](docs/zh-TW/getting-started.md#路線-b在另一台電腦加入已有團隊專案)

![Continuity and cross-machine story: when a chat compacts, you switch AI tools, or a teammate joins from another computer via private HTTPS /join without syncing SQLite, everyone continues the exact same project.](docs/assets/story-continuity-cross-machine.en.jpg)

---

## 本地看板：一眼看清全域進度（`v0.3.0`）

在管家對話裡說一句**「打開這個專案的本地看板」**，就能直接在瀏覽器看清整個專案的最新實況——無須額外裝軟體，也無須註冊雲端帳號：

![Open the Local Board to see who handed back which revision, what is awaiting review, and what the team shared most recently.](docs/assets/local-board-overview.en.png)

- **誰在做什麼，一目了然**：一屏看清每個 AI 角色的進度、最近存到哪一步，以及哪份剛交上來的新稿還在等確認。
- **最新交付，一屏查清**：最新共享的程式碼、文件與圖片排在最前，頁內即可安全預覽正文，隨時確認哪一版是當前定稿，不用再翻幾十屏聊天紀錄找檔案。
- **不藏黑盒記憶**：專案裡沉澱下來的經驗規則平常在你正常使用工作對話時由 AI 透過 MCP 自動核對複用；你想盤點時，隨時在獨立頁面透明檢視哪些規則正在生效或已暫停。
- **順手的本機小工具**：Windows 使用者可直接在頁面裡設定、暫停或更換飛書群提醒機器人；也可撥開單對話的共享開關、檢視跨機連線狀態，或手動點一下檢查有沒有新版本。

> **專案紀錄唯讀，本機設定明確可控**：開啟或重新整理看板絕不改動任務、交付或經驗紀錄，絕不替人偽造已讀，也絕不會自動喚醒你的 AI 對話；僅對使用者主動觸發的本機設定（對話共享開關、Windows 飛書本機設定、按需查更新）開放受控寫入。

---

## 三步開始

不用推倒正在做的專案，也不用一上來折騰複雜設定（完整步驟請看 **[快速上手](docs/zh-TW/getting-started.md)**）：

1. **下載並啟動**：[下載最新安裝包](START_HERE.md#download)，解壓到一個固定資料夾（全電腦共用工具箱）；另新建一個空白資料夾*（獨立於現有程式碼庫之外的本專案唯一總帳）*，在你的 AI 應用程式裡用這個資料夾開啟新對話並說一句：「我下載了 TaskCarry 在 `[安裝包解壓路徑]`，請按照裡面的說明帶我開始。」
2. **接上你正在用的 AI 對話**：完整重啟一次 AI 應用程式後，把簡短加入提示貼進你正在用的其他視窗（不限數量，也可以是不同品牌的 AI），大家留在原地繼續工作。
3. **隨時接續，隨時看全域**：下次回到工作視窗只需說一句「我們接著做」，就能接著準確版本往下推進；想看整體進展時，說一句「打開這個專案的本地看板」即可。

> **想在另一台電腦加入已有專案，或從舊版升級？** 完整步驟（含各桌面 AI 應用程式開啟資料夾快速鍵、跨機加入與升級）請看[快速上手](docs/zh-TW/getting-started.md)、[操作手冊](docs/zh-TW/operation-manual.md)與[更新與接續](docs/zh-TW/updating.md)。

---

## 整體架構與技術機制

多 AI 協作最怕滑向兩個極端：要麼**你自己**變成全職複製貼上搬運工；要麼寫一堆無人值守的自動輪詢腳本，在背景互相喚醒、把額度燒光還把專案改亂。

在底層，TaskCarry 透過四套克制而確定的機制，把不同 AI 穩穩組織在同一個本機核心之上：

### 1. 一個本地專案中樞，多個輕量 AI 協作者（雙軌交付）
- **輕中樞，低負擔**：由一個管家對話負責初始化專案、定範圍、做關鍵審閱與權限控管，且**只處理新增變化與新交稿**（*「安靜的歷史不是積壓待辦 / Quiet history is not backlog」*）；日常工作全部留在你熟悉的工作對話裡。
- **全域不盲，邊界不亂，2 頁全域簡報秒上手（`v0.3.0`）**：工程、策略、設計、審稿等正式成員（本機 `stdio` 與跨機 `HTTPS` 同權一致）優先讀取管家依實質變化更新的**約 2 頁《專案全域簡報》**（≤ 8 KiB 預算，無變化不增版），一眼看清定位、有效決定、關鍵演進與各線基線指標，再依問題精準下鑽追溯歷次修訂原件——絕不盲翻舊稿燒額度；伺服端先依受眾篩選再產生簡報、目錄、看板與檢索結果，絕不亂翻別人工作區裡未定稿的 WIP。
- **跨 AI 討論紀要與最近 8 輪完整問答共享（`v0.3.0`）**：依議題獨立編號並原地升版（`討論中 / 已定案 / 已歸檔` 三態），在另一款 AI 裡只需一句話說「看看我剛跟某角色討論的 XX 議題」，AI 先讀紀要、需要核對原話時再按需定位指定輪次（查目錄與紀要預設載入 `0` 輪原文）。在已實測支援且由你在主電腦本地看板裡明確打開開關的對話中（預設關閉——本機多 AI 與跨電腦隊友如 WorkBuddy 同樣適用），透過[本機用戶端回呼 / 對話同步](docs/zh-TW/operation-manual.md#4-專案全域簡報討論紀要與對話共享開關v030)以零模型呼叫自動滾動保留**最近 8 輪完整問答**（每輪為一組**使用者提問 + AI 最終可見回覆**，自動排除工具日誌、思考鏈與除錯輸出，第 9 輪移出最早 1 輪）；關閉後立即停止新增、先前已共享輪次仍可讀，日常問答與紀要預設保持飛書群安靜，僅在正式共享時依訂閱提醒。
- **程式碼與文件天然雙軌**：規格、文件、審稿意見與視覺素材走依版次與 `SHA-256` 追蹤的不可變共享通道，**零 Git 負擔**；程式碼交付保留嚴格的隔離 Git `base`、`commit` 與完整變更路徑核驗。

### 2. 條件專案經驗帳本（不是越積越髒的 AI 記憶）
- 不再靠背景自動摘要或把幾百頁聊天塞進向量資料庫——工作者可把關鍵教訓寫成結構化的**條件經驗（`experience_notes`）**，明確綁定**適用前提、顯式反例、重估觸發條件與來源版次**。
- 查詢時，TaskCarry 依聲明條件及綁定資料/決定版次做確定性比對：**只要判定為 `not_applicable`、`unknown` 或 `review_required`，預設扣留建議正文**，僅回傳缺項或覆核指標，避免未經核驗的舊建議直接混入上下文（目前條件值由呼叫方依來源提交，語意判斷與業務把關仍歸宿主 AI 與人類）。

### 3. 本機 `stdio`、私網跨機 `HTTPS MCP` 與可選零 Token 群提醒
- **本機 `stdio MCP`（零網路門檻）**：在同一台電腦上直接接入 Codex、Antigravity、Claude Code、Cursor、WorkBuddy 等本地 AI 應用程式，無須架設網路服務。
- **跨機 `HTTPS MCP`（經 Tailscale Serve 團隊 `/join` 入組）**：兩台電腦加入同一 Tailscale 私網，在主專案機以 **Tailscale Serve** 開啟團隊入口，把 `https://…/join` 邀請發給第二台電腦，用同一份統一安裝包即可加入。唯一權威總帳始終留在主機（A 機）本機，B/C 機在 A 機上線時經私網 HTTPS 遠端讀寫（無須共享硬碟、無須雲端同步 SQLite，也不做多機離線併發雙寫）；老成員憑證跨邀請過期持續有效，單點撤權後原連線的讀與寫立即回傳 `membership_inactive`，既不中斷其他成員，也完整保留既有成果。
- **可選零 Token 群提醒器**：按需開啟本機提醒轉發器（預設關閉），透過簽名 Webhook（如飛書自訂群機器人）推送輕量指標卡片（**工作者、任務、成果標題/編號與版次**，同批多份共享合併為 1 則，**絕不外發正文或金鑰**），全程 **0 模型呼叫**。Windows 使用者可在本地看板中直接設定（經當前使用者 DPAPI 本機加密儲存）；開啟登入後自動恢復後，下次登入 Windows，飛書群提醒會繼續發送。
- *需要邀請受限網頁 AI 參與文稿或評審？* 也可另開獨立的 **Tailscale Funnel** 網頁入口（`https://…/mcp`，網頁端只需瀏覽器，依角色與精確資料版次授權 Gemini 自訂應用程式等網頁用戶端），步驟詳見[操作手冊](docs/zh-TW/operation-manual.md)。

### 4. 零相依本地看板（`v0.3.0`）
- 支援對話喚醒、安裝 wheel 後的 Windows 圖形啟動器（`Scripts/taskcarry-board.exe`）或命令列直接啟動（`taskcarry --project "<專案總帳資料夾>" board --open`，Windows 攜帶包用同參數 `taskcarry.cmd`），完全基於 Python 3.11+ 標準函式庫與隨包分發的原生前端靜態資源，無須 Node、CDN、前端框架或可選 HTTPS 元件。
- 提供獨立的**「專案全域簡報」**頁面，配合**專案總覽**、**任務與成員**（每個已綁定對話的成員卡下方統一放置簡潔的「對話共享 開/關」開關，預設關閉）、**共享資料**、**專案經驗**與**本機工具**；多議題**討論紀要**直接透過 MCP 協作通道依主題與成員查閱。 同崗位換新視窗後，已退場舊對話自動與活躍開關分離，不再與目前活躍對話混排供勾選。
- 嚴格僅監聽 `127.0.0.1` 本機迴環，採用 SQLite 唯讀短快照（`mode=ro`、`query_only`），對飛書本機設定與按需 GitHub Releases 檢查等顯式操作執行 Host/Origin/CSRF 校驗，且不註冊為 MCP 工具。

---

## 和其他常見方案比，TaskCarry 補在哪裡？

| 你已經在用或比較的方案 | 它最擅長什麼 | TaskCarry 補充什麼 |
|---|---|---|
| **大廠原生多 Agent** *（如 Codex App、Claude Code Agent Teams）* | 單一廠商生態內、同一程式碼庫裡的流暢併發寫碼 | **跨品牌異構 AI 中立協作**、程式碼與文件素材雙軌交付、跨機私網 `/join`，以及**零自動輪詢燒 Token**。 |
| **開源純程式碼 Agent 任務帳本** *（如 Beads、MCP Agent Mail）* | 程式碼庫內的任務 DAG、檔案租約鎖與多編碼 Agent 協同 | 把**非程式碼文件/規格/配圖（免 Git）**納入同一總帳、支援**不共享硬碟/倉庫的跨機零信任 `/join`**，並提供帶來源版次與預設扣留門控的**條件經驗帳本**。 |
| **Git** | 檔案歷史、分支與精確程式碼差異 | 成果屬於哪個任務、哪一版經過審閱或收錄，以及非程式碼產物的版本管理。 |
| **`AGENTS.md` 與 Skills** | 靜態工作規範與角色說明 | 持續演進的專案實況，以及前提變化時會主動提醒重估的條件經驗。 |
| **對話摘要與人工複製貼上** | 臨時協調兩三個聊天視窗 | 跨視窗/跨機持久的不可變版本指標、有界增量檢視、明確回執與本地看板（專案紀錄唯讀 + 本機設定可控）。 |

### 一屏看懂：核心能力與架構差異速覽

| 維度 | TaskCarry 做什麼 | 與常見方案的關鍵差異 |
|---|---|---|
| **核心形態** | 基於本機 SQLite + Git 的單一專案總帳，經標準 MCP（`stdio` + 私網 `HTTPS`）連接任意 AI。 | 不是雲端 SaaS、不是向量庫聊天記憶包裝器，也不綁定單一 AI 廠商。 |
| **雙軌交付** | 文件/規格/圖片走不可變版本通道（`編號 + 版次 + SHA-256`）；程式碼走隔離暫存索引提交（保護無關 WIP）。 | 統一承接程式碼與非程式碼產物，不強迫寫規格/出圖進 Git，也不碰你工作區裡無關的未提交修改。 |
| **跨 AI 與跨電腦** | 本機多 AI 走 `stdio`，跨電腦隊友走私網 `Tailscale Serve /join`（免共享硬碟），網頁 AI 走 `Tailscale Funnel /mcp`。 | 真正跨品牌、跨實體機協作，支援單點即時撤權（`membership_inactive`），杜絕雲端同步 SQLite 損毀風險。 |
| **精簡簡報與討論接續（`v0.3.0`）** | 約 2 頁專案全域簡報（≤ 8 KiB）、依顯示名查隊友、三態討論紀要，以及依對話可選的**最近 8 輪完整問答共享**（使用者提問 + AI 最終可見回覆；預設關閉，不查不載入原文）。 | 消滅跨視窗/跨電腦複製貼上，同時絕不預載整段聊天紀錄，也不燒大模型逐輪做摘要。 |
| **條件專案經驗** | 結構化經驗強制綁定適用前提、顯式排除、來源版次與重估觸發（加管家/人工准入閘門）。 | 透過精確來源版次追蹤、適用條件比對與預設扣留未核驗建議，替代把未經核驗的歷史對話直接塞進提示詞（不宣稱替代模型自身的語意判斷）。 |
| **成本與可控護欄** | 核心零第三方 Python 相依、`127.0.0.1` 本地看板（專案紀錄唯讀 + 本機設定明確可控）、可選零 Token 飛書提醒，且**絕不自動喚醒閒置 AI**。 | TaskCarry 自身 0 模型呼叫、絕無無人值守死循環（你選用的 AI 應用程式仍依各自規則計費），嚴格區分檢查點、共享、收錄與人類最終驗收。 |

---

## 真實多 AI 協作環境下的已驗證能力

TaskCarry 自身就是用 TaskCarry 組織跨工具、跨機器的多 AI 協作持續迭代出來的，且嚴格區分真機實測、自動化回歸與未單驗範圍：

- **多 AI 本機 + 跨機協同與最近 8 輪完整問答共享（已實測，分項範圍見下方支援表）**：實機驗證涵蓋 **Codex 桌面端**（A 機）、**Antigravity 桌面端**（A 機，工作區級 `.agents/mcp_config.json`）與 **WorkBuddy**（另一台實體 Windows 電腦經私網 `Tailscale Serve` HTTPS `/join`）——涵蓋依角色名查找隊友（`taskcarry_member_lookup`）、跨 AI 討論紀要往返（發起 → 回覆 → 原視窗讀回）、滾動最近 8 輪完整問答雙向互讀（含長回覆完整正文核驗）、Antigravity 完整開啟 → 暫停（不回填）→ 恢復 → 關閉對照、Codex 與跨機 WorkBuddy 開啟/關閉對照（關閉後停止新增且舊輪仍可讀、主動共享與交稿不受影響）、單點即時撤權（`membership_inactive`）、同角色原工作區 3 步快速換新窗（Codex 實機驗過免重配 MCP 無縫接續），以及零模型呼叫的飛書簽名群提醒（同批多份合併為 1 則；開啟登入後自動恢復後，下次登入 Windows 繼續發送）。
- **條件經驗真實閉環（已實測）**：工作者原生登記帶前提與反例的經驗，經審核提升為全專案共享經驗，下游工作者先核對適用前提再決定複用與依版次回饋，證據不足時如實保留 `unknown` 而不編造結論。 本次修補已用回歸測試驗證 `unknown` 與 `review_required` 預設扣留建議正文。
- **受限網頁 AI 遠端協作（已實測）**：已透過獨立 `Tailscale Funnel /mcp` 入口完成 Gemini 網頁自訂應用程式的遠端資料讀取、修訂回交與收件處置讀回。
- v0.3.0 的 759 項不同回歸案例驗證**確定性帳本與協定契約一致性**（Windows 通過 753 項，Ubuntu 通過其餘 6 項檔案系統符號連結案例）。本修補追加專項回歸。此處統計工程行為，未測試第三方模型的端對端任務得分。 兩種 ZIP 均從空資料夾驗證啟動，並驗證了 v0.2.0 檢查點還原。 [五職責模擬範例](examples/vision-drone-governance/simulation/README.zh-TW.md) · [發行檔案校驗表](https://github.com/bryan123466/taskcarry/releases/download/v0.3.1/SHA256SUMS.txt)

### AI 用戶端實測支援表（`v0.3.0`）

| AI 用戶端 | 加入專案協作<br>*(全域簡報 / 交付 / 討論紀要 / 讀取共享問答)* | 自動共享本對話最近 8 輪完整問答<br>*(使用者提問 + AI 最終可見回覆)* |
|---|---|---|
| **Codex 桌面端** | ✅ **已實測** *(本機 `stdio` MCP：紀要、回覆、依角色找人與讀共享問答)* | ✅ **已實測** *(一般手輸問答；開啟與關閉已實測；跨執行緒轉發不收錄)* |
| **Antigravity 桌面端** | ✅ **已實測** *(工作區 `.agents/mcp_config.json` `stdio`：建紀要、讀回與讀共享問答)* | ✅ **已實測** *(開啟、暫停不回填、恢復、關閉與長回覆全文皆已實測)* |
| **WorkBuddy（跨機）** | ✅ **已實測** *(私網 HTTPS `/join`：交稿、飛書群提醒、撤權與讀隊友問答；紀要讀寫未單驗)* | ✅ **已實測** *(由主電腦看板統管開關；開啟與關閉皆已實測)* |
| **Gemini 網頁端（自訂應用程式）** | ✅ **已實測** *(經 `Tailscale Funnel /mcp` 遠端讀稿與回交；該限範圍角色未單驗紀要與問答)* | ➖ 網頁端不適用 *(透過交稿或討論紀要共享)* |
| **Claude Code / Cursor / 其他 MCP 應用** | 🔌 **通用支援標準 MCP** *(`v0.3.0` 未單驗該用戶端；依[快速上手](docs/zh-TW/getting-started.md)接入)* | ➖ `v0.3.0` 暫未提供自動採集適配 *(可用討論紀要主動共享)* |

> *說明*：關閉「自動共享最近 8 輪問答」僅停止收錄一般聊天回覆；工作者仍可隨時依角色授權主動共享檔案、提交交稿或發起/回覆討論紀要。

---

## 底層工程底氣：把關鍵防線寫進程式碼，不只靠提示詞祈禱

- **本機核心與看板零第三方 Python 執行期相依**：本機核心與本地看板僅基於 Python 3.11+ 標準函式庫與 SQLite（`WAL` + `synchronous=FULL`），僅在程式碼交付時呼叫 Git；可選網路/HTTPS 相依獨立鎖版安裝，不污染本機基線。
- **先計畫、後執行與中斷冪等還原**：共享、批量共享、回交、Git 整合與還原等關鍵寫入操作，先預覽帶內容雜湊的計畫再執行；遇中斷先核對真實落庫結果，不盲目重放副作用。
- **不傷無關 WIP 的 Git 底層管線**：`preserve` 在獨立暫存 `GIT_INDEX_FILE` 中為選定路徑建構提交，絕不動你無關的暫存與未提交修改（不跑 `git add -A` 或 `git reset --hard`）；`reconcile` 先在一次性隔離 worktree 中預演合併。
- **刻意不自動喚醒其他 AI 聊天（設計原則）**：核心不內建收費模型 API、不跑失控的背景 Agent 輪詢群，也絕不背著你給閒置視窗發訊息。什麼時候呼叫模型、花多少額度，始終由你掌控。
- **誠實的分層證據邊界**：計畫預覽回傳 `effects_executed: false`；儲存檢查點不等於正式交付；瀏覽看板或收到群提醒絕不偽造已讀回執；技術收錄 `received` 始終保留 `project_complete: null`，最終業務驗收權歸你。
- **防腦裂與憑證保護**：還原副本以唯讀 `standby` 啟動直至顯式單寫者交接；本地看板僅綁 `127.0.0.1` 並執行 Host/Origin/CSRF 校驗與 Windows DPAPI 本機憑證加密；受管 Git 呼叫剝離 `GIT_*` 環境變數並停用 Hooks；預設排除常見金鑰檔案（`.env` / `.key` / `.pem` / `id_rsa` / `credentials.json`）；跨機團隊 `/join` 校驗 Tailscale Serve 私有網路裝置身分。

---

## 明確的能力邊界（我們不承諾什麼）

- **預設不採集聊天紀錄，不抓取未存檔緩衝**：預設只記錄你與 AI 明確儲存、共享或回交的內容，絕不靜默抓取私聊或編輯器未儲存緩衝；僅在已支援的用戶端中、由你在本地看板依對話明確開啟開關後，才透過對應用戶端的本機回呼 / 對話同步自動儲存開啟後的最近 8 輪完整問答（使用者提問 + AI 最終可見回覆，不回填歷史、排除工具日誌與思考鏈；關閉後立即停止新增，已共享輪次保留可讀）。
- **不訓練模型，AI 額度完全透明**：核心本身不收費、不訓練模型；你選用的 AI 應用程式仍依各自規則計費，且僅獲准選取的上下文會傳給該應用。
- **不做多機即時併發雙寫同一個 SQLite**：跨機協作透過 HTTPS MCP 入口或獨立 Git 分支完成，切勿把執行中的 `.taskcarry/state.sqlite3` 放進雲端同步資料夾做多機同時寫入。
- **API 權限邊界不等於作業系統沙盒**：TaskCarry 在自身 MCP/API 表面嚴格核驗角色、任務與資料範圍；本機檔案與終端權限仍由 AI 應用程式與作業系統控管。

---

## 文件與參與貢獻

| 指南 | English | 简体中文 | 繁體中文 |
|---|---|---|---|
| 快速上手 | [Getting Started](docs/en/getting-started.md) | [快速上手](docs/zh-CN/getting-started.md) | [快速上手](docs/zh-TW/getting-started.md) |
| 操作手冊 | [Operation Manual](docs/en/operation-manual.md) | [操作手册](docs/zh-CN/operation-manual.md) | [操作手冊](docs/zh-TW/operation-manual.md) |
| 更新與接續 | [Updating](docs/en/updating.md) | [更新与接续](docs/zh-CN/updating.md) | [更新與接續](docs/zh-TW/updating.md) |
| 架構說明 | [Architecture](docs/en/architecture.md) | [架构说明](docs/zh-CN/architecture.md) | [架構說明](docs/zh-TW/architecture.md) |
| 跨機與遠端說明 | [Guide](docs/en/remote-and-multicomputer.md) | [跨机与远端说明](docs/zh-CN/remote-and-multicomputer.md) | [跨機與遠端說明](docs/zh-TW/remote-and-multicomputer.md) |
| 維護專案 | [Maintenance](docs/en/governance-maintenance.md) | [维护项目](docs/zh-CN/governance-maintenance.md) | [維護專案](docs/zh-TW/governance-maintenance.md) |

[CLI / MCP 參考](docs/COMMANDS.md) · [公開技能](skills) · [實際能力範圍](docs/RELEASE_BOUNDARIES.md) · [Issues](https://github.com/bryan123466/taskcarry/issues) · [參與貢獻](https://github.com/bryan123466/taskcarry/blob/v0.3.0/CONTRIBUTING.md) · [安全說明](SECURITY.md)

## 開源授權

公開程式碼、文件、範本與範例採用 [MIT 授權](LICENSE)。你的專案與資料歸屬不變；獨立打包版本內附帶的第三方執行期適用各自上游授權，詳見 [LICENSE_SCOPE.md](LICENSE_SCOPE.md)。
