# 电脑端架构

[状态](PROJECT_STATUS.md) · [开发流程](DEVELOPMENT.md) · [历史设计](个人助手架构设计.md)

系统以一个本机 Python 服务承载多个业务模块。前端请求明确的动作，服务端决定权限、数据访问与模型路由。业务功能复用同一套模型、存储、任务与工具接口。

```text
Edge 电脑网页   web/
    │  本机 HTTP / WebSocket
    ▼
接口与生命周期   assistant/api/
    │  动作名、输入、服务端权限
    ▼
应用层           assistant/application/
    ├─ 会话、Codex 导入导出
    ├─ 主助手 → 规则或模型分类 → 求职助手 / 科研助手
    └─ 任务调度 → 工作流、工具策略、长期记忆
    │
    ▼
业务模块         assistant/modules/ + assistant/domains/
    │  通过端口调用外部能力
    ▼
适配器           assistant/adapters/
    ├─ Hermes / GPT、DeepSeek、兼容服务商
    ├─ SQLite、用户加密存储、文档、技能目录
    └─ 招聘官网、Edge、语音识别、向量检索
```

## 从入口找实现

| 入口 | 职责与约束 |
| --- | --- |
| [启动脚本](../scripts/control.ps1) → [服务](../scripts/server.py) → [组装入口](../assistant/bootstrap.py) | 创建依赖、注册动作、注入模型与存储。测试可替换具体实现 |
| [电脑接口](../assistant/api/desktop.py) | 单机 aiohttp 服务。检查 Host、来源与请求类型。提供健康检查、能力查询、通用调用及专用的导入和音频通道 |
| [动作与工具注册](../assistant/application/registry.py) | `GET /v1/capabilities` 按授权列出动作。`POST /v1/invoke` 接收 `action` 和 `input`。拒绝未知动作、越权、额外输入和不符合约定的输出 |
| [主助手](../assistant/application/agent.py) · [专属助手](../assistant/application/specialists.py) | 主助手处理指令和分类建议。专属助手每次使用独立角色与空历史，按域授予工具权限。材料预览票据一次有效，时限 180 秒 |
| [求职模块](../assistant/modules/career/module.py) · [领域逻辑](../assistant/domains/career) | 组装匹配、面试、账号、岗位与投递。旧 application 导入路径保留兼容，新逻辑在业务目录维护 |
| [科研工具](../assistant/modules/research/tools.py) | 仅对本次材料提取研究线索。求职与科研的内部工具分别授权 |
| [端口](../assistant/contracts/ports.py) · [模型路由](../assistant/adapters/models.py) | GPT 经 Hermes 和本机 Codex 授权，其他模型按服务商选择。错误向调用方返回，不静默切换 |

## Hermes 运行边界

AGENT-02 复用本机锁定的 Hermes 源码。升级前先运行[隔离集成测试](../tests/test_hermes_native.py)，重点核对工具集、子任务接口、MemoryStore 读写扩展点及 Cron 到期语义。

| 能力 | Hermes 执行 | 项目保留 |
| --- | --- | --- |
| GPT 对话 | [运行时](../assistant/adapters/hermes/runtime.py)创建独立工作进程配置，AIAgent 在一次对话内按需调用工具，最多 6 轮 | 模型选择、消息保存和并发限制。分类、结构化生成、GitHub 流程咨询继续使用无工具入口 |
| 工具和子任务 | [原生工具注册](../assistant/adapters/hermes/native.py)复用[领域工具](../assistant/modules/evidence.py)。SubagentLifecycleService 负责启动、等待与取消。每轮每域最多委派一次，深度 1，子任务最多 4 轮 | 只暴露技能词、研究指标和分域委派。子助手只收到本轮材料及指令，沿用父模型。工具调用时重查本机授权。显式专业助手入口保留脱敏预览与一次性票据 |
| 长期记忆 | [MemoryStore 适配](../assistant/adapters/hermes/memory.py)复用原生增改删、内容检查、同类新增去重和锁 | 继续在原 DPAPI 文件读写，按记录编号与修订号编辑，保留分类和向量检索。关闭模型自动读写及回合后回顾，避免默认加载私人笔记 |
| 后台调度 | [Cron 适配](../assistant/adapters/hermes/timers.py)分开使用通用任务和 BOSS 的定时目录。get_due_jobs 按时间认领本次执行，compute_next_run 推进通用每日任务 | 定时目录仅投影任务编号、时间及调度元数据。任务内容和结果仍加密。应用检查依赖、并发、暂停和版本，运行已确认的工作流。重启依据加密队列重建定时索引，错过多个周期仅补一次 |

DeepSeek、兼容服务商与实时面试沿用各自的传输接口。模型无终端、浏览器操作、上传、投递或消息发送权限。BOSS 定时任务仅能筛选。

## 关键路径

**UI-07** [求职导航](../web/career-tools.js)只注册账号、资料库和 BOSS 三个工具。旧投递与官网岗位书签回到当前练习。[任务结果](../web/agent.js)保留按岗位编号带入练习的路径，继续复用 `career.apply` 的 `practice` 操作。窗口移除不改变加密记录或后台只读筛选。

**PROFILE-01** [档案规则](../assistant/domains/career/dossier.py)定义栏目、记录标识和导入合并逻辑。[档案存储](../assistant/adapters/storage/career_profile.py)首次读取旧资料后另存加密档案，保留原文件。旧附件沿用原文件，新附件与选中字段一次写入。导入预览在内存保留十分钟，提交校验档案修订号与勾选范围。投递打开期间禁止更改档案，面试记录保留当次文本快照。BOSS 默认在本机按档案摘要匹配，手动设置的要点优先。

**BOSS-01** 在 [career.boss](../assistant/modules/career/boss.py) 单独注册桌面权限。服务启动时挂载只读筛选时钟，与通用任务和模型工具隔离。[Edge 适配器](../assistant/adapters/boss.py) 使用该账号的独立资料和可见页面，[匹配逻辑](../assistant/domains/career/boss.py) 在本机筛选排序。首次成功筛选后每 30 秒检查是否到时，每天最多调度一次。

**BOSS-02** [登录和读取](../assistant/adapters/boss_reader.py)通过[Windows UI Automation](../scripts/boss-read.ps1)核对助手启动的独立 Edge 进程、单标签窗口、官网地址及账号菜单。手动筛选遇到验证时等待本人完成，定时任务直接停止。只读取可见岗位信息，按编号去重，缺失的招聘者和薪资留空。`career.boss` 的 `progress` 返回当前阶段和计数，`login` 单独核验，不会启动定时筛选。

**BOSS-04** [会话管理](../assistant/adapters/boss_session.py)按绑定编号复用普通 Edge 的专用资料目录。只隐藏助手新建的空白窗口。账号入口和岗位详情按地址复用手动浏览窗口，任务结束释放工作窗口，服务清理不关闭手动窗口。重启后按可执行文件和资料目录识别原进程，重新核对官网账号。详情地址只使用本机已记录的岗位编号构造。

登录和筛选只观察当前工作窗口。本人完成验证且官网跳离搜索结果后，最多恢复一次原查询。[沟通适配](../scripts/boss-contact.ps1)使用同一浏览器的可见控件核对岗位、接收人及会话。操作参数经标准输入传入，接收人或回执无法确认就停止。按本机日期计算 30 天，旧记录缺少首次招呼日期时采用原推荐日期。官网已沟通标记单独记录，历史岗位编号重新出现时归档旧记录，发送结果不明的记录不会自动解除限制。

**BOSS-06** 核对和首次沟通可复用专用 Edge 中地址匹配的单标签详情窗口。读取主岗位标题和官网公司链接，在职位描述内定位招聘者并核对所属公司。排除相似岗位和滚动固定栏副本。成功核实账号后更新本次服务的登录状态。

官网可能在岗位页打开聊天弹窗。仅对首次招呼检查该弹窗，核对招聘者、公司、空消息列表和空输入框，填写前后复核，发送后要求同一列表出现与原文相符的己方消息。无法确认时保留待核实状态。独立聊天页仍单独检查会话头。

**BOSS-05** [待确认页](../web/career-boss.js)通过 `preview` 逐项核对招聘者。无法确认、重复或已联系者从可发送列表排除并标注原因。没有可发送项时不签发票据。账号不符或官网要求验证时中止整批。招呼模板按账号从本机加密记录读取。

点击「一键发送」时，若文字或勾选有变，`preview` 使用原票据核对岗位范围，仅允许保留已核实的接收人和修改文字。换发票据后原票据失效，到期时间不变。`send` 只使用票据内的内容，`progress` 报告当前序号和已完成数量。回复和简历仍单独确认。

筛选、发送和检查回复共用互斥锁。加密存储按账号编号区分，保留当天配额、岗位、联系记录与最近收到的消息。确认票据有效五分钟，只能使用一次，绑定账号、版本、岗位和原文。逐条发送前先持久化待核实状态，遇中断或结果不明时禁止自动重发。定时器和模型均无权确认消息。

聊天首页和求职页共用 [shell.css](../web/shell.css) 的侧栏与主题样式。求职工具由 [career-tools.js](../web/career-tools.js) 在主内容区切换，练习区域在当前页面内保留。对外操作的确认弹窗独立于导航。

技能目录扫描时跳过元数据标记为 `enabled: false` 的技能。UI-04 停用求职面经技能，同时移除其专用路由、检索类型与模型调用入口。独立科研助手仍使用原有的科研技能。

**指令到执行**。普通聊天沿用会话服务。`agent.plan` 先识别明确指令，不确定时可预览并确认 `agent.classify`。分类只建议去向。专属助手经 `agent.delegate` 预览后执行。[技能目录](../assistant/adapters/documents/catalog.py) 按需扫描 `skills/{career,research}/<目录>/SKILL.md`，仅加载提示正文。工具另由服务端注册与授权。通用聊天、开发文档 Skill 和 GitHub 同步各有独立入口。

**岗位到面试或投递**。[调度器](../assistant/application/tasks.py) 执行 [refresh 或 shortlist](../assistant/modules/career/workflows.py)。前者查询官网，后者读本机记录。先取岗位并筛选，再按配置处理资料与面试重点。默认并发上限为 2，官网检索同时最多 1 项。单次任务最多依赖 10 个单次任务。后台流程没有填写或投递权限。

- [官网适配器](../assistant/adapters/recruiting) 各自负责列表和解析。公司前缀与官网职位号组成 `job_id`，贯穿岗位、提交尝试、看板、面试、复测与报告。修改导入的岗位内容会解除自动关联。手工记录不猜测归属。
- [投递流程](../assistant/modules/career/apply.py) 由用户逐岗发起，填写与最终提交分别确认，结果不明保留「待核实」。
- [账号存储](../assistant/adapters/storage/career_tools.py) 与投递流程按[官网规则](../assistant/domains/career/portals.py)检查重复绑定。规范化公司名相同或完整主机名相同即阻止新建第二条。已有账号保持原编号，网申复核指定账号和已核验网址，不自动合并旧记录。
- [本地语音界面](../web/voice.js) 经同源 `/v1/career/stream` 发送本机 16 kHz 单声道音频。X-ASR 给出临时字幕，结束后经 `/v1/career/voice` 校验场次、版本与题号，再由 SenseVoice 校正。提交的文字进入原面试记录与 Markdown 报告。
- **VOICE-02** [电话和视频界面](../web/interview-call.js)通过同源 `POST /v1/career/realtime` 访问[通话服务](../assistant/modules/career/realtime.py)。`status` 与 `configure` 管理专用密钥状态。`preview` 生成五分钟单次确认票据并展示材料，`connect` 绑定场次修订号和通话模式，拒绝视频媒体协商。ModelRouter 的[实时适配器](../assistant/adapters/realtime.py)仅向 OpenAI 官方端点交换 SDP。连接建立后浏览器直接传输语音，每轮由模型进行[语义端点检测](https://developers.openai.com/api/docs/guides/realtime-vad)。浏览器按发言顺序合并异步字幕，`finish` 以原修订号保存本地复盘。无表结构迁移。没有普通聊天、工具执行或招聘平台权限。

**存储和外发**。本机用户目录 `%LOCALAPPDATA%\Personal-Assistant` 与源码分离。Windows DPAPI 保护模型凭据、求职资料库、任务和显式记忆。[记忆检索](../assistant/application/memory.py) 在本机按需计算向量。聊天、面试 SQLite 记录及导出含明文。网页只监听回环接口，模型请求、官网读取和 GitHub 发布仍会访问外部服务。

## 如何扩展

- 增加业务 Skill 时使用 UTF-8，元数据包含单行 `name`、`description`。名称按域以 `career-` 或 `research-` 开头，保持唯一。重新扫描后验证预览、权限及失败路径。
- 增加官网时补充合法域名与链接校验、独立适配器和异常页面用例。登录后的表单支持需独立验证。
- 增加模型时遵循[模型接入](模型接入.md)的文本接口。增加动作时在所属模块注册权限和数据约定，配套拒绝路径测试。
- [项目文档同步](../skills/project-doc-sync/SKILL.md) 供开发时的 Codex 使用。它独立于个人助手运行时，不会给聊天模型新增文件操作权限。
