# 条件经验最小合同 v1

日期：2026-11-29。E0 冻结设计；实现与资格状态另见验证回执。本合同规定条件经验的数据与调用语义，不改变旧 `experience` 技术恢复动作。工程实施规划保留在源码仓库的 `docs/CONDITIONAL_EXPERIENCE_PLAN.zh-CN.md`。

## 1. 记录与身份

使用原项目 Store，新增 `experience_notes`、`experience_note_versions`、`experience_feedback`、`experience_feedback_versions`。不创建另一份任务/决定账本。每条记录包含 contract_version=1、project_id、稳定身份、revision、owner_binding_id、task_id、workspace_id、change_reason；修订保留不可变历史。

经验必填 `experience_id`、`scope=task|project`、`state=proposed|active|paused|retired`、`problem`、`suggestion`、`applies_when`、`exclusions`、`reevaluate_when`、`evidence_refs`。`kind=pitfall|practice|rejected_option|note` 可选，缺省 note。可选 rationale、rejected_alternatives、decision_refs、bound_versions。单条规范化 JSON 至多 4096 UTF-8 字节；长说明放准确共享来源。

条件采用 `{key, equals}` 有限具名字符串，不执行表达式、正则或命令。每组最多 8 项，同组 key 不重复。`applies_when` 至少一项，不能用空数组默认为普遍适用。exclusions 任一命中即不适用；reevaluate_when 任一命中即待复核。缺少适用、排除或重估条件的当前值且没有已知不适用结论时为 unknown，不把未检查当满足或未触发。

写入时至少提供一个能区分适用情境的前提。仅声明本项目的 `project_id`、任务范围内本任务的 `task_id` 或 `always=true` 一类显式恒真标记会被拒绝。真实条件可以与范围标识并列。旧版记录仍可按原版次读取、暂停或废止。这个检查只识别上述确定写法，条件的业务含义由提交者和评审人核对。

E0 产品交叉复核补充：可选 exclusion_groups 最多4组，每组最多8项，组内全部满足才排除、组间任一成立即排除；表达“仅网页版 PDF”，不扩大到桌面 PDF 或网页 HTML。组内已有明确不满足项时，不因另一项未知而误排除。无排除/重估依据可用空数组，普通用户无需补填表。

当前值由调用者提交 `{key,value,source}`（最多 16 项，source 为准确共享引用），表示有来源的调用者观察，内核不宣称理解原文已证明该值。若观察来源已更新/撤销、缺载荷或不可访问，当前值无效并明确缺项。

`evidence_refs` 与 `bound_versions` 使用 `reference_id/revision/content_sha256`，由现有共享来源统一表达 Git commit/path 与普通文稿版本。只有显式 bound_versions 的当前修订变化才触发版本重估；普通历史证据不因有后续稿而自动过期。decision_refs 使用本项目 source_id/fact_id/revision，引用既有有效决定；变化、非 current 或缺失触发重估，不修改决定本身。

放弃方案采用 `{option,reason,reconsider_when}`；仅为解释历史，不是永久禁令或执行计划。正文最多 4096 字节，关联列表与解释字段均有有限数量/长度约束。

## 2. 权限和状态

新增明确 assignment write_actions `experience_note` 与 `experience_feedback`；旧绑定不自动获得它们。worker 只能编辑自己拥有、分派 task/workspace 内的 task 范围经验；可以在自己的任务内对可读经验反馈。project 范围的建立/采纳、扩大范围、修改他人记录限 governor。reader 仅使用查询入口。

任务范围经验只向该任务获派成员、作者和 governor 可见；project 范围仅向有 read_project_shared 的成员及 governor 可见。项目经验的引用必须均已项目共享，避免由摘要绕过原来源权限。查询时继续核对当前来源策略；来源不可读则不返回经验正文。

proposed 不作为已采纳建议。获明确经验写权限的作者可以维护本任务 active 状态，无需另走全项目审批。暂停、退役、恢复均为显式新修订；不改任务状态、其他经验或原操作。

反馈必填 feedback_id、准确 experience_id/note_revision、outcome=helpful|failed|corrected|not_applicable|observation、summary、evidence_refs。failed/corrected 仅给准确修订加 review_needed，禁止自动暂停。旧版迟到反馈保留在旧版；不污染新版。不同成员不能改对方反馈。

反馈另有 visibility=self|task|project（缺省 task），概览、计数、详情和引用都按此及当前来源权限过滤。工作者发布 project 反馈还需已有 share_project 权限，且证据必须已项目共享。共享经验不使私有反馈自动公开。

可选 use={status:applied|not_applied|unknown,context:[带来源的当时条件]} 保留本记录作者的实际使用依据；只查看不登记使用。效果未知时 outcome=observation，不能算成功。评价者可以用 application_ref={feedback_id,revision} 引用已有精确应用记录，保留实际应用人和评价人各自身份；所指应用必须是同一经验准确修订且当前可读。无已知应用时不制造该字段，不要求每次工作另写应用回执。

## 3. 同一引擎和原子写入

新增 `experience_note`、`experience_feedback` 写入口（plan/execute/get）；新增 `experience_query` 只读入口（notes/feedback/history/get/feedback_get/feedback_history）。CLI、MCP、角色端点走同一实现和验证。工具展示不是权限授予。反馈的列表、详情、反例计数、应用引用及导出共同核对当前与准确历史权限、原经验修订和来源；不可读反馈不泄露结果或改变他人建议状态。主管家不能替原作者修订反馈，可用自己的身份另写评价。

计划存于现有 worker_plans，冻结 actor、binding_revision、replica epoch、任务指纹、准确源引用与预期记录修订。执行重新检查全部相关范围；只接受 plan_id，不允许替换字段。完成计划重试只读原结果，不重复事件；同 ID 同内容新请求复用既有效果，不因旧 expected_revision 重复写入。不同内容必须提供当前 expected_revision 与下一 revision。

记录、历史、索引水位、事件与完成回执在同一 SQLite 事务内提交。中途故障整笔回滚，原计划仍可查后重试。恢复副本的旧计划惰性保留；不得重放。并发保留一个成功版本，另一方取得 BUSY 或明确修订冲突后重读。

## 4. 查询、可发现性与索引

查询参数随 `section` 选择，省略 `section` 时为 `notes`：`feedback`、`history`、`get` 必须提供 `experience_id`；`feedback_get`、`feedback_history` 必须提供 `feedback_id`。例如 `{"section":"feedback","experience_id":"same-artifact-practice","limit":5}` 列出这一条经验的反馈；列表并非全项目无条件反馈扫描。`get` / `feedback_get` 的 `revision` 指准确记录版本，`feedback` 的 `revision` 则筛选经验版本。参数缺失拒绝不算已读取。

独立经验索引与 schema 版本。首次明确授权写计划安装索引；读取不创建或重建。尚未安装且无数据时说明 empty/not_installed；有记录但索引缺失则具名报错，不能静默当空。主管家可以用 experience_note 的 install_index=true 明确计划并执行修复；未来格式拒绝写。旧兼容写入通过触发器更新水位。

默认查询 active 候选，按项目范围/指定任务范围严格筛选后以稳定 ID 分页。可明确查询 proposed/paused/retired 和准确历史。默认 5、最多 20；真实载荷预算小于 16 KiB MCP 完整响应，正文过长分页或返回明确详情引用，不能静默漏条。反馈分页及导出额度按实际可读集合计算，不用不可读条目制造空续页或暴露扫描计数。返回 candidate / not_applicable / unknown / review_required，并保留 reason_codes、missing_evidence 与 feedback_warning。candidate 只表示已提交条件的确定性比对通过，不证明建议一定有效。

只有 `candidate` 在默认结果中包含建议摘要。其余三种结果均扣留建议和问题正文，只给经验编号、版次及结构化核对信息。需要复核某一版时，显式调用 `experience_query` 的 `section=get` 并指定编号和版次；任务权限及来源可读性检查继续生效。

worker_brief overview/tasks 增加极简入口：候选计数、反例待复核计数、查询工具名及 requires_condition_check。计数不是适用结论，按授权 SQL 过滤；不装入正文或历史。分页指纹涵盖当前条件、经验水位、绑定版本和来源/决定变化，变化时重新选择。

查询的 `missing_condition_groups` 是附加诊断，最多列出 `applies_when`、`exclusions`、`reevaluate_when`、`exclusion_groups` 四个合同组名；`missing_evidence` 继续保留缺少的条件键。混合缺项可用准确经验正文对照，不重复输出长条件值。合取排除已被某一已知值否定时，该组其他未知值不列为必要缺项。此诊断不改变原比较优先级、unknown、reason_codes 或持久记录，不改变合同版本。来源不可读的 `source_unavailable` / `context_gaps` 与条件值缺失分别解释。

工作方法先从获准当前来源核必要条件，仅在关键事实确实无法取得且会改变下一步动作时询问用户。经验作者只记录有依据、会改变建议的可观察条件，无依据的可选重估条件可留空。来源版本变化后比较实际语义并保存准确理由；没有新的条件变化或反例，不为清除提示反复修订经验。既有明确授权工作照常推进，不把一次实际动作写成完整适用性或效果证明。

使用部分索引选 active/task/scope 和反馈 note/revision/outcome。百/千/万停用历史不逐条加载到普通上下文。查询无相关记录时继续原任务，不制造任务或回执。

## 5. 保存、交换与部署

项目备份包含完整新集合/不可变历史与准确对象；还原检查索引版本，保留 standby。selected 文件检查点不冒充整库备份。

Git view 增加显式经验能力版本与选定经验/准确历史及必要来源闭包；包含经验或反馈的封包使用 packet.v2，旧版端点拒绝该格式。全部选定来源附带导出时的当前版本/权限元数据，不能把包内最高历史稿冒充当前条件。决定仅传修订、状态、身份等判断所需投影，正文仍走授权共享。离线端显示 last_known，不新建任务账本；允许只读经验与受限反馈回包。中央导入重新核对当前邀请、原视图与回包的相同身份/修订，以及绑定、准确原经验修订和反馈证据；撤权/冲突拒绝，旧版反馈归旧版。旧端点不支持能力时必须具名缺失，不能宣称完整经验接手。

历史经验证据仅携带准确选定或依赖的正文；来源最新版本只作权限/版本元数据，除非其正文也被独立选中。

导出计划先保存准确包指纹与选定输出位置；本地文件与数据库登记不宣称跨介质原子。中断后使用 worker_exchange mode=get + plan_id 读取实际文件/中央登记状态；只有两者都匹配、且当前邀请/成员及记录仍允许向接收方披露时，才可作为待 Git 发布包。历史登记事实不因撤权消失，但“现在可发布”须变为否。若原来源已变，旧计划不得续办，须审阅新计划；输出有后续编辑时不覆盖。任何本地导出均不表示已推送远端。

先做隔离资格，再准备独立候选与精确原岗位采用。固定旧运行包、原任务/工作区、未完成工作和公开发行不随开发切换。真实岗位验证用户已授权由工程代为协调，操作 AI 窗口属于此次验收手段，不算产品自动调度能力。

## 6. E0 固定基准与资格门槛

先保存当前源代码指纹和原始旧 agenda 基准；原有基准不覆盖。新经验基准固定合成输入：5 条相关 active，100/1000/10000 条无关或停用历史、精确反例及版本变化。参考全量选择器与索引版相同语义、样本数、顺序和缓存条件；记录首读、9 次热读 p50/p95、载荷/实际加载量、近似 SQL 步数和记录/事件前后摘要。

硬门槛：选择语义相同；读取零业务写；无越权、重复作用、无关暂停或历史丢失；完整响应 ≤16384 字节；固定相关集合的加载量不随停用历史线性增长。时间是本机工程回归信号：相同旧 agenda 用例 p95 超过基线的 max(2 倍, +5 ms)，或新查询 10000 历史 p95 超过 100 历史的 max(3 倍, +10 ms)，先定位并解释/修复，不直接宣布性能通过；噪声复测必须同时重测两侧并保留原数据。

E-V01–E-V26 沿完整规划执行。真实案例优先验证成果身份连续性、历史徽标建议被后续有效决定替代；不得为了造反例改坏真实资料，也不因引用真实案例就提前声称已脱敏可公开。
