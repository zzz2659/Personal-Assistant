# GitHub 增量同步

在 Codex 中输入 `$github-safe-sync 准备个人助手更新，先给我看差异`，可以一次完成检查和打包。确认发布时，Skill 将所有目录合成一个公开提交。只查看用 `$github-safe-sync 检查个人助手`。

第一次推送前，如果 Git Credential Manager 没有该账号的登录记录，请在本机 PowerShell 运行 `git credential-manager github login --browser`，在浏览器中选择有仓库写权限的账号。登录未过期时后续无需重复操作。无需将密钥写入聊天。

## 本机自动发布

本项目每次开发完成后，先用 `$project-doc-sync` 同步文档，再用 `$github-safe-sync` 核对自上次成功发布以来的改动。提交到本机 main 后，Git 自动调用同一 Skill 的发布脚本。用下方的 `status` 对照本机 HEAD、公开提交和文件数。只有本次提交对应的结果为 `published` 才表示新版本已上传并回读通过，`unchanged` 表示没有需要发布的差异。用户当次要求暂停、仅本地或先确认时，按当次要求执行。

仅为明确启用的项目安装本地 post-commit 钩子。main 提交完成且工作区干净时自动检查，代码变更执行回归测试，网页变更另跑两套 Edge 流程。新文件需先加入本地版本管理。只有版本和本地提交逐文件一致、测试通过、远端未变化的白名单内容才会发出。使用独立公开历史，排除私密资料、需要单独脱敏的版本和远端删除。自动扫描无法判断所有业务隐私，提交前仍需审核实际差异。

普通文件保存、重启服务、其他分支提交和检出操作不会发布。自动发布前会等待测试和网络请求。失败不撤销本地提交，不能仅凭 git commit 成功判断发布成功。遇到未验证推送先执行核验，再检查远端历史。遇到冲突、敏感信息或测试失败时停止，不强推。

在项目根目录使用已安装 Skill 的脚本查看状态、暂停或重跑。启用前需完成同步基准初始化。脚本不会接管已有的其他钩子。

```powershell
$auto = Join-Path $HOME '.codex/skills/github-safe-sync/scripts/auto.py'
.\engine\Scripts\python.exe -I -B -X utf8 $auto status
.\engine\Scripts\python.exe -I -B -X utf8 $auto disable
```

启用时使用同一命令并换成 `enable --repo OWNER/REPO --test-python (Get-Command python.exe).Source`，测试解释器应已安装 Playwright。已启用时可用 `run --repo OWNER/REPO` 重跑。环境变量 `PA_SKIP_PUBLISH=1` 只跳过当次触发，后续提交会重新比较所有未同步的合规变化。长期不应公开的文件请从发布范围排除。状态和开关分别写入私密配置目录中的 auto-status.json 和 auto.json。

## 电脑端流程

在电脑端点击右上角「··· → GitHub 同步」，或发送 `/github` 查看待发布差异。上传前先检查新增和修改项。未跟踪文件须先明确加入本机版本管理。删除、冲突和经过单独脱敏的文档不会自动上传。脚本按当前工作区内容检查，包含已经跟踪但尚未提交的编辑。

1. 点「生成更新包」。会再次获取公开 main 并复核本机内容，遇到版本变化需重新检查。包内 files 目录保存待发布文件，manifest.json 只供本机检查。
2. 点「复制发布指令」，粘贴到安装了 github-safe-sync 的 Codex 会话。审核实际文件差异并确认后，Skill 以公开 main 为父提交，在隔离的 Git 仓库中一次推送。开发分支和旧历史留在本机。
3. 发布后会自动从 GitHub 回读核验。如果推送结果不确定，先点「核验上次更新」或输入 `/github 核验`，验证上一个包的所有文件。全部一致才更新对应文件的基准。遇到网络超时先核对远端提交，避免重复发布。

输入 `/github 咨询 怎么审查 PR` 时，当前模型会依据 Hermes 官方 github Skill 解释流程，沿用普通聊天的上下文策略。咨询不会运行终端。普通检查、打包和核验走专用接口，不会向模型发送源码或对话。面板不具备 GitHub 写权限。

## 性能与存储

预览始终重新检查本机内容，远端版本可复用 60 秒，命中时界面显示快照年龄。需要实时状态时在 Codex 要求强制刷新。打包、推送前和核验时必须联网。首次建立缓存或公开分支变化时通过 Git 获取对象，版本相同时只查询分支指向。不同目录的文件共用一次推送。审核、测试和网络等待仍会耗时。

配置、独立 Git 仓库及更新包仅保存在当前 Windows 用户的 %LOCALAPPDATA% 下 Personal-Assistant/github-sync 目录。更新包是本机明文文件，不要上传整个目录。安装和首次配对参见[同步 Skill](../skills/github-safe-sync/SKILL.md)及其[配置说明](../skills/github-safe-sync/references/setup.md)。
