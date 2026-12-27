# 配置已公开项目

当前实现面向 Windows、Python 3.10+、Git、公开 GitHub 仓库的 main 分支。需要一对已确认对应的本机提交和公开提交。初始化只执行一次，在本机私密目录保存项目路径、仓库、文件名与版本标识。没有对应基准时先审核已公开目录，不要以不相关版本初始化。

在项目根目录用 Python 运行本 Skill 的 `scripts/sync.py init --repo OWNER/REPO --local-base LOCAL_SHA --public-base PUBLIC_SHA`，两个提交均为完整 40 位标识。远端必须仍指向指定版本。初始化后运行 check 验证。已配置的基准不会被 init 覆盖。

目录范围见 scripts/policy.py。未跟踪文件只统计数量。远端有独立内容的文件不自动覆盖。扫描和校验通过匿名 Git 读取，不会使用模型或 GitHub 写入凭据。

首次发布前，在本机用 `git credential-manager github login --browser` 登录有写权限的 GitHub 账号。仅 publish 调用 Git Credential Manager 使用已有登录。不要把账号口令或令牌写进配置。普通同步不需要 gh，也不需要给开发仓库添加远端。

项目私密目录中的 public.git 保存公开分支的 Git 对象及本地待推送提交。remote.json 记录最近一次成功读取的版本和时间。check 最多复用 60 秒的远端状态，check --refresh 可立即联网。生成包、预检、发布和核验强制查询远端，网络失败时停止。
