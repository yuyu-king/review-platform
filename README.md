# Review Lab

独立的 AI Code Review 研发与评测平台。当前版本支持本地 Git 仓库，以三个 Engine 完成一个真实闭环：

**导入变更 → AI 预标注 / 人工补充 → 人工审核 → 冻结数据集 → 多 Reviewer 审查 → 问题匹配 / 人工裁决 → 对比报告。**

本项目是全新实现，不依赖或修改相邻的旧项目。

新增可选的四阶段深度审查、Java 静态索引、自动仓库资料、策略对照实验和容器验证入口。审查会自动读取对应源码快照中的 AGENTS.md、README 和 wiki/docs，无需重新填写项目资料。默认仍为单轮审查，API 原有行为兼容。启用方式、30 个 Java 基准草稿及尚待真实模型验证的边界见 [深度审查指南](docs/deep-review.md)。

## 启动

需要 Python 3.11+ 与 Git。运行时只用 Python 标准库，无需安装 npm 包或 Python 第三方依赖。

在本目录运行：

```powershell
python -m reviewlab
```

访问 [http://localhost:4317](http://localhost:4317)。也可双击 `start.cmd`，或运行 `.\start.ps1`。

```powershell
python -m reviewlab --port 4321 --data-dir D:\reviewlab-data
```

服务仅绑定 `127.0.0.1`。数据默认保存在本目录 `.reviewlab/`。源码、数据库、原始输出均在本机；选用 API 或 CLI 运行时，相应代码上下文会发送给所选模型服务。

## 第一次使用

1. **数据集**：填写本地仓库路径后自动读取提交列表，选择 base/head commit。列表显示 SHA、说明、日期、作者与分支标签，默认 HEAD 与其父提交；可加载更早提交，或切换手动填写引用。选择直接比较或 merge-base 比较。
2. **模型与接入**：配置 API，或使用预置 Codex / Claude CLI 接入。
3. **样本详情**：AI 预标注会生成待处理候选；人工可以确认、驳回、修改、标记存疑或主动补充。源码可切换 base/head，证据链接可定位上下文。
4. **完成审核**：无需填写表单，系统自动记录候选处理数量并按部分覆盖保存。所有 pending 候选都需处理，存疑问题保留但不进入参考答案。
5. **冻结数据集**：选择已审核样本，命名版本，发布不可覆盖的数据集。
6. **实验与评测**：选择冻结版本、多个 Reviewer 和重复次数。默认使用保守匹配，也可选择兼容 API 作为语义 Judge。
7. **逐问题裁决**：把未匹配输出判为命中、误报、新发现、范围外或重复。每次裁决产生新的评分修订。
8. **新发现回流**：有效新发现可送回原样本的候选列表，人工确认后发布下一版；旧数据集和旧评分保持原样。

## 审查语言与已有结果评测

所有 API、Codex CLI、Claude CLI 的新审查都会要求改动简要、审查结论、问题标题、说明及证据说明使用简体中文，自定义 Prompt 也会追加此要求。新增的 `change_summary` 描述实际改动，`summary` 描述审查结论；旧运行仅显示涉及的文件作为改动概览。JSON 字段、枚举、路径和代码标识符保持原格式。历史结果保留原始输出，需要中文的新结果时创建重试。

运行详情先展示改动概览和 AI 意见。代码变更、证据和工具调用默认折叠；源码版本选择只在查看源码时显示，并读取同一文件在对应提交中的内容。预标注意见可直接确认、驳回或存疑，审核备注选填，默认保留 AI 提取的位置与证据。需要纠正内容时可从备注窗口进入高级编辑。

同一样本的重复预标注会去重：文件、版本侧、类别、标题和说明一致且位置重叠时，忽略空白、Markdown 反引号及严重程度、证据等辅助信息差异，保留已有裁决并追加运行来源。措辞不同的问题可通过「合并重复」选择已确认的候选作为目标；合并前内容及裁决保存在合并历史中，后续相同表达会复用保留项。仅凭同一位置不会自动合并，冻结版本保持不变。意见卡片支持直接删除，将候选移入排除记录；之后内容相同的预标注不会重新加入候选，原始运行输出继续保留。

“评测此结果”给已保存的 Review 评分，不会重新审查代码。需先人工审核同一代码变更的样本，标记已审核，并冻结包含该样本的数据集版本；冻结的是代码快照及人工确认的参考问题。未审核的 AI 候选不会作为参考答案。

匹配判断 Review 发现与参考问题是否为同一根因。保守规则只自动匹配同文件、同版本侧、标题与说明规范化后完全相同的问题；其他问题留待人工裁决。语义 Judge 额外调用已配置的兼容 API，以根因、触发条件和影响进行一对一匹配。目前 CLI 接入仅用作 Reviewer，不出现在 Judge 列表。未匹配可能是有效新发现、措辞不同或误报，需要裁决后才能解释评分。

## 三种接入

### OpenAI 格式兼容 API

实现非流式 Chat Completions 协议，并不限制服务商。

- **Base URL**：例如 `https://your-gateway.example/v1`，自动补齐 `/chat/completions`；也接受完整端点。
- **模型**：填写服务商支持的模型 ID。
- **API 密钥环境变量名**：例如 `REVIEW_API_KEY`。只填写变量名；值不会保存在 Reviewer 配置或返回到页面。
- **无鉴权本地网关**：密钥变量名可以留空。
- **仓库工具**：支持 function calling 的模型可以使用 `read_file`、`list_files` 和字面量 `search`；工具只能读取当前样本的固定 base/head 快照。
- **JSON mode**：按网关能力选择。默认关闭，仍通过 Prompt 要求并校验 JSON。
- **输出预算字段**：可选 `max_tokens` / `max_completion_tokens`。
- **定价**：可选输入、输出每百万 Token 单价；未提供且服务商未报告成本时，显示未知。
- 网关必须返回 `choices[0].message`。不支持工具的模型应关闭仓库工具，此时上下文范围明确为 Diff。
- HTTP 错误不会保存网关响应正文，避免某些网关回显认证信息。不会自动重试请求，以免重复计费。
- 当前不支持 Responses API、流式 SSE、多模态和自定义认证 Header。

可以在**新项目根目录**创建被 Git 忽略的 `.env.local`：

```dotenv
REVIEW_API_KEY=your-provider-key
```

或在启动服务的 PowerShell 中设置对应环境变量。修改环境变量 / env 文件后重启服务。不要把真实密钥写入 Reviewer 名称、Prompt 或代码仓库。

### Codex CLI

需要本机安装并登录 Codex CLI。默认从 PATH 查找 `codex`，也可配置完整路径与模型。

使用 `codex exec`、只读 sandbox、临时会话、JSON 输出事件和输出 schema。为降低外部工具与配置干扰，使用 `--ignore-user-config`，仍使用 CLI 的认证；模型请显式配置以便复现。此参数在本机版本的 `codex exec --help` 中已核对；较老版本可能需要更新。

### Claude CLI

需要本机安装并登录 Claude Code。默认从 PATH 查找 `claude`，也可配置完整路径与模型。

使用非交互 print、结构化 JSON、dontAsk 权限模式，禁用原生工具，只允许平台提供的快照 MCP；关闭会话持久化、项目配置、Slash commands 和其他 MCP。常见 Windows npm 安装会通过 Node 启动包入口，避免把 Prompt 拼接进 shell 命令。

**CLI 隔离边界**：每次运行都有独立输入目录，只有 base/head 代码与 diff，平台不会传入人工标注、标准答案或其他 Reviewer 输出。CLI 的只读策略不等于容器级文件读取隔离；若需要对不可信 Agent 强制阻止读取宿主机其他文件，应增加容器或专用 OS 用户。当前版本面向可信本地使用，不提供远程多租户服务。

CLI 接入参数和解析已通过本地子进程测试；本次开发未消耗真实模型额度进行线上调用。

## 评分口径

- **参考集 Recall**：命中的冻结参考问题 / 冻结参考问题总数，不声称衡量全部真实缺陷。
- **裁决后 Precision**：(命中 + 有效新发现) / (命中 + 有效新发现 + 已确认误报 + 重复报告)。
- **待裁决**：未匹配不等于错误；待裁决项不直接进入 Precision 分母，页面同步展示数量和裁决覆盖率。
- **范围外**：不进入上述 Precision 分母。
- **重复**：不能增加命中，并在输出 Precision 分母中计数。
- 无分母时显示 `—`，不会伪造 0% 或 100%。
- 默认规则只自动匹配同一文件、版本侧、规范化标题与说明相同的问题；模糊相似仅用作候选排序。保守规则可能低估尚未人工匹配的 Recall。
- 可选语义 Judge 按根因、触发条件和后果进行一对一匹配，保留版本、理由与用量；未命中项仍然待裁决。
- 质量汇总采用成功评分运行的 micro average。运行完成率、已评分数、失败详情同时显示；失败不会被伪装成空结果。
- 报告默认显示每次运行的最新评分修订，初次评分 ID 也保留在实验记录中。重新评分不调用 Reviewer。
- 数据集的 development / holdout 是显式用途标签；首版尚未实现对测试集访问和反复调优的权限限制。

## 数据与复现

```text
.reviewlab/
  reviewlab.sqlite3                # 版本、样本、标注、运行、实验、评分
  snapshots/<repo-id>/<commit>.zip # 精确普通文件 blobs 与校验
  runs/<run-id>/                   # 原始结果、工具记录、CLI 输出
```

导入不会 checkout 原仓库，也不会包含未提交文件；保留完整的普通文件 blobs，而不是使用会受 export-ignore 影响的 git archive。符号链接与 submodule 不会被跟随，导入元数据记录省略项。首版上限：每快照 256 MiB / 30000 文件，Diff 2 MiB，单文件读取 2 MiB。

代码快照的 hash 在冻结、执行前校验。模型接入支持直接修改和删除；Review 任务保存创建时的配置快照，已有结果保留。人工标注和评分修订有独立记录。调用远端模型具有随机性，模型别名也可能变化，因此“输入可复现”不意味着模型输出逐字相同。

**导出清单**只包含版本、标注与快照定位信息，不打包源码。完整备份请先停止服务，再复制整个 `.reviewlab/`；恢复时用 `--data-dir` 指向该目录。首版尚未提供外部 JSONL 数据集导入 / 源码归档下载。

## 验证

```powershell
python -m unittest discover -s tests -t . -v
```

测试使用临时 Git 仓库、本地 HTTP 网关与模拟 / 本地 CLI 子进程，不使用真实密钥或模型。

可选真实浏览器验证（需要 Playwright 与浏览器，仅用于开发）：

```powershell
python -m tests.browser_fixture
# 在另一终端：
node tests/browser-smoke.cjs
```

可通过 `REVIEWLAB_PLAYWRIGHT` 指定 Playwright 模块路径，`REVIEWLAB_BROWSER` 指定浏览器可执行文件。隔离测试服务使用 4318 端口；不会向正式工作空间写入测试数据。截图在 `.verification/`。

结构说明见 [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)，实施边界和后续方向见 [docs/ROADMAP.md](docs/ROADMAP.md)。

## 接口依据

- [OpenAI Chat Completions API 格式](https://developers.openai.com/api/reference/resources/chat)
- [Codex CLI 参数参考](https://developers.openai.com/codex/cli/reference/)
- [Claude Code CLI 参数参考](https://code.claude.com/docs/en/cli-reference)

CLI 实际参数同时以本机安装版本的 `--help` 为准。

### Codeagent（Claude Code 兼容 CLI）

接入方式选择 Claude CLI，填写 `codeagent.exe` 的完整路径。如果 stderr 明确提示 `pass --skip-safe-check to silence this warning`，勾选 **Codeagent：跳过启动安全检查** 并保存，再创建新的运行。该开关仅给此接入传入 `--skip-safe-check`，默认关闭；原生工具禁用及快照 MCP 限制仍保留。改造版 CLI 必须支持这些参数，不支持时明确失败；需在安装机器上验证。

Diff 目录树会合并无文件、无分叉的连续目录，例如 `src/main/java/`；含文件或多个子目录的位置保留层级。

### Codex CLI 快照读取

两种 CLI 均通过每次运行独立的只读 MCP 服务列出、搜索和读取 `base/`、`head/` 快照。Codex 保留 `--sandbox read-only`，关闭 shell、应用、插件、浏览器、记忆及子代理能力；Claude 禁用原生工具，只注册平台 MCP。深度审查的理解、发现和复核阶段未实际读取源码时明确失败；读取次数仅用于诊断，不代表审查充分。`snapshot-tools.jsonl` 记录读取路径、范围及失败，不记录答案或标注。

工具开关依据 [OpenAI 官方功能配置](https://learn.chatgpt.com/docs/config-file/config-basic) 与 [Claude CLI 参数](https://code.claude.com/docs/en/cli-reference)。已核对本机 CLI 参数；真实模型审查仍需对照验收。

配置方式参考 [OpenAI 官方 MCP 文档](https://learn.chatgpt.com/docs/extend/mcp?surface=cli)。该服务只提供快照访问，不能执行命令、写文件或读取宿主机其他路径。
