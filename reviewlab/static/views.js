import {renderDiff} from "./diff-view.js";
import {deepReviewDetails,reviewScopeDetails,strategyComparisons} from "./deep-review.js";
import {h, percent, time, short, find, labels, badge, button} from "./api.js";
const active = x => ["queued","running"].includes(x.status);
const b = (action,label,id="",style="secondary") => button(action,label,id ? 'data-id="'+h(id)+'"' : "",style);
const empty = (title,description,action="",label="") => '<div class="empty"><div class="empty-mark">◫</div><h3>'+h(title)+'</h3><p>'+h(description)+'</p>'+(action?b(action,label,"","primary"):"")+'</div>';
const heading = (tag,title,description,actions="") => '<div class="page-heading"><div><span class="eyebrow">'+h(tag)+'</span><h1>'+h(title)+'</h1><p>'+h(description)+'</p></div><div class="actions">'+actions+'</div></div>';
const panel = (title,meta,body) => '<section class="panel"><header class="panel-head"><h2>'+h(title)+'</h2><span class="section-meta">'+h(meta)+'</span></header>'+body+'</section>';
const table = (heads,rows) => '<div class="table-wrap"><table><thead><tr>'+heads.map(x=>'<th>'+h(x)+'</th>').join("")+'</tr></thead><tbody>'+rows+'</tbody></table></div>';
const stat = (name,value,note) => '<div class="stat"><div class="stat-label">'+h(name)+'</div><div class="stat-value">'+h(value)+'</div><div class="stat-note">'+h(note)+'</div></div>';
const titleCell = (title,note) => '<span class="cell-title">'+h(title)+'</span><span class="cell-note">'+h(note)+'</span>';
const navigateRow = (target,cells) => '<tr data-action="navigate" data-target="'+h(target)+'">'+cells.map(x=>'<td>'+x+'</td>').join("")+'</tr>';
const meta = change => '<div class="detail-meta"><span>'+h(change.repository_name)+'</span><span class="mono">'+h(change.resolved_diff_base_commit.slice(0,8))+' → '+h(change.head_commit.slice(0,8))+'</span><span>'+h(change.comparison_mode === "direct" ? "直接比较" : "Merge-base 比较")+'</span><span>'+change.changed_files.length+' 个变更文件</span></div>';

function runTable(data,runs) {
  if (!runs.length) return empty("还没有 Review 运行","选择一个代码变更和 Reviewer 开始审查。","new-run","创建 Review");
  return table(["Reviewer / 任务","代码变更","用途","状态","发现","创建时间"],runs.map(run=>{
    const reviewer=run.reviewer_snapshot||find(data,"reviewer_versions",run.reviewer_version_id);
    const change=find(data,"changes",run.change_id);
    return navigateRow("run/"+run.id,[titleCell(reviewer?.config.name||run.reviewer_version_id,short(run.id)),
      h(change?.title||run.change_id),badge(run.purpose),badge(run.status),run.status==="succeeded"?run.findings.length:"—",time(run.created_at)]);
  }).join(""));
}
export function overview(state) {
  const d=state.data;
  const refs=d.dataset_versions.reduce((n,v)=>n+v.samples.reduce((m,s)=>m+s.references.length,0),0);
  return heading("REVIEW RESEARCH PLATFORM","让每次审查，都有据可循。","从真实代码变更开始，建立可信数据集，验证 Reviewer 的每一次进步。",b("import-sample","+ 导入代码变更","","primary"))+
    '<div class="stats">'+stat("代码变更样本",d.samples.length,"已审核 "+d.samples.filter(s=>s.status==="reviewed").length+" 个")+
    stat("冻结数据集",d.dataset_versions.length,refs+" 条版本内参考问题（跨版本计数）")+
    stat("Review 运行",d.runs.length,"成功 "+d.runs.filter(r=>r.status==="succeeded").length+" 次")+
    stat("实验",d.experiments.length,d.experiments.filter(active).length+" 个正在执行")+'</div>'+
    panel("一个完整的研发闭环","THREE ENGINES · ONE WORKSPACE",'<div class="engine-flow">'+
      '<div class="engine-step"><span class="step-index">01 / DATASET ENGINE</span><h3>构建可信样本</h3><p>导入 commit 范围，用 AI 提出候选问题，再由人工审核和补充。</p><a href="#/datasets" class="button secondary">进入数据集 →</a></div>'+
      '<div class="engine-step"><span class="step-index">02 / REVIEW ENGINE</span><h3>运行不同 Reviewer</h3><p>统一代码快照，接入 CLI 和兼容 API，保留结果、证据与运行记录。</p><a href="#/reviews" class="button secondary">进入 Review →</a></div>'+
      '<div class="engine-step"><span class="step-index">03 / EVALUATION ENGINE</span><h3>衡量真实进步</h3><p>对比命中、漏检和新发现，检查成本与完成率，逐问题复核差异。</p><a href="#/experiments" class="button secondary">进入实验 →</a></div></div>')+
    panel("最近运行","LATEST ACTIVITY",runTable(d,d.runs.slice(0,6)));
}
export function datasets(state) {
  const d=state.data;
  const rows=d.samples.map(s=>{
    const c=find(d,"changes",s.change_id);
    const confirmed=s.candidates.filter(x=>x.status==="confirmed").length;
    return navigateRow("sample/"+s.id,[titleCell(s.title,(c?.repository_name||'')+(s.benchmark?' · '+(s.benchmark.split==='holdout'?'保留集':'开发集')+' · '+(s.benchmark.role==='control'?'目标缺陷对照':'缺陷草稿'):'')),'<span class="mono">'+h(c?.resolved_diff_base_commit.slice(0,8))+' → '+h(c?.head_commit.slice(0,8))+'</span>',badge(s.status),s.candidates.length+' / '+confirmed,time(s.created_at)]);
  }).join("");
  const versions=d.dataset_versions.map(v=>'<tr><td>'+titleCell(v.name,v.version)+'</td><td>'+v.samples.length+'</td><td>'+v.samples.reduce((n,s)=>n+s.references.length,0)+'</td><td>'+h(v.split==="holdout"?"保留测试集":"开发集")+'</td><td class="mono">'+h(v.content_hash.slice(0,10))+'</td><td><a class="button small" href="/api/datasets/'+h(v.id)+'/export">导出清单</a></td></tr>').join("");
  return heading("DATASET ENGINE","数据集","采集真实变更，审核候选问题，再发布可复现的冻结版本。",b("import-benchmark","导入基准草稿")+b("freeze-dataset","冻结数据集")+b("import-sample","+ 导入代码变更","","primary"))+
    panel("代码变更样本",d.samples.length+" SAMPLES",d.samples.length?table(["样本","比较范围","状态","候选 / 确认","创建时间"],rows):empty("从一项真实变更开始","输入本地 Git 仓库路径和两个 commit ID。导入会保留代码快照，不切换原仓库分支。","import-sample","导入第一个样本"))+
    panel("冻结版本","IMMUTABLE RELEASES",versions?table(["数据集 / 版本","样本","参考问题","用途","内容指纹",""],versions):empty("尚未发布数据集","完成样本审核后，将一组样本和标注冻结为一个版本。"));
}
function codePane(state,change) {
  const source=state.source;
  if(!source)return '<section class="panel code-panel">'+renderDiff(change,state.diffPath).html+'</section>';
  const content=source.content.split("\n"),side=source.side;
  const lines=content.map((line,i)=>'<div class="code-line"><span class="line-number">'+(source.start_line+i)+'</span><span class="line-text">'+h(line)+'</span></div>').join("");
  return '<section class="panel code-panel"><div class="code-toolbar">'+b("show-diff","返回变更对比",change.id,"small")+
    '<select aria-label="源码版本" id="source-side"><option value="head" '+(side==="head"?"selected":"")+'>修改后的源码 · '+h(change.head_commit.slice(0,8))+'</option><option value="base" '+(side==="base"?"selected":"")+'>修改前的源码 · '+h(change.resolved_diff_base_commit.slice(0,8))+'</option></select></div>'+
    '<div class="source-heading mono">'+h(source.path)+'</div><div class="code-view" id="code-view">'+lines+'</div>'+
    (source.start_line>1||source.start_line+content.length<=source.total_lines?'<div class="source-pagination actions">'+(source.start_line>1?b("source-prev","上一段","","small"):"")+(source.start_line+content.length<=source.total_lines?b("source-next","下一段","","small"):"")+'</div>':"")+'</section>';
}
function candidateActions(item, peers=[]) {
  return (item.source_run_ids?.length>1?'<details class="audit-note"><summary>发现于 '+item.source_run_ids.length+' 次审查</summary><div class="actions">'+item.source_run_ids.map(id=>'<a href="#/run/'+h(id)+'">'+h(short(id))+'</a>').join(" · ")+'</div></details>':"")+(item.reason?'<details class="audit-note"><summary>审核备注</summary><p>'+h(item.reason)+'</p></details>':"")+
    '<footer class="finding-foot">'+badge(item.status)+'<div class="actions decision-actions">'+
    [["confirmed","确认"],["rejected","驳回"],["uncertain","存疑"]].map(([status,label])=>'<button class="button small '+(item.status===status?'selected-decision':'')+'" data-action="set-candidate-status" data-id="'+h(item.id)+'" data-status="'+status+'" aria-pressed="'+(item.status===status)+'" '+(item.status===status?'disabled':'')+'>'+label+'</button>').join("")+
    b("edit-annotation","备注",item.id,"link")+b("delete-candidate","删除",item.id,"link")+
    (peers.some(c=>c.id!==item.id&&c.status==="confirmed"&&c.finding.path===item.finding.path&&c.finding.side===item.finding.side&&c.finding.start_line<=item.finding.end_line&&item.finding.start_line<=c.finding.end_line)?b("merge-candidates","合并重复",item.id,"link"):"")+'</div></footer>';
}
function findingCard(f,extra="",index=1) {
  return '<article class="finding-card"><div class="finding-top"><span class="finding-index">意见 '+String(index).padStart(2,"0")+'</span>'+badge(f.category)+badge(f.severity)+'</div>'+
    '<h3>'+h(f.title)+'</h3><a class="anchor" title="'+h(f.path)+'" href="#" data-action="source-anchor" data-path="'+h(f.path)+'" data-side="'+h(f.side)+'" data-line="'+f.start_line+'">'+h(f.path.split("/").pop())+':'+f.start_line+(f.end_line!==f.start_line?"–"+f.end_line:"")+' · 查看'+(f.side==="base"?'修改前':'修改后')+'源码</a>'+
    '<p>'+h(f.description)+'</p>'+(f.evidence?.length?'<details class="evidence-disclosure"><summary>查看 '+f.evidence.length+' 处代码证据</summary><ul class="evidence-list">'+f.evidence.map(e=>'<li><a title="'+h(e.path)+'" href="#" data-action="source-anchor" data-path="'+h(e.path)+'" data-side="'+h(e.side)+'" data-line="'+e.start_line+'">'+h(e.path.split("/").pop())+':'+e.start_line+'</a><span>'+h(e.reason)+'</span></li>').join("")+'</ul></details>':"")+extra+'</article>';
}
export function sample(state) {
  const s=find(state.data,"samples",state.route[1]);
  if (!s||!state.change) return empty("样本不存在","返回数据集工作区重新选择。");
  const c=state.change;
  return '<a class="back-link" href="#/datasets">← 数据集</a>'+heading("ANNOTATION WORKSPACE",s.title,"审核 AI 候选，或主动补充遗漏的问题。",b("add-annotation","+ 人工补充",s.id)+b("mark-reviewed","完成审核",s.id)+b("prelabel","AI 预标注",s.id,"primary"))+
    meta(c)+'<div class="notice" style="margin-top:18px">'+badge(s.status)+'　当前修订 '+s.revision+' · 确认 '+s.candidates.filter(c=>c.status==="confirmed").length+' 条 / 候选 '+s.candidates.length+' 条'+(s.scope_note?'　审核范围：'+h(s.scope_note):"　完成审核后可冻结为数据集。")+'</div>'+
    '<div class="split">'+codePane(state,c)+'<section><div class="section-title" style="margin-top:0"><h2>候选问题</h2><span class="section-meta">'+s.candidates.length+' FINDINGS</span></div>'+
    (s.candidates.length?s.candidates.map((item,i)=>findingCard(item.finding,candidateActions(item,s.candidates),i+1)).join(""):empty("还没有候选问题","使用 AI 预标注，或直接添加人工发现的问题。"))+'</section></div>';
}
export function reviews(state) {
  const d=state.data;
  return heading("REVIEW ENGINE","Review","选择代码变更与模型接入，记录每次执行的完整结果。",b("score-run","评测已有结果")+b("new-run","+ 创建 Review","","primary"))+
    panel("所有运行",d.runs.length+" RUNS",runTable(d,d.runs))+
    panel("评分记录","APPEND-ONLY EVALUATIONS",d.evaluations.length?table(["评分 / Reviewer","参考集 Recall","裁决后 Precision","待裁决","修订","创建时间"],d.evaluations.map(e=>navigateRow("evaluation/"+e.id,[titleCell(find(d,"reviewer_versions",e.reviewer_version_id)?.config.name||"Reviewer",short(e.id)),percent(e.metrics.recall),percent(e.metrics.precision),e.metrics.unresolved,e.parent_evaluation_id?"人工修订":e.rescored_from?"重新评分":"初次评分",time(e.created_at)])).join("")):empty("还没有评分记录","成功执行 Review 后，选择对应的冻结数据集进行评分。"));
}
export function run(state) {
  const d=state.data,r=find(d,"runs",state.route[1]);
  if (!r||!state.change) return empty("运行不存在","返回 Review 工作区重新选择。");
  const reviewer=r.reviewer_snapshot||find(d,"reviewer_versions",r.reviewer_version_id),c=state.change;
  const sample=r.purpose==="annotation"?d.samples.find(s=>s.change_id===r.change_id):null;
  const candidates=sample?.candidates.filter(item=>item.source_run_ids?.includes(r.id))||[];
  const pending=candidates.filter(item=>item.status==="pending").length;
  const actions=active(r)?b("cancel-run","取消运行",r.id):b("retry-run","重新审查",r.id)+
    (r.status==="succeeded"&&r.purpose!=="annotation"?b("score-run","评测此结果",r.id,"primary"):"");
  const artifacts=state.artifacts||{};
  const capacityFailure=r.status==="failed"&&reviewer?.config.kind==="codex_cli"&&
    (artifacts["stdout.log"]||"").split("\n").some(line=>{
      try {const event=JSON.parse(line);return (event?.type==="error"?event.message:event?.type==="turn.failed"?event.error?.message:"")?.toLowerCase().includes("selected model is at capacity");}catch{return false;}
    });
  const runError=capacityFailure?"模型服务当前容量不足，请稍后重新审查或更换模型。详细错误见运行详情中的 stdout.log。":r.error;
  const changeBrief=r.change_summary||'本次涉及 '+c.changed_files.length+' 个文件：'+c.changed_files.map(path=>path.split('/').pop()).join('、')+'。';
  const findings=sample?candidates.map((item,i)=>findingCard(item.finding,candidateActions(item,sample.candidates),i+1)).join(""):
    r.findings.map((f,i)=>findingCard(f,reviewer?.config.kind!=="openai_compatible"?'<details><summary>执行验证（可选）</summary><p>使用单独预算生成测试，并在配置好的固定容器镜像中比较 Base 与 Head；环境不可用时保持禁用。</p>'+b("verify-finding","生成最小复现并验证",f.id,"small")+b("verify-existing-tests","运行已有 Maven 测试",f.id,"small")+'</details>':"",i+1)).join("");
  return '<div class="review-workspace"><a class="back-link" href="#/reviews">← Review</a>'+
    heading("",r.purpose==="annotation"?"审核 AI 意见":"审查结果",c.repository_name+' · '+c.resolved_diff_base_commit.slice(0,8)+' → '+c.head_commit.slice(0,8)+' · '+(reviewer?.config.name||'Reviewer'),actions)+
    (runError?'<div class="notice error">'+h(runError)+'</div>':"")+
    (active(r)?'<div class="notice">正在审查，完成后自动显示结果。</div>':"")+
    '<section class="review-overview"><div class="section-title"><h2>审查概览</h2>'+badge(r.status)+'</div><h3>改动简要</h3><p>'+h(changeBrief)+'</p>'+
    (r.summary?'<h3>AI 审查结论</h3><p>'+h(r.summary)+'</p>':"")+'</section>'+
    (r.coverage_limits?.length?'<div class="notice">'+h(r.status==="succeeded"?'本次为源码审查，尚未执行测试或最小复现。覆盖说明可在下方展开查看。':'本次审查未完整完成，请查看错误提示与覆盖说明。')+'</div>':"")+
    '<details id="review-code" class="review-disclosure"><summary>查看代码变更 <span>'+c.changed_files.length+' 个文件</span></summary>'+codePane(state,c)+'</details>'+
    '<section id="run-findings" tabindex="-1"><div class="section-title"><h2>AI 意见 <span class="subtle">'+(sample?candidates.length:r.findings.length)+'</span></h2>'+
    (sample&&r.status==="succeeded"?'<span class="muted-note">'+(pending?'待审核 '+pending+' 条':'本次意见已审核')+'</span>':"")+'</div>'+
    (/snapshot file reads were blocked/i.test(r.summary||"")?'<div class="notice error">源码读取受阻，本次审查覆盖不足，请重新审查。</div>':"")+
    (findings||empty(active(r)?"正在审查代码":sample&&r.findings.length?"本次意见已从候选中排除":r.status==="succeeded"?"没有报告问题":"尚无有效结果",sample&&r.findings.length?"原始输出可在运行详情中查看。":r.status==="succeeded"?"AI 未报告有证据支持的问题。":""))+'</section>'+
    reviewScopeDetails(r,d.verifications||[])+
    deepReviewDetails(r)+
    ((d.verifications||[]).filter(v=>v.review_run_id===r.id).map(v=>'<details class="review-disclosure"><summary>执行验证 · '+h({queued:'等待执行',running:'执行中',observed_regression:'观察到前后行为回归（需核实断言）',inconclusive:'未得到明确结论',incomplete:'未完成验证',cancelled:'已取消',interrupted:'已中断'}[v.status]||v.status)+'</summary><div class="diagnostics-body">'+(active(v)?b('cancel-verification','取消验证',v.id,'small'):'')+'<p>'+h(v.error||v.note||'')+'</p><pre class="log">'+h(JSON.stringify({probe:v.probe,results:v.results},null,2))+'</pre></div></details>').join(''))+
    '<details id="run-diagnostics" class="review-disclosure"><summary>运行详情与工具调用</summary><div class="diagnostics-body"><div class="detail-meta"><span>耗时 '+h(r.duration_seconds==null?'—':r.duration_seconds+'s')+'</span><span>Token '+((r.input_tokens||0)+(r.output_tokens||0))+'</span><span>成本 '+(r.cost_usd==null?'未提供':'$'+r.cost_usd.toFixed(5))+'</span><span class="mono">'+h(r.id)+'</span></div>'+
    (r.context_access?'<p>工具调用：'+r.context_access.source_read_calls+' 次源码读取 · '+r.context_access.tool_calls+' 次只读工具调用</p>':"")+
    Object.entries(artifacts).map(([name,value])=>'<details><summary>'+h(name)+'</summary><pre class="log">'+h(value)+'</pre></details>').join("")+'</div></details></div>';
}
export function reviewers(state) {
  return heading("PROVIDERS & REVIEWERS","模型与接入","管理 API 与 CLI 接入，支持直接修改和删除。",b("project-knowledge","发布项目资料")+b("new-reviewer","+ 新增接入","","primary"))+
    '<div class="notice">支持 Codex CLI、Claude CLI 和 OpenAI Chat Completions 格式兼容 API。CLI 使用本机登录状态；API 密钥仅从服务端环境变量读取。</div>'+
    '<div class="reviewer-grid">'+state.data.reviewer_versions.filter(r=>!r.deleted_at).map(r=>{
      const c=r.config;
      return '<article class="reviewer-card"><div class="provider-mark">'+(c.kind==="codex_cli"?"C":c.kind==="claude_cli"?"A":"↗")+'</div><h3>'+h(c.name)+'</h3><span class="cell-note">'+h(labels[c.kind])+' · '+h(short(r.id))+'</span>'+
      '<dl class="reviewer-details"><dt>模型</dt><dd>'+h(c.model||"CLI 默认模型")+'</dd><dt>上下文</dt><dd>'+h(c.kind==="openai_compatible"?(c.use_tools?"Diff + 仓库工具":"Diff"):"只读源码快照")+'</dd><dt>时间预算</dt><dd>'+c.timeout_seconds+' 秒</dd><dt>配置指纹</dt><dd class="mono">'+h(r.config_hash.slice(0,10))+'</dd>'+(c.kind==="openai_compatible"?'<dt>API 地址</dt><dd>'+h(c.base_url)+'</dd><dt>密钥变量</dt><dd>'+h(c.api_key_env||"无需鉴权")+'</dd>':"")+'</dl>'+
      '<div class="reviewer-ready '+(r.availability.ready?"":"unready")+'">'+h(r.availability.detail)+'</div><div class="actions">'+b("edit-reviewer","修改",r.id,"small")+b("delete-reviewer","删除",r.id,"small")+b("run-reviewer","运行",r.id,"small")+'</div></article>';
    }).join("")+'</div>';
}
export function experiments(state) {
  const d=state.data;
  return heading("EVALUATION ENGINE","实验与评测","固定数据集版本，对比不同模型、Prompt、工具与工作流。",b("new-experiment","+ 创建实验","","primary"))+
    panel("实验列表",d.experiments.length+" EXPERIMENTS",d.experiments.length?table(["实验","数据集","Reviewer","进度","状态","创建时间"],d.experiments.map(e=>{
      const v=find(d,"dataset_versions",e.dataset_version_id);
      return navigateRow("experiment/"+e.id,[titleCell(e.name,e.comparison_type==="controlled"?"受控变量实验":"完整系统对比"),h((v?.name||"")+" / "+(v?.version||"")),e.reviewer_version_ids.length,e.completed_runs+" / "+e.total_runs,badge(e.status),time(e.created_at)]);
    }).join("")):empty("创建第一个对比实验","发布冻结数据集后，选择两个 Reviewer，在同一批代码变更上比较结果。","new-experiment","创建实验"))+
    '<div class="notice">质量指标只汇总成功评分的运行。报告同时显示完成率和评分数量；比较模型时，请在实验备注中明确固定的 Prompt、工具、上下文与预算。</div>';
}
export function experiment(state) {
  const report=state.report;
  if (!report) return empty("报告载入中","正在读取实验结果。");
  const {experiment:e,groups}=report,d=state.data;
  const v=find(d,"dataset_versions",e.dataset_version_id);
  return '<a class="back-link" href="#/experiments">← 实验与评测</a>'+heading("EXPERIMENT REPORT",e.name,(v?.name||"")+" / "+(v?.version||"")+" · "+e.repeats+" 次重复",active(e)?b("cancel-experiment","取消实验",e.id):"")+
    '<div class="notice">'+badge(e.status)+'　已处理 '+e.completed_runs+' / '+e.total_runs+' 次运行。当前展示各运行最新的评分修订；历史评分保留在 Review 工作区。'+
    '<div class="progress"><i style="width:'+(100*e.completed_runs/e.total_runs)+'%"></i></div></div>'+
    (e.control_note?'<p class="muted-note">'+h(e.control_note)+'</p>':"")+
    panel("Reviewer 对比","MICRO AVERAGE · 成功评分的运行",table(["Reviewer","参考集 Recall","裁决后 Precision","待裁决","成功 / 已创建","已评分","平均耗时","成本"],groups.map(g=>'<tr><td>'+titleCell(g.name,g.model||labels[g.kind])+'</td><td>'+percent(g.metrics.recall)+'</td><td>'+percent(g.metrics.precision)+'</td><td>'+g.metrics.unresolved+'</td><td>'+g.success_count+' / '+g.run_count+'</td><td>'+g.evaluated_count+'</td><td>'+(g.mean_duration_seconds==null?"—":g.mean_duration_seconds+"s")+'</td><td>'+(g.cost_usd==null?"—":"$"+g.cost_usd.toFixed(5))+'</td></tr>').join("")))+
    '<div class="notice warning">待裁决项不直接算作误报。裁决后 Precision 的分母为命中 + 有效新发现 + 已确认误报 + 重复报告；范围外项不计入。无可用分母时显示「—」。</div>'+
    groups.map(g=>panel(g.name+" · 样本明细",g.metrics.matched+" 命中 / "+g.metrics.reference_count+" 条版本内参考问题",g.runs.length?table(["样本 / 运行","状态","Recall","Precision","待裁决","查看"],g.runs.map(r=>{
      const ev=g.evaluations.find(x=>x.review_run_id===r.id);
      const change=find(d,"changes",r.change_id);
      return '<tr><td>'+titleCell(change?.title||r.change_id,short(r.id))+'</td><td>'+badge(r.status)+'</td><td>'+percent(ev?.metrics.recall)+'</td><td>'+percent(ev?.metrics.precision)+'</td><td>'+(ev?ev.metrics.unresolved:"—")+'</td><td><div class="actions"><a class="button small" href="#/run/'+h(r.id)+'">运行</a>'+(ev?'<a class="button small" href="#/evaluation/'+h(ev.id)+'">逐问题裁决</a>':r.status==="succeeded"?b("score-run","补充评分",r.id,"small"):"")+'</div></td></tr>';
    }).join("")):empty("等待运行","实验开始后会显示样本结果。"))).join("")+
    strategyComparisons(report)+
    (e.errors.length?panel("执行与评分失败",e.errors.length+" ERRORS",'<div class="panel-body">'+e.errors.map(err=>'<p class="muted-note"><a href="#/run/'+h(err.run_id)+'">'+h(short(err.run_id))+'</a> · '+h(err.error)+'</p>').join("")+'</div>'):"");
}
export function evaluationView(state) {
  const d=state.data,e=find(d,"evaluations",state.route[1]);
  if (!e||!state.change) return empty("评分不存在","返回 Review 工作区重新选择。");
  const v=find(d,"dataset_versions",e.dataset_version_id),m=e.metrics;
  const missed=e.references.filter(r=>!e.rows.some(row=>row.decision==="matched"&&row.reference_id===r.id));
  return '<a class="back-link" href="#/reviews">← 评分记录</a>'+heading("ISSUE ADJUDICATION","逐问题评测",(v?.name||"")+" / "+(v?.version||"")+" · "+short(e.id),b("rescore","重新评分",e.id))+
    (e.parent_evaluation_id?'<div class="notice">这是人工裁决后的新评分修订。<a href="#/evaluation/'+h(e.parent_evaluation_id)+'">查看上一修订 →</a></div>':"")+
    '<div class="stats">'+stat("参考集 Recall",percent(m.recall),m.matched+" 命中 / "+m.reference_count+" 条参考问题")+stat("裁决后 Precision",percent(m.precision),m.provisional?"存在待裁决，当前指标为暂定":"全部输出已分类")+stat("待裁决",m.unresolved,"裁决覆盖率 "+percent(m.adjudication_coverage))+stat("未命中参考问题",m.missed,m.novel_valid+" 条有效新发现")+'</div>'+
    '<div class="split">'+codePane(state,state.change)+'<section>'+e.findings.map((f,i)=>{
      const row=e.rows.find(r=>r.finding_id===f.id),ref=e.references.find(r=>r.id===row.reference_id);
      const extra='<div class="reason">'+h(row.reason||"未命中参考问题，需判断是误报、新发现或范围外问题。")+'</div>'+
        (ref?'<div class="reference-card">命中参考问题：<strong>'+h(ref.title)+'</strong></div>':"")+
        '<footer class="finding-foot">'+badge(row.decision)+'<div class="actions">'+(row.decision==="novel_valid"?b("propose-finding","送回数据集",f.id,"small"):"")+b("adjudicate","人工裁决",f.id,"small")+'</div></footer>';
      return findingCard(f,extra,i+1);
    }).join("")+(e.findings.length?"":empty("本次没有报告问题","参考问题的未命中情况如下。"))+
    '<div class="section-title"><h2>未命中的参考问题</h2><span class="section-meta">'+missed.length+' REFERENCES</span></div>'+
    missed.map((f,i)=>findingCard(f,'<div class="reason">'+h(e.miss_diagnostics?.find(d=>d.reference_id===f.id)?.reason||'冻结标注中的问题；目前没有匹配的 Reviewer 输出。')+'</div>'+b("diagnose-miss","记录漏报归因",f.id,"small"),i+1)).join("")+'</section></div>'+
    panel("能力分项","按冻结参考标注统计",table(["维度","分项","命中 / 总数","Recall"],Object.entries(m.breakdown).flatMap(([dim,values])=>Object.entries(values).map(([key,item])=>'<tr><td>'+h({category:"问题类型",severity:"严重程度",context_level:"上下文层级"}[dim])+'</td><td>'+h(labels[key]||key)+'</td><td>'+item.matched+' / '+item.total+'</td><td>'+percent(item.recall)+'</td></tr>')).join("")));
}
export function renderPage(state) {
  const views={overview,datasets,sample,reviews,run,reviewers,experiments,experiment,evaluation:evaluationView};
  return (views[state.route[0]]||overview)(state);
}
