# 打开项目看板

在本机的项目管家对话里说 **「打开这个项目的本地看板」**，管家就能在浏览器里打开看板。

| 页面 | 可以查看或操作的内容 |
| --- | --- |
| 项目总览 | 最近共享、待跟进交稿，以及各版附件与收件记录。 |
| 全局简报 | 管家已发布的快照、决定与原件指针。 |
| 任务与成员 | 任务状态、成员及当前对话的共享开关。旧窗退场后，已共享轮次仍可查阅。 |
| 共享资料 | 关联任务、共享者、版次和资料指纹。 |
| 本机工具 | Windows 飞书群设置、本机 Serve/Funnel 状态和按需查更新。 |
| 项目经验（可选） | 显式登记的经验、适用前提、来源版次与实际结果。 |

看板在 `127.0.0.1` 通过 SQLite `mode=ro` 与 `query_only` 读取项目记录。用户可主动更改本机设置；关闭浏览器标签页后，已开启的群提醒继续发送。Windows 安装 wheel 后，可打开 `Scripts/taskcarry-board.exe` 选择账本文件夹。免安装 ZIP 可用下方的 `taskcarry.cmd` 命令。

![合成项目的总览中有两份交稿待核对](../assets/local-board-overview.zh-CN.png)

[四项任务与项目成员](../assets/local-board-tasks.zh-CN.png) · [五份交稿的版次和状态](../assets/local-board-submissions.zh-CN.png) · [窄屏交稿列表](../assets/local-board-submissions-mobile.zh-CN.png)

## 命令行入口

已通过 wheel 安装时，运行 `taskcarry --project "<项目治理目录>" board --open`。在 Windows 便携包的解压根目录，运行 `.\taskcarry.cmd --project "<项目治理目录>" board --open`。

要复现图中的例子，可在工具包目录运行 `python examples/local_board/drone_demo.py board-demo --language zh --review-set`，再打开 `board-demo/control` 的看板。请选择新的空目录存放示例。
