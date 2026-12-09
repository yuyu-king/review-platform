# 架构与契约

## 分层

```text
Web workbench / local HTTP API
               |
            Platform
               |
 ChangeService DatasetEngine ReviewEngine EvaluationEngine
               |
 Store / RepositoryStore / Provider adapters
```

使用模块化单体与 SQLite，后台线程池并发上限为 2。前端是原生 ES Modules，不依赖 CDN、构建系统或框架。后续可沿现有 Engine 接口拆分 Worker 与服务。

## 所有权

| 对象 | 归属 | 可变性 |
|---|---|---|
| ChangeSpec / 源码快照 | ChangeService / RepositoryStore | 不可覆盖 |
| Sample / 当前候选列表 | Dataset | 可编辑，带乐观修订检查 |
| AnnotationRevision | Dataset | 追加，不可覆盖 |
| DatasetVersion | Dataset | 不可覆盖 |
| Reviewer 接入（兼容存储名 ReviewerVersion） | Review | 原位修改；删除后隐藏，历史任务保留配置快照 |
| ReviewRun | Review | 运行状态更新；产物与版本关联 |
| Experiment | Evaluation | 配置固定，进度和运行引用更新 |
| EvaluationRun | Evaluation | 不可覆盖，人工裁决和重新评分创建新记录 |

数据库用带 kind/id 主键的 JSON 对象表保存首版契约；对创建时间建立索引，采用 WAL 和短事务，连接显式关闭。写入有进程内互斥锁。首版只允许一个本地服务实例写入一个数据目录，不用于多节点部署。

## ChangeSpec

保留仓库身份、请求 base、head、comparison_mode、实际 diff base、diff_hash、变更文件列表与两个源码快照的 hash。

`ChangeService.import_change(payload)` 导入固定快照并持久化 ChangeSpec。独立导入只生成 ChangeSpec，可以把返回的 `id` 作为 `change_id` 提交给 `POST /api/runs`，用途默认为 `standalone`。需要制作数据集时，通过 `DatasetEngine.create_sample(change_id)` 创建草稿样本。同一 Change 已有样本时，该方法返回原样本并保留已有标注。

- direct：比较 base 与 head 的树。
- merge_base：先解析 base/head 的共同祖先，作为实际 diff base。
- 提交引用在导入时固定为完整 SHA。
- 源路径只用于导入；运行从快照恢复。
- 普通文件逐 blob 保存；不执行仓库脚本、不跟随符号链接，不使用 export-ignore 过滤。

## Finding

每条 Finding 是一个独立问题，含 path、side、start/end_line、title、description、category、severity、context_level、evidence。side 明确表示 base/head，不依赖会漂移的工作区行号。所有坐标都通过快照验证。原始输出和标准化结果分开保存。

## 三条执行流程

### 制作数据集

导入 ChangeSpec → 创建草稿 Sample → ReviewRun(purpose=annotation) → pending Candidate → 人工 AnnotationRevision → 标记审核范围 → DatasetVersion。

AI 输出不直接变为参考答案。人工能够新增问题。驳回和存疑记录继续保留。

### 执行 Review

ReviewRequest 引用 ChangeSpec、模型接入、用途与时间预算，创建时保存 Reviewer 配置快照。运行期间修改接入不会改变任务配置。每次运行有独立目录、截止时间、取消事件、原始输出与工具 trace。

运行状态为 queued → running → succeeded / failed / timed_out / cancelled。服务重启时把遗留 queued/running 标记 interrupted，重试创建新的 ReviewRun。

API 使用固定快照的只读工具；CLI 使用独立输入目录和原生权限配置。平台不会传入标签，但 CLI 的宿主机文件访问仍依赖 CLI 与 OS 的限制，详见 README。

### 执行评测

Experiment 固定 DatasetVersion 与模型接入列表、重复次数和 Judge 选择，生成运行矩阵。实验执行期间引用的接入暂不可修改或删除。成功的 ReviewRun 才产生 EvaluationRun，执行错误单独记录。

匹配使用一对一规则。人工裁决产生 parent_evaluation_id 修订链；修改 Judge 生成另一份评分，原始 ReviewRun 不变。新发现回流只生成 pending Candidate，不改旧 DatasetVersion。

## 本地 HTTP API

所有返回值为 `{"data": ...}`，错误为 `{"error": ...}`。写请求需 application/json 与从 GET /api/session 获取的 X-ReviewLab-Token。服务校验 Host / Origin，不提供跨域许可。

| 方法 | 路径 | 用途 |
|---|---|---|
| GET | /api/state | 工作空间状态 |
| POST | /api/repositories/commits | 只读识别仓库与分页提交列表 |
| POST | /api/changes | 导入本地变更，返回 ChangeSpec |
| POST | /api/samples | 导入本地变更并创建草稿样本，返回 Sample |
| POST | /api/samples/:id/annotations | 人工标注修订 |
| POST | /api/samples/:id/reviewed | 记录审核范围 |
| POST | /api/samples/:id/proposals | 评测新发现回流 |
| GET | /api/changes/:id/files | 快照文件列表 |
| GET | /api/changes/:id/file | 读取快照源码 |
| POST | /api/datasets | 发布冻结版本 |
| GET | /api/datasets/:id/export | 导出清单 |
| POST | /api/reviewers | 新建模型接入 |
| POST | /api/reviewers/:id/update | 原位修改接入 |
| POST | /api/reviewers/:id/delete | 删除接入，保留历史记录 |
| POST | /api/runs | 创建异步 ReviewRun |
| POST | /api/runs/:id/cancel | 请求取消 |
| POST | /api/runs/:id/retry | 创建重试运行 |
| GET | /api/runs/:id/artifacts | 原始输出与 trace |
| POST | /api/evaluations | 对已有 ReviewRun 评分 |
| POST | /api/evaluations/:id/adjudicate | 创建人工裁决修订 |
| POST | /api/experiments | 创建批量实验 |
| POST | /api/experiments/:id/cancel | 请求取消实验 |
| GET | /api/experiments/:id/report | 最新评分修订报告 |

`POST /api/changes` 和 `POST /api/samples` 都接收 `repository_path`、`base_commit`、`head_commit`，以及可选的 `comparison_mode`（默认 `direct`）和 `title`。成功返回 HTTP 201。

## 凭据与网络

配置只记录环境变量名称，不写密钥。启动时从进程环境和新项目 .env.local 读取值。兼容 API 不跟随 HTTP 重定向，避免转发认证到其他地址；不记录错误响应正文。对运行产物中的已知环境密钥值做脱敏。

API 单次连接最多等待 60 秒，整体受 Reviewer 时间预算限制。取消 API 运行可能等待当前网络请求返回；CLI 取消终止子进程树并回收。语义 Judge 评分目前是同步请求，取消实验也可能等待当前 Judge 请求完成。
