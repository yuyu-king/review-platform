# 验证记录

日期：2026-10-09。

## 最终结果

- **28 项 Python 集成 / 回归测试通过**，开启 ResourceWarning 作为错误。
- **真实浏览器操作测试通过**：导入代码变更 → 人工新增标注 → 完成审核 → 冻结数据集 → 配置兼容 API → Review → 评分 → 人工裁决修订 → 重复实验 → 源码浏览。
- 桌面 1440×1000 与窄屏 390×844 已截图检查，窄屏无页面水平溢出。
- 浏览器测试未观察到 JavaScript runtime 错误。
- Python 与各前端 JavaScript 文件已通过语法检查。
- 正式本地预览与测试数据目录分开，测试没有写入正式工作空间。

## 重点断言

- 导入不会 checkout 或修改原仓库，未提交改动不进入快照。
- Git export-ignore 不会丢失所需仓库源码。
- 原仓库移动后仍可读取快照。
- direct 与 merge-base 保存不同的实际比较起点。
- 路径越界、非法行号与快照校验不一致被拒绝。
- API Reviewer 请求不包含已人工标注的哨兵内容。
- 已知环境密钥值不会进入模型结果的持久化摘要。
- AI 预标注仅生成 pending 候选。
- 冻结版本不随样本后续标注修改而变化。
- 重复输出不能增加 Recall，一条参考问题最多匹配一次。
- 未匹配输出保持 unresolved，不直接算作误报。
- 裁决与重新评分保留旧评分；重新评分不再调用 Reviewer。
- 有效新发现回流为 pending 候选，旧版本保持原样。
- 空 findings 是成功结果；非法 JSON 是失败结果并保留原文。
- CLI 本地测试子进程可解析结构化输出，超时会回收子进程。
- 兼容 API 的 HTTP 路径、Bearer 环境凭据、tool calling 与用量累计正确。
- 多 Reviewer / 重复实验生成正确运行数量和报告。
- 本地 HTTP 的会话令牌、Host / Origin 检查有效。

## 证据

原始测试日志：`.verification/backend-tests.log`。

浏览器截图：

- `.verification/experiment-desktop.png`
- `.verification/annotation-desktop.png`
- `.verification/annotation-mobile.png`

这些证据保留在本地，但被 Git 忽略，避免提交临时测试仓库和数据库。

## 验证边界

API 测试连接本地确定性模拟网关；CLI 测试使用本地子进程，真实 CLI 只读取了 --help。未调用真实 Codex / Claude 模型或付费 API，未创建或写入真实密钥。实际账号认证、供应商模型能力和计费仍需在用户配置后联调。

## 提交选择功能补充验证

- 新增 6 项测试通过：提交元数据、默认 HEAD/父提交、分页、Detached HEAD、空仓库、非法路径与参数、HTTP 提交识别接口。
- 浏览器完整流程再次通过，增加了无效路径提示、自动识别默认选择、手动输入与下拉选择互切，以及从选择器导入真实变更。
- 窗口截图：`.verification/import-commit-picker.png`。

## 文件粒度 Diff 补充验证

- `node --test tests/diff-view.test.mjs`：3 项通过，覆盖多文件分组、含空格和 Unicode 路径、重命名、删除、二进制提示、空差异与 HTML 转义。
- 浏览器完整流程通过，新增目录层级、文件切换与差异隔离、重命名及二进制提示检查；1440px 桌面与 390px 手机布局无横向溢出。
- 截图：`.verification/diff-desktop.png`、`.verification/diff-mobile.png`。

## 模型接入管理补充验证

- 浏览器完整流程通过：直接修改名称和模型、记录 ID 和卡片数量不变、删除后刷新仍不可见、已删除接入不能被新任务选择、历史 Review 记录保留。
- `python -m unittest tests.test_platform tests.test_commits -q`：38 项通过，覆盖配置校验、任务配置快照、旧任务兼容和实验执行期间配置保护。

## 目录合并与 Codeagent 参数补充验证

- `node --test tests/diff-view.test.mjs`：4 项通过，新增连续单分支目录合并、目录分叉及目录内文件边界检查。
- `python -m unittest tests.test_codeagent tests.test_platform.ExecutionTests -q`：12 项通过。Codeagent 用例使用本地 CLI 替身，缺少参数时报告 `pass --skip-safe-check to silence this warning`，启用开关后启动成功；标准 Claude/Codex 默认不传该参数。
- 真实 Codeagent 安装在另一台机器，本地模拟测试不代表该改造版完整兼容性已验证。

## Codex CLI 快照访问修复

- 修复前回归测试证实：源码读取被策略拒绝但输出空结果时，原适配器仍返回成功。
- 新增只读快照 MCP 服务与路径约束，协议、分页、准确行号、搜索、越界及二进制拒绝均通过验证；CLI 继续使用只读沙箱。
- 真实 Codex CLI 重跑同一份变更：`run_047996e2a5cc439e` 成功，5 次快照工具调用、3 次源码读取、1 条待人工核验的发现。模型连接经历超时重试后恢复，未修改模型配置。
- 旧记录不覆盖；原 `run_ac7f575e19cc4347` 的受阻声明在界面显著提示。后续同类受阻空结果标为失败。
- `python -m unittest tests.test_platform tests.test_commits tests.test_snapshot_mcp tests.test_codeagent -q`：45 项通过。浏览器验证了旧受阻警告与新源码读取证据显示。
