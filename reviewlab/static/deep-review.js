import {h,percent,short} from "./api.js";
const stages={understand:"理解变更",discover:"探索与发现",verify:"独立复核",consolidate:"合并与输出"};
const decisions={supported:"源码支持 · 未执行复现",refuted:"复核反驳",insufficient:"证据不足"};
export function reviewScopeDetails(run,verifications=[]) {
  if(!run.coverage_limits?.length&&!run.stages?.length&&!run.repository_context)return "";
  const tasks=run.stages?.find(s=>s.id==="understand")?.output?.tasks||[];
  const results=new Map((run.stages?.find(s=>s.id==="discover")?.output?.task_results||[]).map(t=>[t.task_id,t]));
  const completed=tasks.filter(t=>results.get(t.task_id)?.status==="checked").length;
  const verdicts=run.verification_verdicts||[];
  const supported=verdicts.filter(v=>v.decision==="supported").length;
  const verified=run.stages?.find(s=>s.id==="verify")?.status==="succeeded";
  const executions=verifications.filter(v=>v.review_run_id===run.id);
  const states={queued:"等待执行",running:"执行中",observed_regression:"观察到行为回归，仍需核实断言",inconclusive:"没有得到明确结论",incomplete:"验证未完成",cancelled:"已取消",interrupted:"已中断"};
  return '<details id="run-coverage" class="review-disclosure"><summary>审查范围与局限</summary><div class="diagnostics-body">'+
    (run.repository_context?'<p>项目资料：已自动从本次 Base / Head 代码快照发现并预载，作为项目约定与需求意图的依据。</p><details><summary>查看项目资料来源</summary>'+Object.entries(run.repository_context.sides).map(([side,data])=>'<p>'+h(side==='head'?'Head · 变更后':'Base · 变更前')+'</p>'+(data.documents.length?'<ul>'+data.documents.map(doc=>'<li>'+h(doc.path)+' · '+h(doc.truncated?'预载开头部分':'已预载全文')+'</li>').join('')+'</ul>':'<p>未预载项目文档。</p>')).join('')+(run.repository_context.limitations||[]).map(value=>'<p>'+h(value)+'</p>').join('')+'</details>':'')+
    (tasks.length?'<p>审查任务：'+completed+' / '+tasks.length+' 项有完成记录。这是审查范围记录，不代表已发现全部缺陷。</p><ul>'+tasks.map(task=>{
      const result=results.get(task.task_id);
      return '<li>'+h(task.risk)+' · '+h(result?.status==="checked"?'已检查':result?.status==="incomplete"?'未完成':'尚无完成记录')+
        (result?.status==="incomplete"?'<p>'+h(result.reason)+'</p>':'')+'</li>';
    }).join('')+'</ul>':'<p>本次没有结构化的任务覆盖记录。</p>')+
    '<p>源码复核：'+h(verified?(verdicts.length?'已复核 '+verdicts.length+' 个候选，其中 '+supported+' 个获得源码证据支持。':'没有需要复核的候选问题。'):'尚无已完成的独立复核记录。')+'</p>'+
    (executions.length?executions.map(v=>'<p>执行验证 · '+h(v.mode==="existing_tests"?'项目已有测试':'最小复现')+'：'+h(states[v.status]||v.status)+'</p>').join(''):'<p>执行验证：未运行测试或最小复现。</p>')+
    (run.coverage_limits?.length?'<details><summary>各阶段原始说明</summary>'+run.coverage_limits.map(value=>'<p>'+h(value)+'</p>').join('')+'</details>':'')+'</div></details>';
}
export function deepReviewDetails(run) {
  if(!run.stages?.length)return "";
  const verdicts=new Map((run.verification_verdicts||[]).map(v=>[v.candidate_id,v]));
  const excluded=(run.candidate_findings||[]).filter(c=>verdicts.get(c.candidate_id)?.decision!=="supported");
  return '<details class="review-disclosure"><summary>审查阶段与候选记录</summary><div class="diagnostics-body">'+
    run.stages.map(s=>'<details><summary>'+h(stages[s.id]||s.id)+' · '+h(s.status==='succeeded'?'完成':s.status==='running'?'执行中':'未完成')+'</summary>'+
      (s.budget_seconds!=null?'<p>阶段预算 '+h(Math.round(s.budget_seconds))+' 秒 · 已用 '+h(s.duration_seconds??'执行中')+' 秒</p>':'')+
      (s.error?'<p>'+h(s.error)+'</p>':"")+'<pre class="log">'+h(JSON.stringify(s.output||{},null,2))+'</pre></details>').join("")+
    (excluded.length?'<details><summary>证据不足、被反驳或待复核的候选 · '+excluded.length+'</summary>'+excluded.map(c=>'<article><h3>'+h(c.title)+'</h3><p>'+h(c.description)+'</p><p>'+h(decisions[verdicts.get(c.candidate_id)?.decision]||'未完成复核')+'：'+h(verdicts.get(c.candidate_id)?.reason||'')+'</p></article>').join("")+'</details>':"")+'</div></details>';
}
export function strategyComparisons(report) {
  return (report.comparisons||[]).map(c=>'<details class="review-disclosure"><summary>'+h(c.baseline_name||"基线")+' → '+h(c.name||"当前策略")+' · '+c.paired_count+' 对已评分运行</summary><div class="diagnostics-body"><p>未配对 '+c.unpaired_count+' 次；仅对相同样本和重复序号比较。误报数变化仅统计人工确认项。</p>'+c.rows.map(r=>'<p><a href="#/run/'+h(r.run_id)+'">'+h(short(r.run_id))+'</a> 对照 <a href="#/run/'+h(r.baseline_run_id)+'">'+h(short(r.baseline_run_id))+'</a>：新增命中 '+r.gained_reference_ids.length+' · 丢失命中 '+r.lost_reference_ids.length+' · 新增严重漏报 '+r.new_severe_misses.length+' · 误报数变化 '+r.false_positive_count_delta+' · 待裁决 '+r.unresolved+' · 耗时变化 '+r.duration_delta_seconds+'s'+(r.possible_verifier_losses.length?' · 疑似复核误杀 '+r.possible_verifier_losses.length+'（需人工核实）':'')+'</p>'+[['新增命中',r.gained_references],['丢失命中',r.lost_references],['本组已确认误报',r.confirmed_false_findings]].map(([label,items])=>items?.length?'<div><strong>'+h(label)+'</strong><ul>'+items.map(f=>'<li>'+h(f.title)+' · '+h(f.path)+':'+h(f.start_line)+'<p>'+h(f.description)+'</p></li>').join('')+'</ul></div>':'').join('')).join("")+'</div></details>').join("")+
    (report.groups||[]).map(g=>'<details class="review-disclosure"><summary>'+h(g.name)+' · 重复波动与分项</summary><div class="diagnostics-body"><p>P90 耗时：'+h(g.p90_duration_seconds??'未知')+' 秒</p>'+ (g.repeat_metrics||[]).map((m,i)=>'<p>重复 '+(i+1)+'：命中 '+m.matched+'/'+m.reference_count+' · Recall '+percent(m.recall)+' · Precision '+percent(m.precision)+' · 待裁决 '+m.unresolved+'</p>').join("")+Object.entries(g.metrics.breakdown?.context_level||{}).map(([key,m])=>'<p>'+h(key)+'：'+m.matched+'/'+m.total+' · Recall '+percent(m.recall)+'</p>').join("")+'</div></details>').join("");
}
