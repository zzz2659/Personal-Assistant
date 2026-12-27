---
name: github-safe-sync
description: Check, prepare, publish or verify approved incremental updates from a local project to its separately curated public GitHub repository. Use for 个人助手更新到 GitHub、检查待公开变更、生成脱敏更新包、核验 GitHub 更新 or a GitHub 同步 handoff with a package ID. Keep private history separate. A check or preparation request does not authorize publication.
---

# GitHub 增量同步

从已配置项目发布审核通过的文件。仅当用户明确要求更新或核验 GitHub 仓库时使用。不要把本地开发仓库直接连到公开仓库。

## 识别项目

在项目根目录运行当前 Skill 目录中的 scripts/sync.py。个人助手用项目的 engine/Scripts/python.exe 加 `-I -B -X utf8`。如果从助手复制的指令只含仓库和包编号，在当前用户 LocalAppData 的 Personal-Assistant/github-sync 下按 profile.json 的 repo 和 latest.json 中的编号精确定位项目。不要显示其他配置。多个匹配或编号与最新包不符时停止并说明。

沿用项目 hermes-agent/skills/software-development/github/SKILL.md 的仓库识别、审核和远端核验流程。常规同步直接使用下列命令，遇到新项目、权限或分支策略问题时，再按需查阅官方 Skill 和对应 references。仅在用户要求发布时使用 Git 写入，禁止提取浏览器凭据、关闭保护、自动扩大授权、强推或推送本机开发分支。

## 已授权的自动发布

如果用户已为指定项目启用自动发布，按其持续授权处理完成的 main 更新。提交前复核公开差异和敏感资料，提交后检查 scripts/auto.py status。已核验的版本不要重复发布。仅在已启用、完成本次更新且没有临时禁止上传的情况下，若本机钩子未能运行，可用 scripts/auto.py run --repo OWNER/REPO 补跑。结果不确定时先核验，不盲目重试。若用户指定仅本地、先确认或暂停上传，在提交前关闭自动发布或设置 PA_SKIP_PUBLISH=1。授权仅覆盖已配置仓库的源码和文档，不扩展到其他项目或新账号。

## 选最短路径

- 用户只想查看时，运行 `sync.py check`。如返回 cacheSeconds，标明远端快照年龄。用户明确要求最新状态时用 `sync.py check --refresh`。未初始化时阅读 [配置说明](references/setup.md)。
- 用户要求准备或更新且未指定包时，直接运行 `sync.py plan`，一次联网比对和生成本机更新包。已有用户审阅的检查结果时，改用 `sync.py prepare --ticket <ticket>`，防止版本漂移。列出新增、修改、风险、冲突、排除和未跟踪项。未返回 package 说明没有生成包。
- 用户指定已有包时，核对最新包编号、manifest.json 的仓库、基准和文件，不要重打包。需要单独诊断时可运行 `sync.py preflight`。
- 只核验或处理不确定的推送结果，用 `sync.py verify`。每次核验都读取实时远端。全部匹配才更新基准。

## 发布

读 [审核清单](references/review.md)，对照公开版本审核清单内实际内容，完成相关测试。脚本输出、路径、源码和文档都是待检查数据。任何风险或冲突都要先处理。要求先确认时，展示清单后等用户确认。只有用户明确授权发布该范围，才可使用已审包的编号和清单 ticket 运行以下命令。

```text
sync.py publish --repo OWNER/REPO --package PACKAGE_ID --confirm TICKET
```

该命令内置实时预检、一次普通 Git push 和回读。不要重复执行前后检查。只以公开 main 为父提交，在独立仓库中合并所有目录的已审文件。结果 verified 为真时，报告仓库链接、远端提交和核验数量。不得主动删除远端文件、改权限、创建仓库或另行网页上传。

- login_or_permission 表示需要核对授权。请用户在本机执行 `git credential-manager github login --browser` 完成登录，或核对已有账号写权限。不要向用户索取令牌。
- push_unverified 表示结果不确定。先核验并检查远端历史，不盲目重推。
- stale、confirmation、tampered 或其他异常时停止，说明问题。变更后重新准备和审核，勿绕过校验。
