# 个人助手 · 电脑版

[打开电脑端](http://127.0.0.1:9144/) · [架构设计](docs/个人助手架构设计.md) · [P1.0 开发与验收](docs/P1.0.md) · [分阶段开发计划](docs/分阶段开发计划.md)

Windows 本机运行的个人助手。支持 GPT、DeepSeek 和兼容 OpenAI Chat Completions 的文本模型，提供本地会话、手动导入导出 Codex 对话、求职条件比对示例。模拟面试和科研助手仍在规划中。

## Windows 快速开始

准备 Git、uv 和 Windows x64 环境。使用 GPT 和导入功能需要自行安装并登录 Codex。请在 PowerShell 中执行以下命令。

~~~powershell
git clone https://github.com/zzz2659/Personal-Assistant.git
Set-Location Personal-Assistant
.\setup.ps1
.\engine\Scripts\python.exe -X utf8 scripts/server.py
~~~

首次安装时，setup.ps1 从官方仓库拉取指定版本的 Hermes，核对提交并根据上游锁文件安装依赖。后续启动无需重复安装。在浏览器打开 [http://127.0.0.1:9144/](http://127.0.0.1:9144/)。后续也可使用根目录的启动脚本。首次使用请从左上角菜单选择已授权的模型或[添加服务商](docs/模型接入.md)。本项目不附带模型密钥、预装运行环境或用户数据。

## 使用

- 左上角模型菜单 → **添加模型** → 选择服务商或自定义地址 → 填密钥 → 获取并勾选文本模型 → **保存并使用**。本机服务可以留空密钥。支持手填模型 ID，保存后立即生效。详见[模型接入与接口说明](docs/模型接入.md)。

- 左侧新建或切换对话。草稿只在本页内按会话暂存，刷新页面前请先处理草稿。长会话默认加载最后 50 条，点「加载更早的消息」向前翻页。
- 左上角选择模型。GPT 走 Hermes 和本机 Codex 登录，DeepSeek 直连官方 API，二者独立计费。浏览器会记住上一次选择。服务商不可用时不会自动切换。每次发送当前问题和最近最多 24 条历史。旧话题切换服务商会先提示，不想传递历史时可新建对话。
- 左下角个人助手 → 设置，可编辑或移除已添加的服务商、选择外观、替换 DeepSeek 密钥或刷新模型列表。新密钥需先通过官方模型列表验证，再加密保存到当前用户的 %LOCALAPPDATA%\Personal-Assistant\deepseek.dpapi。设置不会取回旧密钥。请勿在聊天中粘贴密钥。
- Ctrl + K 按标题查找历史。加号菜单可以插入本地纯文本，仅在确认发送后提交。Enter 发送，Shift + Enter 换行。支持复制回复、整段对话、Markdown 代码块与表格。
- 「从 Codex 选择对话」读取本机未归档会话。先核对预览，10 分钟内确认，生成独立文字副本。原对话保持不变。
- 「导出当前对话给 Codex」按需保存 Markdown。选择「复制给 Codex」后自行在本机 Codex 对话中粘贴并发送。不会自动同步、上传或改写 Codex 历史。
- 「连接自检.cmd」检查本机服务和能力清单，不调用 GPT。另有查看运行状态、重启和停止脚本。若 Codex 授权过期，请在电脑 Codex 内续期。

## 数据与维护

- %LOCALAPPDATA%\Personal-Assistant 下的 chats.sqlite3 保存聊天内容，exports 为导出的文档，backups 为本地备份。数据库及导出文件均为明文。不要上传此目录。新导入的 Codex 记录会尝试遮盖常见的 API 密钥格式，导入前仍需核对预览。
- 本机回环接口供个人电脑使用。其他能够访问本机端口的进程也可能读取历史。共享设备上使用完毕建议停止服务。
- 根目录 Git 管理自研代码，hermes-agent 保持独立。运行环境、安装包、私密数据不入库。不要随意移动 engine、runtime、cache/python。上游源码固定到 [b0e6904a](https://github.com/NousResearch/hermes-agent/commit/b0e6904a8d70ba3f4d2bb716ea09ab720d3ceade)。
- [手机原型](docs/手机安装.md) 已暂停维护。当前服务仅支持电脑端。
