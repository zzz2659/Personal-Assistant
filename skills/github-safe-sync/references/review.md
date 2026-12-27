# 发布前审核

本流程改编自 [agent-github-safe-publish](https://github.com/AIALRA-0/agent-github-safe-publish) 的变更审核与远端回读流程，采用 [ruyi-github-safe-publish](https://github.com/zwyin/ruyi-skills/tree/main/skills/ruyi-github-safe-publish) 的规则扫描与语义检查分层思路。许可见 [NOTICE.txt](NOTICE.txt)。本地脚本独立实现，不安装外部插件，不运行上游历史清理指令。

- 先核对目标仓库、main、远端基准、本次允许写入的文件和终止条件。远端已存在相同内容时直接核验，避免重复提交。
- 将包内文件和同一路径的公开版本逐一比较。新增文件通读全文，更新文件审核最终内容与差异。检查绝对路径、密钥、邮箱、真实姓名、研究材料、简历、聊天记录、日志、私有地址、截图、外链和含敏感信息的测试样本。按改动选择测试。纯文档变更检查链接和格式。个人助手代码变更使用项目解释器运行 scripts/test_p0.py。网页变更还应运行 tests/web_smoke.py。相同代码版本的有效测试结果可复用。
- 扫描器只处理常见模式。命中风险时只显示类别和行号。修复后重新生成，不直接编辑已审包。确需脱敏重写的文档单独审阅公开版与本机版，禁止直接覆盖公开特有版本。
- 检查远端基准到最新提交的变动范围。只允许清单内预期路径和内容。可在配置目录的 public.git 中用 git show <清单基准>:<路径> 读取已缓存的公开文件。遇到额外提交或权限问题停止并报告。不得把当前授权用于创建 Issue、PR、Release、标签或改写历史。
