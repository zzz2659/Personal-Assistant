# GitHub 增量同步

在 Codex 中输入 `$github-safe-sync 准备个人助手更新，先给我看差异`，可以一次完成检查和打包。确认发布时，Skill 将所有目录合成一个公开提交。只查看用 `$github-safe-sync 检查个人助手`。

第一次推送前，如果 Git Credential Manager 没有该账号的登录记录，请在本机 PowerShell 运行 `git credential-manager github login --browser`，在浏览器中选择有仓库写权限的账号。登录未过期时后续无需重复操作。无需将密钥写入聊天。

## 电脑端流程

在电脑端点击侧栏「GitHub 同步」，或发送 `/github` 查看待发布差异。上传前先检查新增和修改项。未跟踪文件须先明确加入本机版本管理。删除、冲突和经过单独脱敏的文档不会自动上传。脚本按当前工作区内容检查，包含已经跟踪但尚未提交的编辑。

1. 点「生成更新包」。会再次获取公开 main 并复核本机内容，遇到版本变化需重新检查。包内 files 目录保存待发布文件，manifest.json 只供本机检查。
2. 点「复制发布指令」，粘贴到安装了 github-safe-sync 的 Codex 会话。审核实际文件差异并确认后，Skill 以公开 main 为父提交，在隔离的 Git 仓库中一次推送。开发分支和旧历史留在本机。
3. 发布后会自动从 GitHub 回读核验。如果推送结果不确定，先点「核验上次更新」或输入 `/github 核验`，验证上一个包的所有文件。全部一致才更新对应文件的基准。遇到网络超时先核对远端提交，避免重复发布。

输入 `/github 咨询 怎么审查 PR` 时，当前模型会依据 Hermes 官方 github Skill 解释流程，沿用普通聊天的上下文策略。咨询不会运行终端。普通检查、打包和核验走专用接口，不会向模型发送源码或对话。面板不具备 GitHub 写权限。

## 性能与存储

预览始终重新检查本机内容，远端版本可复用 60 秒，命中时界面显示快照年龄。需要实时状态时在 Codex 要求强制刷新。打包、推送前和核验时必须联网。首次建立缓存或公开分支变化时通过 Git 获取对象，版本相同时只查询分支指向。不同目录的文件共用一次推送。审核、测试和网络等待仍会耗时。

配置、独立 Git 仓库及更新包仅保存在当前 Windows 用户的 %LOCALAPPDATA% 下 Personal-Assistant/github-sync 目录。更新包是本机明文文件，不要上传整个目录。安装和首次配对参见[同步 Skill](../skills/github-safe-sync/SKILL.md)及其[配置说明](../skills/github-safe-sync/references/setup.md)。
