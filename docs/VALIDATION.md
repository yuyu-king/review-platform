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
