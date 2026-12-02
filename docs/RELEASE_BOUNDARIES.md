# TaskCarry in practice / 实际能力范围 / 實際能力範圍

[English](#en) · [简体中文](#zh-CN) · [繁體中文](#zh-TW)

<a id="en"></a>

## English

TaskCarry v0.3.0 connects the authoritative project host, its manager and assigned workers.

### Everyday use

Complete setup uses the versioned `complete_v1` checklist: portable project identity, understood selected sources, current workbench views with individual consumption evidence, a completed first governance cycle, and an actual isolated recovery rehearsal. Existing legacy checklists remain readable and do not certify these additional capabilities. Use a manager chat to review new work when you return. If you choose scheduled governance, the host can run a report slot and one or two review slots in that same chat. Check the actual configuration, trigger, execution and delivery separately.

Use the three-step onboarding conversation with an existing Codex project. Establish or reuse its governance chat, inherit selected responsibilities and decisions, and choose whether it also coordinates the project. Standard setup includes real working-window directories and Git bindings, native MCP checks, local governance Git saving, and official release checks. A history-only conversation can remain a source without becoming an active workspace. Ordinary file checkpoints support continuity and recovery; they do not replace the standard Git setup.

The shared Core and maintained Skills work alongside your own project rules. A real project can include several directories, conversations and existing state sources. Source-qualified records keep those identities distinct. The bounded task-context reader returns related decisions, checkpoints, next steps and evidence without treating a read as acceptance.

- Keep one receiving baseline per control scope. Several chats can share one registered directory and connection while retaining separate task identities and current-entry receipts. Use separate Git worktrees when concurrent file writes require isolation. CLI and MCP call the same tools for saved progress, stage collection, workspace updates, and supported recovery.
- Preserve unfinished work without marking it complete. A checkpoint captures selected files already saved to disk; it does not capture unsaved editor buffers or all conversation history.
- Review plans before collecting stages or updating workspaces. Supported local commits, staged changes, working-file changes, and new files are preserved during updates; specific conflicts need attention.
- Reuse a known recovery action when its conditions match. An unfamiliar problem needs diagnosis; an experience note alone does not create a new repair function.

### Connections verified during setup

| Client | Verified v0.3.0 scope |
| --- | --- |
| Codex Desktop | Local stdio, rolling chat sharing on/off and three-step same-role continuation in a fresh chat. |
| Antigravity Desktop | Workspace stdio, exchange sharing on, pause, resume and off, including a long final reply. |
| WorkBuddy desktop on a second computer | Private Serve, joining, draft submission, group notification, revocation, teammate lookup and exchange readback. Discussion writes were not separately exercised in this host. |
| Gemini web | Public Funnel, limited source reading, draft revision and reading the manager’s review. |
| Claude Code, Cursor and other MCP clients | Standard MCP integration path. Native v0.3.0 runs and automatic capture adapters are unverified for these clients. |

The optional Windows Feishu relay sends committed sharing metadata; it makes zero model calls. Configured secrets are protected by Windows DPAPI. Users can enable sign-in recovery. No reboot was required for the release qualification.

The manager keeps one authoritative SQLite ledger on the project host. Local clients can use stdio. Codex can bind a project connection and Antigravity can use `.agents/mcp_config.json` in the workspace. A teammate on another computer claims the private Tailscale Serve `/join` invitation and uses the issued `/mcp` connection while the host is online. A browser AI can use a separately scoped public Funnel `/mcp` connection. The server checks the project, role and assigned actions on each call.

The manager publishes a short project briefing (editorial target: about two pages, 8 KiB), with pointers to exact sources and earlier revisions. Members look up teammates by display name with `taskcarry_member_lookup`. Discussion memos can be `open`, `resolved` with a decision reference, or `archived`. Each reader sees the entries allowed for its audience.

Chat sharing defaults to off. When enabled for a chat, Codex and WorkBuddy use a Stop hook and Antigravity uses local session synchronization. The channel retains up to **8 completed exchanges (user prompt + final visible AI reply)**. It starts with the next eligible exchange, skips tool logs and reasoning, and keeps previously shared exchanges readable after switch-off. The board reads the ledger on loopback using SQLite read-only mode. Explicit local settings control chat sharing and Windows Feishu alerts. TaskCarry makes zero model calls; a user-opened chat or a separately configured host schedule supplies the AI work.

**759 distinct regression cases** on the frozen source: 753 passed on Windows and the remaining 6 filesystem symlink cases passed on Ubuntu. The two package formats were also opened from clean directories, including recovery of checkpoints created by v0.2.0.

### Practical limits to account for

- Full project recovery is separate from a file checkpoint. It seals a consistent local state and referenced objects plus the selected Git history, refs, index, working changes and materials. Missing selected dependencies remain explicit. An independently restored copy keeps the project identity, receives a new replica identity and starts in standby; old executable plans become inert history. Host configuration is quarantined until reconnecting at the new location. Activating a new writer requires an explicit handoff; the tool cannot remotely stop an old computer.
- Private Git publication plans pin an exact remote/ref/commit and verify the actual effect before retrying. Sealed recovery copies verify their selected payloads at a separate local destination. Neither operation by itself proves cloud upload, account access or a two-machine recovery.
- Workbench execution isolates per-workspace publication conflicts. Planning validates the entire submitted batch; if one workspace cannot be planned, make a separate exact plan for the independent workspaces that can proceed.
- Each control scope uses one local store and one receiving baseline. Toolkit locks serialize its own operations; other editors and Git commands must not write the same receiver or updating workspace at that time. Independent workspaces can continue their tasks.
- Checkpoints allow 500 paths, 32 MiB per stored object, and 128 MiB total capture. Larger files can be recorded as artifact references, which are pointers rather than backups of their contents.
- Restoring a checkpoint rebuilds the selected file layers on an identified synthetic Git baseline. Preserve a Git backup as well when you need the full repository history.
- Connections cover explicitly registered workspaces and tasks, not every private chat. Project Skills guide behavior but do not add permissions or create an OS security sandbox.
- Installing or updating tools and Skills does not merge business Git history. Receiving results and adopting them into a selected workspace use their own reviewed plans. Saved setup diagnostics describe files on disk and do not prove that an existing host process loaded a newly installed version.


[Quick start](en/getting-started.md) · [Operation manual](en/operation-manual.md) · [Updating and continuation](en/updating.md) · [SHA256SUMS.txt](https://github.com/bryan123466/taskcarry/releases/download/v0.3.0/SHA256SUMS.txt)

<a id="zh-CN"></a>

## 简体中文

TaskCarry v0.3.0 连接项目主机、管家和获分派的工作者。

### 日常可以怎样用

完整建制使用有版本的 `complete_v1` 清单：稳定项目身份、已理解的选定来源、带逐窗口消费证据的当前工作台、首次完整治理整轮，以及真实的独立恢复演练。旧清单继续可读，但不证明新增能力已经完成。回到管家对话时即可查收项目进展。选择定时治理后，可在宿主设置原管家的一个报告时段和一至两个查收时段，分别核对配置、触发、实际执行和送达。

通过三步对话接入已有 Codex 项目：建立或复用治理窗口，继承选定分工和决定，由用户选择是否兼任项目协调。标准配置包括持续工作窗口的真实目录和 Git 关联、原生 MCP 验收、本地治理 Git 保存以及官方发行检查。仅作历史来源的对话不必变成活跃工作区。普通文件检查点用于接续与恢复，不替代标准 Git 配置。

共享 Core 和随产品维护的 Skills 与用户自己的项目规则共同工作。一个现实项目可以包含多个目录、对话和既有状态来源；记录保留来源身份。有界任务上下文返回相关决定、检查点、下一步和证据，读取本身不会变成接收或验收。

- 每个治理范围保留一条接收基线。多个聊天可以共用一个登记目录和连接，分别保留任务身份与当前入口回执；并行文件写入确实需要隔离时，再使用独立 Git 工作树。CLI 与 MCP 调用同一套保存进度、汇总阶段、更新工作区和已知恢复工具。
- 保留未完成工作，不必把它标成完成。检查点保存选定且已经写入磁盘的文件，不包含编辑器未保存内容或全部聊天历史。
- 汇总阶段或更新工作区前先检查计划。更新会保全支持范围内的本地提交、暂存修改、工作文件修改和新文件；具体冲突需单独处理。
- 条件符合时复用已有恢复动作。陌生问题需要诊断，写下一段经验不会自动产生新的修复功能。

### 接入时完成验收的连接

| 客户端 | v0.3.0 已有的验证范围 |
| --- | --- |
| Codex 桌面端 | 本机 stdio、问答共享开关，以及在原工作目录三步换窗接续同一岗位。 |
| Antigravity 桌面端 | 工作区 stdio，问答开启、暂停、恢复与关闭，并核对长回复全文。 |
| 异机 WorkBuddy | 私网 Serve 入组、交稿、群提醒、撤权、查找队友与问答读回。该宿主未单独验纪要写入。 |
| Gemini 网页端 | 公网 Funnel，按授权读资料、修订稿件并读回管家评审。 |
| Claude Code、Cursor 等客户端 | 提供标准 MCP 接入方式，本版尚无这些宿主原生实测与自动原文捕获适配。 |

Windows 飞书提醒按需开启，仅转发已提交共享事件的元数据，调用模型 0 次。密钥由 Windows DPAPI 保护，可设置登录后自动恢复。

管家在项目主机维护唯一权威 SQLite 账本。本机可走 stdio。Codex 可使用项目配置，Antigravity 可使用工作区的 `.agents/mcp_config.json`。另一台电脑通过私网 Tailscale Serve 的 `/join` 领取邀请，再使用返回的 `/mcp` 连接与在线主机协作。网页 AI 可使用单独授权的公网 Funnel `/mcp`。每次调用均由服务端核对项目、岗位和分派动作。

管家维护一份短简报，编写目标约两页、8 KiB，附原件和历史版次指针。工作者可用 `taskcarry_member_lookup` 按显示名找队友。讨论纪要支持讨论中（`open`）、已定案（`resolved`，关联决定）和已归档（`archived`）。读取时按受众筛选条目。

每段对话的原文共享默认关闭。开启后，Codex、WorkBuddy 通过 Stop 回调，Antigravity 通过本机会话同步，保留最近 **8 轮完整问答（用户提问 + AI 最终可见回复）**。从下一轮符合条件的问答开始，排除工具日志与推理过程。关闭后，已共享轮次仍可读。本机看板通过回环地址以只读方式查询 SQLite；用户可在本机设置里管理对话共享和 Windows 飞书提醒。TaskCarry 自身调用模型 0 次，AI 工作由用户对话或另行设置的宿主定时任务触发。

同一份冻结源码覆盖 **759 项不同回归用例**，Windows 通过 753 项，其余 6 项文件系统符号链接用例在 Ubuntu 通过。两种 ZIP 均从空目录验证启动，并验证了 v0.2.0 检查点还原。

### 使用时需要知道的范围

- 完整项目恢复与文件检查点是不同能力。恢复集封存一致的本地状态、引用对象以及选定 Git 历史、refs、index、工作修改和材料；缺少的选定依赖会明确列出。独立恢复副本保留项目身份、取得新副本身份并从 standby 开始，旧执行计划保留为不可重放历史。宿主配置隔离后按新位置重新接入；启用新写入点需要明确移交，工具不能远程关闭旧电脑。
- 私有 Git 发布计划固定准确的 remote/ref/commit，重试前先核对实际效果。恢复集复制会核对独立本地目的地的选定载荷；这些结果各自不能证明网盘上传、账号访问或真实双电脑恢复。
- 工作台执行会分别处理各工作区的发布冲突；计划阶段仍整体验证本批输入。单台无法规划时，应为可独立推进的工作区另建准确计划。
- 每个治理范围使用一个本地控制库和一条接收基线。工具锁只协调工具自身操作；更新期间，其他编辑器和 Git 命令不要写同一接收或更新工作区，独立工作区可以继续各自任务。
- 检查点最多选择 500 条路径，单个存储对象上限 32 MiB，总量上限 128 MiB。较大文件可以记录材料引用；引用保存位置，不等于备份了文件内容。
- 从检查点恢复时，会在明确标识的合成 Git 基线上重建选定的文件层。需要完整仓库历史时，也要保留 Git 备份。
- 连接覆盖明确登记的工作区和任务，不读取全部私人聊天。项目技能指导工作方式，不增加权限，也不构成操作系统级安全沙盒。
- 安装或更新工具与技能不会合并业务 Git 历史。接收成果、将其更新到选定工作区，都使用各自需要检查的计划。安装诊断说明磁盘上的文件状态，不证明已有宿主进程已经加载新版本。


[快速上手](zh-CN/getting-started.md) · [操作手册](zh-CN/operation-manual.md) · [更新与接续](zh-CN/updating.md) · [SHA256SUMS.txt](https://github.com/bryan123466/taskcarry/releases/download/v0.3.0/SHA256SUMS.txt)

<a id="zh-TW"></a>

## 繁體中文

TaskCarry v0.3.0 連接專案主機、管家與獲分派的工作者。

### 日常可以如何使用

完整建制使用有版本的 `complete_v1` 清單：穩定專案身分、已理解的選定來源、帶逐視窗消費證據的目前工作台、首次完整治理整輪，以及真實的獨立恢復演練。舊清單繼續可讀，但不證明新增能力已經完成。回到管家對話時即可查收專案進展。選擇定時治理後，可在宿主設定原管家的一個報告時段與一至兩個查收時段，分別核對設定、觸發、實際執行與送達。

透過三步對話接入既有 Codex 專案：建立或重用治理視窗，繼承選定分工與決定，由使用者選擇是否兼任專案協調。標準設定包含持續工作視窗的真實目錄與 Git 關聯、原生 MCP 驗收、本機治理 Git 儲存以及官方發行檢查。僅作歷史來源的對話不必變成活躍工作區。一般檔案檢查點用於接續與恢復，不替代標準 Git 設定。

共用 Core 與隨產品維護的 Skills 和使用者自己的專案規則共同工作。一個現實專案可以包含多個目錄、對話及既有狀態來源；記錄保留來源身分。有界任務上下文傳回相關決定、檢查點、下一步與證據，讀取本身不會變成接收或驗收。

- 每個治理範圍保留一條接收基線。多個聊天可以共用一個登記目錄與連線，分別保留任務身分與目前入口回執；並行檔案寫入確實需要隔離時，再使用獨立 Git 工作樹。CLI 與 MCP 呼叫同一套儲存進度、彙整階段、更新工作區及已知恢復工具。
- 保留未完成工作，不必將它標為完成。檢查點儲存選定且已寫入磁碟的檔案，不包含編輯器未儲存的內容或全部對話歷史。
- 彙整階段或更新工作區前先檢查計畫。更新會保全支援範圍內的本機提交、暫存修改、工作檔案修改與新檔案；具體衝突需個別處理。
- 條件符合時重用已有恢復動作。陌生問題需要診斷，寫下一段經驗不會自動產生新的修復功能。

### 接入時完成驗收的連線

| 用戶端 | v0.3.0 已有的驗證範圍 |
| --- | --- |
| Codex 桌面端 | 本機 stdio、問答共享開關，以及在原工作資料夾三步換窗接續同一職責。 |
| Antigravity 桌面端 | 工作區 stdio，問答開啟、暫停、恢復與關閉，並核對長回覆全文。 |
| 跨機 WorkBuddy | 私網 Serve 入組、交稿、群組提醒、撤權、尋找隊友與問答讀回。該宿主未單獨驗紀要寫入。 |
| Gemini 網頁端 | 公網 Funnel，依授權讀取資料、修訂稿件並讀回管家評審。 |
| Claude Code、Cursor 等用戶端 | 提供標準 MCP 接入方式，本版尚無這些宿主的原生實測與自動原文擷取適配。 |

Windows 飛書提醒按需開啟，僅轉送已提交共享事件的中繼資料，呼叫模型 0 次。金鑰由 Windows DPAPI 保護，可設定登入後自動恢復。

管家在專案主機維護唯一的權威 SQLite 帳本。本機可走 stdio。Codex 可使用專案設定，Antigravity 可使用工作區的 `.agents/mcp_config.json`。另一部電腦透過私網 Tailscale Serve 的 `/join` 領取邀請，再使用傳回的 `/mcp` 連線與上線中的主機協作。網頁 AI 可使用另外授權的公網 Funnel `/mcp`。每次呼叫都由伺服器核對專案、職責與分派動作。

管家維護一份短簡報，撰寫目標約兩頁、8 KiB，附原件與歷史版次索引。工作者可用 `taskcarry_member_lookup` 按顯示名稱尋找隊友。討論紀要可為討論中（`open`）、已定案（`resolved`，關聯決定）或已封存（`archived`）。讀取時依受眾篩選項目。

每段對話的原文共享預設關閉。開啟後，Codex、WorkBuddy 透過 Stop 回呼，Antigravity 透過本機工作階段同步，保留最近 **8 輪完整問答（使用者提問 + AI 最終可見回覆）**。從下一輪符合條件的問答開始，排除工具記錄與推理過程。關閉後，已共享輪次仍可讀。本機看板透過回環位址以唯讀方式查詢 SQLite；使用者可以在本機設定管理對話共享與 Windows 飛書提醒。TaskCarry 本身呼叫模型 0 次，AI 工作由使用者對話或另外設定的宿主排程觸發。

同一份凍結原始碼涵蓋 **759 項不同回歸案例**，Windows 通過 753 項，其餘 6 項檔案系統符號連結案例在 Ubuntu 通過。兩種 ZIP 均從空資料夾驗證啟動，並驗證了 v0.2.0 檢查點還原。

### 使用時需要知道的範圍

- 完整專案恢復與檔案檢查點是不同能力。恢復集封存一致的本機狀態、參照物件以及選定 Git 歷史、refs、index、工作修改與素材；缺少的選定依賴會明確列出。獨立恢復副本保留專案身分、取得新副本身分並從 standby 開始，舊執行計畫保留為不可重放歷史。宿主設定隔離後按新位置重新接入；啟用新寫入點需要明確移交，工具不能遠端關閉舊電腦。
- 私有 Git 發布計畫固定精確的 remote/ref/commit，重試前先核對實際效果。恢復集複製會核對獨立本機目的地的選定載荷；這些結果各自不能證明網路磁碟上傳、帳號存取或真實雙電腦恢復。
- 工作台執行會分別處理各工作區的發布衝突；計畫階段仍整體驗證本批輸入。單台無法規劃時，應為可獨立推進的工作區另建精確計畫。
- 每個治理範圍使用一個本機控制庫和一條接收基線。工具鎖只協調工具自身操作；更新期間，其他編輯器和 Git 指令不要寫入同一接收或更新工作區，獨立工作區可以繼續各自任務。
- 檢查點最多選擇 500 條路徑，單個儲存物件上限 32 MiB，總量上限 128 MiB。較大檔案可以記錄材料參照；參照儲存位置，不等於備份了檔案內容。
- 從檢查點恢復時，會在明確標示的合成 Git 基線上重建選定的檔案層。需要完整儲存庫歷史時，也要保留 Git 備份。
- 連線涵蓋明確登記的工作區與任務，不讀取全部私人對話。專案技能指引工作方式，不增加權限，也不構成作業系統層級的安全沙盒。
- 安裝或更新工具與技能不會合併業務 Git 歷史。接收成果、將其更新到選定工作區，都使用各自需要檢查的計畫。安裝診斷說明磁碟上的檔案狀態，不證明既有宿主程序已經載入新版本。


[快速上手](zh-TW/getting-started.md) · [操作手冊](zh-TW/operation-manual.md) · [更新與接續](zh-TW/updating.md) · [SHA256SUMS.txt](https://github.com/bryan123466/taskcarry/releases/download/v0.3.0/SHA256SUMS.txt)
