# 深度审查实施与验证指南

本轮实现将审查策略与模型接入分开。默认仍为 `baseline-v1`；新增策略为可选项，尚未以真实模型和人工裁决证明效果提升。

## 已接通的使用路径

1. 在样本页创建审查，选择现有 CLI 接入及“深度审查 · 独立复核”。自动读取仓库内 AGENTS.md、README 与 wiki/docs 资料。省略策略时继续使用旧单轮流程。API 接入选择深度策略会在入队前报错。
2. 平台以四个独立 CLI 会话执行理解、发现、复核、合并，分别使用独立工作目录和 Schema。默认阶段预算为 120 / 600 / 360 / 120 秒，总计 20 分钟。创建 Review 或 AI 预标注时，可展开“时间预算（选填）”设置 1–120 分钟；各阶段按总预算同比例缩减或延长，例如 40 分钟约为 4 / 20 / 12 / 4 分钟。启动、快照准备和索引时间也计入总预算，实际阶段预算以运行记录为准。
3. 运行详情默认展示改动概览、最终意见与覆盖提示。展开“审查阶段与候选记录”查看任务清单、各阶段输出、证据不足和被反驳的候选；日志和产物继续按需展开。
4. 在实验页选择同一模型接入、冻结数据集、单轮和深度策略，默认各重复 3 次、统一预算 1200 秒。报告保存实际配置，展示按样本和重复序号配对的新增命中、丢失命中、严重漏报、人工确认误报数变化、疑似复核误杀与耗时差异。
5. 对未命中的参考问题，可在评分详情记录漏报归因，形成新修订。工具调用次数本身不是归因依据。疑似复核误杀使用保守匹配提出提示，仍需人工核实。

阶段失败或超时保留已完成产物和已报告用量，运行不会显示为通过。失败调用未返回的用量和费用不能补算。仅有源码证据的最终意见标记 `source_supported`，不声称执行了测试。位置校验与独立复核仍不能数学上保证候选正确，必须通过参考集和人工裁决验证。

总预算和阶段预算分别约束运行。例如“理解变更”默认只有 120 秒，可能在总预算 20 分钟用完前停止。超时错误会显示具体阶段、该阶段预算及已识别的模型连接超时。Windows 上，CLI 优先使用进程中的代理变量；未设置时继承用户明确启用的 Windows 系统 HTTP/HTTPS 代理，localhost 快照工具仍直连。不自动修改系统代理设置。

Codex 的 Code Mode host 是工具运行所需组件，保持启用；命令执行等权限由独立开关限制。旧版本将该组件禁用会导致启动错误，此配置已移除。

## 双线基准草稿

准备脚本：`scripts/prepare-review-benchmark.py`。需要本地完整 Git 克隆：

```powershell
python scripts/prepare-review-benchmark.py --commons-lang <commons-lang目录> --petclinic <spring-petclinic目录>
```

默认输出 `.verification/benchmark-v1/manifest.json` 和两个独立工作仓库。脚本读取指定提交，通过 Git 对象创建明确标记的注入变更，不改上游工作目录。清单和答案位于评测侧，不写入源码快照。

- Commons Lang 基础版本：`1e455838963a99f7e76e334850c00293262f9573`。
- Spring PetClinic 基础版本：`500158f732419217507c7656904b8e6aa1bcc0d6`。
- 共 30 个草稿：每条线 10 个缺陷提案、5 个目标缺陷反向对照；20 个开发样本、10 个保留样本。同根因与其对照处于相同划分。
- Commons Lang 包含一个历史引入案例，其余为人工注入式候选。所有提案初始均为 `pending`、`not_executed`，不能直接宣称为确认缺陷。
- 反向补丁只用作特定缺陷的负对照，不能宣称整个变更无缺陷。

在“数据集”选择“导入基准草稿”，上传该清单。也可 POST `/api/benchmarks/import`。重复导入相同清单会复用已导入样本。导入不会自动确认、审核或冻结；完成实际核验后再发布开发集与保留集，冻结时禁止混用根因分组。保留集答案不得复制进项目资料或发现阶段 Prompt。

本机已生成上述清单，并在独立临时数据库验证全部 30 个案例的快照与候选位置可以导入。没有将其写入正式数据库，也没有替用户完成人工裁决。下一步的真实模型对照应从完成这些裁决开始。

## Java 结构化上下文

构建一次可选索引器，需要 Java 8+ 和 Maven：

```powershell
mvn -f java-indexer/pom.xml package
```

随后选择 `deep-java-v1`。默认读取 `java-indexer/target/reviewlab-java-indexer.jar`，也可用 `REVIEWLAB_JAVA_INDEXER` 指定 jar。Python 按源码快照 SHA256 与 jar SHA256 缓存结果；索引每侧最多 90 秒，计入审查总预算。

索引使用 JavaParser / Symbol Solver 3.26.3，仅解析源码，不执行项目构建。提供类、方法、字段、注解、声明范围、静态方法调用及继承边；两种 CLI 均通过 `snapshot_context` 查询 definitions / at_line / incoming / outgoing / tests。变更文件声明预先传入阶段上下文，其余关系按需读取。

这是初版静态上下文：相关测试来自可解析的调用关系；尚无完整字段引用图、动态分派图、反射、框架装配、配置文件和数据访问的专门语义提取。外部项目依赖不自动下载。解析失败与候选关系保持明确标记；索引缺失或构建失败时降级文本搜索并记录局限。检索空结果不能作为不存在调用方的证明。

共享快照搜索支持字面量 query、path glob、case_sensitive、offset、limit；不再只扫描前 3000 个文件。分页返回 next_offset，读取受阻和跳过文件显式列出。源码快照原有 30000 文件上限仍为显式拒绝，不会静默截断。

## 自动读取仓库项目资料

创建 Review、AI 预标注及实验时，平台自动从 Base / Head 快照发现项目资料，不需要用户填写或选择资料版本。

- 根目录和变更文件祖先目录中的 `AGENTS.md`（大小写不敏感）、`AGENTS.override.md`、`CLAUDE.md`。
- 适用目录中的 README、CONTEXT、ARCHITECTURE，以及 wiki / docs / documentation 中的文档。
- 文档里的相对 Markdown 链接，限当前源码快照内的目标。

AGENTS 约定按目录作用于代码；较近目录的约定优先。Base / Head 资料分别对应各自版本，文档变更也作为审查材料。资料用于理解需求意图和业务规则，结合源码核实，并记录可定位的证据。

每侧最多预载 16 份文档，每份开头最多 400 行 / 8000 字符，两侧各分配 24000 字符预算，总预载最多 48000 字符。入口文档引用的仓库内资料优先预载。剩余目录保留完整分页索引：CLI 使用 `snapshot_project_docs` 列出后调用 `snapshot_read`；API 使用 `list_project_docs` 后调用 `read_file`。预载不全、读取受阻明确记录，不把预载次数当作模型确实阅读或理解的证明。

运行记录保存发现策略版本、快照 Hash、资料目录、实际提供的内容及内容 Hash。“审查范围与局限”里可展开资料来源。只读取提交快照：未提交的本地资料、独立 GitHub Wiki 仓库和外部网页当前不自动加载。评测数据库、人工标注和未来修复不参与资料发现。

原项目资料对象与接口保留用于历史数据兼容；页面已移除手动发布、选择资料及实验资料选项。新审查默认使用仓库文档。

## 可选容器验证

执行验证独立排队、独立于评分。只有配置了本机已有的固定镜像 digest 且 Docker 可用才可创建任务；不会自动拉镜像或启动 Docker。

```powershell
$env:REVIEWLAB_VERIFICATION_IMAGE='your-image@sha256:<64位摘要>'
```

镜像契约：Linux、python3、固定版本 JDK；最小复现所需依赖预装在 `/opt/reviewlab/dependencies/`。已有测试模式另需固定 Maven 和完整离线依赖缓存 `/opt/reviewlab/m2`。镜像需要支持 UID 65534 执行。依赖环境由项目维护者构建后锁定 digest，不使用宿主机 Maven 缓存或凭据。

两种模式：

- `probe`：由原 CLI 生成 `ReviewLabProbe.java`，只调用实际项目源码；分别编译、执行 Base 与 Head，单独记录编译失败和观测结果。
- `existing_tests`：在工作目录副本中执行固定的 `mvn -o -B test`，读取 Surefire 报告。缺少依赖、无测试报告、编译失败标记未完成。当前不支持 Gradle 或自定义测试命令。

每次验证总预算 600 秒，最小复现生成最多 240 秒；资源为 512 MB、1 CPU、128 个进程，网络关闭、根目录只读、无权限能力、非 root 用户。快照和 runner 只读挂载，源码副本及构建产物置于有大小限制的 tmpfs。不会挂载 Docker socket、宿主凭据或其他工程。

仅 Base healthy / Head defect 记录 `observed_regression`。两侧已有同类问题或 Head 已修复时为 `inconclusive`；任一侧环境或编译失败为 `incomplete`。观测回归仍须检查测试断言及其与候选的因果关系，永不自动改为参考答案或误报。

当前机器未具备可用 Docker 验证环境，因此没有实际容器验证结果。已有 Maven 测试模式尚需在配好依赖的镜像中验收。静态分析器候选接入留待后续实现。

## 接口与兼容性

- GET `/api/state` 新增 review_strategies、project_knowledge、verifications。
- POST `/api/runs` 可选 strategy_id；默认单轮。冻结 reviewer_snapshot、strategy_snapshot，并记录自动仓库资料的策略与快照来源。knowledge_version_id 仅保留兼容。
- POST `/api/experiments` 新增 strategy_ids、统一 timeout_seconds；默认重复 3 次，自动读取各样本的仓库文档。knowledge_version_ids 仅保留兼容。
- POST `/api/project-knowledge`：name、repository_id、entries[{path_glob,content,source}]、confirmed=true。
- POST `/api/evaluations/:id/diagnose-miss`：reference_id、cause、reason，生成新评分修订。
- GET `/api/verification/availability`；POST `/api/verifications`：review_run_id、finding_id、mode；POST `/api/verifications/:id/cancel`。

保留旧 JSON 对象数据兼容，旧运行不补造阶段产物。所有写 API 继续使用既有本机 Origin 与会话令牌校验。Review 工具只有 Base/Head 快照和明确选择的项目资料，不能读取人工候选、未来修复和冻结参考答案；评测在 Review 完成后独立进行。

## 验收与默认启用

工程回归不能代替审查质量实验。先完成草稿人工核验，再固定模型、数据集和总预算重复运行三次，报告原始计数和波动。真实模型仍可能漏报、误报或在复核阶段误杀。

默认启用仍需人工确认：跨文件 Recall 比基线提高至少 10 个百分点；裁决后 Precision ≥80%，下降不超过 5 个百分点；完成率 ≥95%；中等变更 P90 ≤1200 秒；逐项解释新增严重漏报和复核误杀。30 个样本只用于验证方向，扩充独立样本复核后再切换默认。平台不会自动宣称达标或切换策略。

本轮回归入口：

```powershell
python -m unittest discover -s tests -t . -v
node --test tests/forms.test.mjs tests/diff-view.test.mjs
$env:REVIEWLAB_DEEP_FIXTURE='1'
python -m tests.browser_fixture
# 另一个终端，配置本地 Playwright 和浏览器路径后：
node tests/deep-review-smoke.cjs
```
