# 开发与交付

[状态](PROJECT_STATUS.md) · [架构](ARCHITECTURE.md) · [任务](TODO.md) · [交接](HANDOFF.md)

## 接手项目

在已部署的 Windows 工作区根目录运行以下只读检查。先区分本轮变更、用户未提交工作和历史记录。首次从公开仓库安装按其 README 准备环境。开发脚本使用项目 Python，Edge 流程使用另装 Playwright 的 Python。

BOSS 专用窗口需要 Windows PowerShell、Microsoft Edge 和项目环境中的 pywin32、psutil。公开安装脚本单独维护，安装或修复后运行 `.\engine\Scripts\python.exe -I -B -c "import win32api, win32gui, win32process, psutil"`。如果缺少依赖，可用已安装的 uv 执行 `uv pip install --python .\engine\Scripts\python.exe --only-binary :all: pywin32==311 psutil==7.2.2`，再复查导入。

```powershell
git status -sb
git log -5 --oneline
git diff --stat
git diff --cached --stat
.\engine\Scripts\python.exe -I -B -X utf8 scripts/diagnose.py
```

语音与本机语义检索需要 Windows 中文语音、Edge、Python 3.11 x64 和相应模型。首次启用时依次运行 `scripts/install-voice.ps1`、`scripts/install-intelligence.ps1`。已有环境先检查，无需每次重装。见[语音环境与操作](主助手与求职验收.md)。

## 九步开发流程

| 步骤 | 完成条件 |
| --- | --- |
| 1 需求分析 | 每项功能开发前先与用户沟通目标、业务流程、隐私限制与实现方案，确认范围并关联任务编号 |
| 2 流程及验收 | 列出正常、取消、失败和恢复路径。页面先展示布局、入口及交互规划，用户确认后再实现 |
| 3 数据库与接口 | 定义动作、权限、输入输出和兼容性。若改变持久化，准备备份、迁移及恢复验证 |
| 4 核心业务 | 先实现可单独验证的领域逻辑，文件、网络、浏览器由适配器处理 |
| 5 Agent、Skill、Tool | 复用现有注册表与流程，明确模型可见材料、工具权限和拒绝条件 |
| 6 电脑端 | 提供操作入口、加载状态、错误恢复和必要的确认界面 |
| 7 单元与集成 | 用隔离数据测正常与异常路径，记录实际命令和结果 |
| 8 实际验收 | 复现用户场景。区分虚构样例、模拟页面、真实设备和真实外部结果 |
| 9 文档与发布 | 用 `$project-doc-sync` 核对九份文档，按需部署。用 `$github-safe-sync` 审核累计差异，本机 main 提交后自动发布，核验结果和遗留事项 |

按改动选择适用步骤。纯文档变更不需要数据库迁移或重启。未实测的项目记录具体原因，不能按通过处理。

## 验证命令

| 场景 | 在项目根目录运行 |
| --- | --- |
| 后端、路由、权限、持久化及兼容性 | `.\engine\Scripts\python.exe -B -X utf8 scripts/test_p0.py` |
| AGENT-02 Hermes 原生接入 | `.\engine\Scripts\python.exe -B -X utf8 -m unittest tests.test_hermes_native tests.test_hermes tests.test_agent tests.test_intelligence tests.test_boss`。使用锁定的上游源码，模拟模型返回、时钟和网站，验证工具范围、子任务隔离、加密读写、后台暂停和恢复 |
| 聊天与模型界面 | `python -B -X utf8 tests/web_smoke.py` |
| 求职页面与模拟表单 | `python -B -X utf8 tests/career_smoke.py` |
| BOSS 专用浏览器会话 | `.\engine\Scripts\python.exe -I -B -X utf8 tests/boss_session_smoke.py`。使用 pywin32、psutil、临时 Edge 资料及本机模拟站点，检查登录恢复、跨窗口复用、服务重连、模拟沟通和连续验证停止。真实官网需另行只读验收 |
| BOSS 登录续筛、每日配额、30 天去重与发送确认 | `.\engine\Scripts\python.exe -B -X utf8 -m unittest tests.test_boss`。使用模拟适配器、虚构账号与岗位 |
| 离线语音、虚拟麦克风、语义检索及报告 | `python -B -X utf8 tests/voice_smoke.py` |
| 电话及视频面试 | `python -B -X utf8 tests/realtime_smoke.py`。两个本机 WebRTC 端点与虚拟设备，外部 HTTP 拦截。检查接通、打断事件、迟到字幕、静音、摄像头隔离、挂断和断线保存。后端回归另含 [test_realtime.py](../tests/test_realtime.py) 的授权和传输模拟。真实音质、延迟与模型权限另验 |
| 文档脚本及临时仓库钩子 | `python -B -X utf8 skills/project-doc-sync/scripts/test_project_docs.py` |

使用虚构数据和临时目录。真实模型请求、本人登录、真实材料外发或提交需要相应授权。服务代码更新前确认没有正在进行的面试或任务，保留备份和原版本。部署后重新自检并复核受影响入口。失败先停用有问题的功能，依据已验证的备份和版本恢复，避免覆盖用户新资料。

## 每次开发完成后

调用 [project-doc-sync](../skills/project-doc-sync/SKILL.md)，依据本轮实现和证据逐项核对。开发提交至少同步前四项。其他文件有实质变化才更新。原中文专题文档保留为使用说明或历史依据。

| 文件 | 维护时机与内容 |
| --- | --- |
| [PROJECT_STATUS](PROJECT_STATUS.md) | 更新已实现范围、测试日期和未验项 |
| [TODO](TODO.md) | 推进对应编号，记录验收证据或阻碍 |
| [HANDOFF](HANDOFF.md) | 替换为当前交接摘要，保留未解决的决策和下一步 |
| 根目录 CHANGELOG.md | 记录用户影响、兼容性、验证和升级事项，发布前放在未发布区 |
| 根目录 README.md | 功能、安装或使用入口变化 |
| [ARCHITECTURE](ARCHITECTURE.md) | 模块边界、调用链、数据、权限变化 |
| 本文 | 开发命令、依赖、测试、部署和发布流程变化 |
| [ROADMAP](ROADMAP.md) | 里程碑范围、顺序和完成标准变化 |
| 根目录 AGENTS.md | 长期约束、协作方式、接手和收尾规则变化 |

```powershell
$docs = 'skills/project-doc-sync/scripts/project_docs.py'
python -X utf8 $docs check
# 人工核对差异并仅暂存本次变更后执行
python -X utf8 $docs check --staged
git diff --cached --check
git diff --cached --stat
```

本机开发仓库通过 Git 的 pre-commit 校验暂存内容。普通 Markdown 等纯文档变更检查九份文件完整性和常规相对链接。含代码、配置或测试的提交还要求上述前四份文档有差异。脚本只检查结构和范围，真实结论须依据测试人工核对。它不会自动更改暂存区。

## 复用和发布边界

其他项目可单独使用该 Skill。先读原有规范，在目标根目录运行技能脚本的 `init`，补全新文档并核对已有 AGENTS。需要提交检查时从稳定的本机 Skill 目录运行 `install-hook`。已有钩子需手动合并。仅在当前仓库生效，卸载用 `remove-hook`。未初始化的公开副本仍可正常运行助手。

本机原始开发历史和公开仓库分开管理。当前自动发布仅同步审查合格的白名单文件。本机 AGENTS、CHANGELOG 不在白名单，公开 README 独立维护。启用自动发布时，提交前检查全部拟发布差异。提交后按[GitHub 同步说明](GitHub同步.md)核实公开提交与远端状态。不得根据本机提交成功推断远端已经更新。发布失败保留本机成果，核查失败原因和远端状态后再决定重试。
