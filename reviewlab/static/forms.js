import {h, find, labels, short} from "./api.js";
export const field=(name,label,value="",type="text",note="")=>'<div class="field"><label for="f-'+h(name)+'">'+h(label)+'</label><input id="f-'+h(name)+'" name="'+h(name)+'" type="'+h(type)+'" value="'+h(value)+'">'+(note?'<small>'+h(note)+'</small>':"")+'</div>';
export const area=(name,label,value="",note="")=>'<div class="field"><label for="f-'+h(name)+'">'+h(label)+'</label><textarea id="f-'+h(name)+'" name="'+h(name)+'">'+h(value)+'</textarea>'+(note?'<small>'+h(note)+'</small>':"")+'</div>';
export const select=(name,label,options,value="")=>'<div class="field"><label for="f-'+h(name)+'">'+h(label)+'</label><select id="f-'+h(name)+'" name="'+h(name)+'">'+options.map(([val,title])=>'<option value="'+h(val)+'" '+(String(val)===String(value)?"selected":"")+'>'+h(title)+'</option>').join("")+'</select></div>';
const check=(name,label,value=true,note="")=>'<label class="check"><input type="checkbox" name="'+h(name)+'" '+(value?"checked":"")+'><span>'+h(label)+(note?'<small>'+h(note)+'</small>':"")+'</span></label>';
const grid=(a,b)=>'<div class="grid-two">'+a+b+'</div>';
const note=value=>'<div class="form-note">'+h(value)+'</div>';
const reviewerOptions=d=>d.reviewer_versions.filter(r=>!r.deleted_at).map(r=>[r.id,r.config.name+" · "+(r.config.model||labels[r.config.kind])+" · "+short(r.id)]);
const strategyOptions=d=>(d.review_strategies||[{id:"baseline-v1",name:"单轮审查"}]).map(s=>[s.id,s.name]);
const judgeOptions=d=>[["","保守规则匹配 + 人工裁决"],...d.reviewer_versions.filter(r=>!r.deleted_at&&r.config.kind==="openai_compatible").map(r=>[r.id,"语义 Judge："+r.config.name+" · "+short(r.id)])];
export function evidenceFields(e={},i=0) {
  return '<div class="evidence-fields" data-evidence-index="'+i+'">'+grid(field("ep_"+i,"证据文件路径",e.path||""),select("es_"+i,"版本侧",[["head","Head · 变更后"],["base","Base · 变更前"]],e.side||"head"))+
    grid(field("el_"+i,"证据行",e.start_line||1,"number"),field("er_"+i,"证据说明",e.reason||""))+'</div>';
}
export function formDefinition(type,ctx) {
  const d=ctx.state.data;
  if(type==="import-benchmark")return {title:"导入基准草稿",submit:"导入为待审核样本",html:
    note("导入准备脚本生成的 manifest.json。候选保持待审核，开发集与保留集按根因分组；不会自动冻结或确认答案。")+
    field("manifest","基准清单","","file")};
  if(type==="project-knowledge")return {title:"发布项目审查资料",submit:"发布新版本",html:
    field("name","资料名称")+select("repository_id","仓库",[...new Map(d.changes.map(c=>[c.repository_id,c.repository_name])).entries()])+
    field("path_glob","适用路径","*")+area("content","模块说明、业务不变量或接口约束")+
    field("source","业务规则来源","","text","只填写项目需求或既有约定，禁止填写保留集答案与事后修复提示。")+
    check("confirmed","我已核实这些项目约束，且未包含评测参考答案",false)};
  if (type==="import-sample") return {title:"导入代码变更",submit:"导入并保留快照",html:
    note("只读取 Git 数据，不切换原仓库分支。代码快照会独立保存，之后不依赖原仓库路径。")+
    field("title","样本名称","","text","可留空，自动使用仓库与 commit 范围命名。")+
    field("repository_path","本地 Git 仓库路径","","text","例如 D:\\projects\\my-service")+
    '<div class="commit-status-row"><span id="repository-status" class="muted-note" role="status">填写仓库路径后，自动读取提交记录。</span><button type="button" class="button small" data-commit-refresh>重新读取</button></div>'+
    '<div id="commit-fields">'+grid(select("base_commit","Base commit · 变更前",[["","请先填写仓库路径"]]),select("head_commit","Head commit · 变更后",[["","请先填写仓库路径"]]))+'</div>'+
    '<div class="commit-footer"><label class="commit-manual"><input type="checkbox" name="manual_commits">手动输入 commit / 引用</label><button type="button" class="button small" data-commit-more hidden>加载更早提交</button></div>'+
    select("comparison_mode","比较方式",[["direct","直接比较两个提交"],["merge_base","从共同祖先比较（PR 语义）"]],"direct")};
  if (type==="freeze-dataset") return {title:"冻结数据集版本",submit:"发布冻结版本",html:
    note("发布后，该版本的样本和标注不能覆盖。以后修订标注，请发布新的版本。")+
    grid(field("name","数据集名称","review-bench"),field("version","版本号","v1.0"))+
    select("split","数据用途",[["development","开发集 · 用于调优"],["holdout","保留测试集 · 避免反复调优"]])+
    area("description","版本说明")+'<div class="field-label">选择已审核样本</div><br>'+
    (d.samples.filter(s=>s.status==="reviewed").map(s=>'<label class="check"><input type="checkbox" name="sample_ids" data-split="'+h(s.benchmark?.split||"all")+'" value="'+h(s.id)+'" checked><span>'+h(s.title)+'<small>'+s.candidates.filter(c=>c.status==="confirmed").length+' 条确认问题 · '+h(s.coverage==="partial"?"部分覆盖":"已审核声明范围")+'</small></span></label>').join("")||'<p class="muted-note">没有已审核样本。请先完成至少一个样本的人工审核。</p>')};
  if(type==="merge-candidates") {
    const source=ctx.candidate;
    const choices=ctx.sample.candidates.filter(c=>c.id!==source.id&&c.status==="confirmed"&&c.finding.path===source.finding.path&&c.finding.side===source.finding.side);
    return {title:"合并重复意见",submit:"合并",disabled:!choices.length,html:
      note("将当前意见合并到已有问题中，保留目标问题的判断和备注，并汇总运行来源。当前意见的内容与裁决记录仍会保留在合并历史中。")+
      '<h3>'+h(source.finding.title)+'</h3><p>'+h(source.finding.description)+'</p>'+
      select("target_id","合并到已确认意见",[["","请选择同一根因的已确认意见"],...choices.map(c=>[c.id,labels[c.status]+" · "+c.finding.title+" · 行 "+c.finding.start_line])])+
      '<div id="merge-target-preview" class="form-note" hidden></div>'+
      '<p class="muted-note">仅在根因和触发条件相同时合并，同一行的不同缺陷应分别保留。冻结版本不受影响。</p>'};
  }
  if (type==="judge-candidate") {
    const candidate=ctx.candidate,f=candidate.finding;
    return {title:"审核 AI 意见",submit:"保存判断",html:
      '<div class="audit-readonly"><h3>'+h(f.title)+'</h3><p class="mono">'+h(f.path)+':'+f.start_line+'</p></div>'+
      select("status","你的判断",[["confirmed","确认问题"],["rejected","驳回意见"],["uncertain","暂时存疑"],["pending","待审核"]],candidate.status)+
      area("reason","审核备注（选填）",candidate.reason||"","可记录确认、驳回或存疑的原因，留空也能保存。")+
      '<details class="audit-reference"><summary>查看问题说明与证据</summary><p>'+h(f.description)+'</p><ul>'+f.evidence.map(e=>'<li><span class="mono">'+h(e.path.split("/").pop())+':'+e.start_line+'</span> '+h(e.reason)+'</li>').join("")+'</ul></details>'+
      '<button type="button" class="button link" data-action="revise-candidate" data-id="'+h(candidate.id)+'">需要修正 AI 提取的内容？</button>'+
      (ctx.sample?.candidates.some(c=>c.id!==candidate.id&&c.status==="confirmed"&&c.finding.path===f.path&&c.finding.side===f.side)?'<button type="button" class="button link merge-entry" data-action="merge-candidates" data-id="'+h(candidate.id)+'">合并重复意见</button>':'')};
  }
  if (type==="annotation") {
    const f=ctx.candidate?.finding||ctx.finding||{},e=f.evidence?.length?f.evidence:[{}];
    return {title:ctx.candidate?"修正问题内容":"补充人工发现",submit:"保存标注修订",wide:true,html:
      field("title","问题标题",f.title||"")+
      grid(select("category","问题类型",["correctness","security","performance","maintainability"].map(x=>[x,labels[x]]),f.category||"correctness"),select("severity","严重程度",["critical","high","medium","low"].map(x=>[x,labels[x]]),f.severity||"medium"))+
      grid(field("path","代码文件路径",f.path||""),select("side","版本侧",[["head","Head · 变更后"],["base","Base · 变更前"]],f.side||"head"))+
      grid(field("start_line","起始行",f.start_line||1,"number"),field("end_line","结束行",f.end_line||f.start_line||1,"number"))+
      area("description","问题说明：触发条件与实际影响",f.description||"")+
      select("context_level","发现所需上下文",[["diff","Diff · 修改片段"],["file","File · 完整文件"],["repo","Repo · 跨文件上下文"]],f.context_level||"repo")+
      '<details '+(f.evidence?.length?"open":"")+'><summary>代码证据</summary><div id="evidence-list">'+e.map(evidenceFields).join("")+'</div><button type="button" class="button small" data-action="add-evidence">+ 添加证据</button></details>'+
      grid(select("status","人工裁决",["confirmed","rejected","uncertain","pending"].map(x=>[x,labels[x]]),ctx.candidate?.status==="pending"?"confirmed":ctx.candidate?.status||"confirmed"),field("reason","审核备注（选填）",ctx.candidate?.reason||"","text","记录判断原因，留空也能保存。"))};
  }
  if (type==="mark-reviewed") {
    const candidates=ctx.sample.candidates,pending=candidates.filter(c=>c.status==="pending").length;
    return {title:"完成样本审核",submit:"完成审核",disabled:pending>0,html:
      note(pending?"还有 "+pending+" 条意见待审核，请先确认、驳回或标记存疑。":"当前候选意见已处理，可以完成审核。系统会自动记录审核结果，无需填写说明。")+
      '<p>已确认 '+candidates.filter(c=>c.status==="confirmed").length+' 条 · 已驳回 '+candidates.filter(c=>c.status==="rejected").length+' 条 · 存疑 '+candidates.filter(c=>c.status==="uncertain").length+' 条</p>'+
      '<p class="muted-note">完成后可冻结数据集，只有已确认意见会作为参考答案。</p>'};
  }
  if (type==="new-run") return {title:ctx.purpose==="annotation"?"AI 预标注":"创建 Review",submit:"开始后台运行",html:
    note("运行使用固定代码快照。AI 预标注的结果只会进入候选列表，仍需人工确认。")+
    select("change_id","代码变更",d.changes.map(c=>[c.id,c.title]),ctx.changeId||"")+
    select("reviewer_version_id","模型接入",reviewerOptions(d),ctx.reviewerId||"")+
    select("strategy_id","审查策略",strategyOptions(d),"baseline-v1")+
    '<details><summary>项目资料（选填）</summary>'+select("knowledge_version_id","已确认资料版本",[["","不使用"],...(d.project_knowledge||[]).map(k=>[k.id,k.name])])+note("仅支持深度策略，资料必须属于同一仓库；每次运行固定其版本。")+'</details>'+
    select("purpose","用途",[["standalone","独立 Review"],["annotation","AI 预标注 → 数据集候选"]],ctx.purpose||"standalone")+
    '<p class="muted-note">深度审查仅支持 CLI，默认 20 分钟，分阶段发现并独立复核；单轮使用模型接入的预算。均会实际调用已配置模型。</p>'};
  if (type==="delete-reviewer") return {title:"删除模型接入",submit:"删除",html:
    note("删除「"+ctx.reviewer.config.name+"」后，该接入将从列表和运行选项中移除。已有运行记录及结果会保留。")};
  if (type==="reviewer") {
    const c=ctx.reviewer?.config||{};
    return {title:ctx.reviewer?"修改模型接入":"新增模型接入",submit:"保存",wide:true,html:
      note("配置中只保存密钥的环境变量名称。密钥值请保存在服务端环境或新项目的 .env.local，配置界面不接收密钥。")+
      grid(field("name","Reviewer 名称",c.name||""),select("kind","接入方式",[["openai_compatible","OpenAI 格式兼容 API"],["codex_cli","Codex CLI"],["claude_cli","Claude CLI"]],c.kind||"openai_compatible"))+
      field("model","模型名称",c.model||"","text","API 填写网关支持的模型；CLI 可留空使用默认模型。")+
      '<div data-provider-section="api">'+field("base_url","API Base URL",c.base_url||"","url","填写到 /v1，或完整的 /chat/completions 地址。")+
      field("api_key_env","API 密钥环境变量名",c.api_key_env||"","text","例如 REVIEW_API_KEY；无需鉴权的本地服务可留空。")+
      check("use_tools","启用仓库读取工具",c.use_tools!==false,"需网关支持 function/tool calling。关闭时只提供 Diff。")+
      check("json_mode","启用 JSON response_format",!!c.json_mode,"仅在模型支持 JSON mode 时开启。")+'</div>'+
      '<div data-provider-section="cli">'+field("executable","CLI 可执行文件路径",c.executable||"","text","可留空使用 PATH 中的 codex 或 claude；Windows 支持原生程序与常见 npm 安装。")+'</div>'+
      '<div data-provider-section="claude">'+check("skip_safe_check","Codeagent：跳过启动安全检查",!!c.skip_safe_check,"仅当 CLI 明确提示需要 --skip-safe-check 时启用；会跳过该 CLI 的启动检查。")+'</div>'+
      grid(field("timeout_seconds","时间预算（秒）",c.timeout_seconds||600,"number"),field("max_output_tokens","API 最大输出 Token",c.max_output_tokens||4096,"number"))+
      '<details><summary>高级配置：Prompt、工具轮数、用量价格</summary>'+
      area("prompt","审查要求 / Prompt",c.prompt||"","留空使用内置审查要求。所有接入的审查结果统一要求用简体中文输出。")+
      grid(field("max_rounds","API 工具轮数",c.max_rounds||12,"number"),select("token_field","API 输出预算字段",[["max_tokens","max_tokens"],["max_completion_tokens","max_completion_tokens"]],c.token_field||"max_tokens"))+
      grid(field("input_price_per_million","输入单价（美元 / 百万 Token）",c.input_price_per_million??"","number"),field("output_price_per_million","输出单价（美元 / 百万 Token）",c.output_price_per_million??"","number"))+
      '<p class="muted-note">可不填写价格，此时成本显示为未知；CLI 提供成本时直接使用其报告值。</p></details>'};
  }
  if (type==="score-run") {
    const run=ctx.run;
    const versions=run?d.dataset_versions.filter(v=>v.samples.some(s=>s.change_id===run.change_id)):d.dataset_versions;
    return {title:"评测已有审查结果",submit:"创建新评分",disabled:!versions.length,html:note("评分不会重新执行 Reviewer。重新选择 Judge 或规则会生成新的评分记录，原记录继续保留。")+
      select("review_run_id","成功的 Review 运行",d.runs.filter(r=>r.status==="succeeded").map(r=>[r.id,(find(d,"reviewer_versions",r.reviewer_version_id)?.config.name||"Reviewer")+" · "+(find(d,"changes",r.change_id)?.title||"")+" · "+short(r.id)]),run?.id||"")+
      (!versions.length?note(run?"当前代码变更尚未进入冻结数据集。请先在数据集的样本详情中人工审核候选问题、标记已审核，再冻结包含此样本的数据集版本。":"尚无冻结数据集。请先审核样本并冻结数据集版本，再创建评分。"):"")+
      select("dataset_version_id","冻结数据集",versions.length?versions.map(v=>[v.id,v.name+" / "+v.version]):[["","请先审核样本并冻结数据集"]],ctx.evaluation?.dataset_version_id||"")+
      select("judge_reviewer_version_id","匹配方式",judgeOptions(d),ctx.evaluation?.judge?.reviewer_version_id||"")+
      '<p class="muted-note">匹配是将本次发现与冻结数据集中的人工确认问题比较，判断是否为同一根因。保守规则仅自动匹配同文件、同版本侧且标题和说明规范化后相同的问题，其余交由人工裁决。语义 Judge 会额外调用 API 比较措辞不同的问题；目前只支持使用 API 接入作为 Judge，CLI 接入不在此列表中。未匹配不代表误报，仍需裁决。</p>'};
  }
  if (type==="new-experiment") return {title:"创建对比实验",submit:"开始实验",wide:true,html:
    field("name","实验名称")+
    select("dataset_version_id","冻结数据集",d.dataset_versions.map(v=>[v.id,v.name+" / "+v.version+" · "+v.samples.length+" 样本"]))+
    '<div class="field-label">Reviewer 版本（可多选）</div><br>'+
    d.reviewer_versions.filter(r=>!r.deleted_at).map(r=>'<label class="check"><input name="reviewer_version_ids" type="checkbox" value="'+h(r.id)+'"><span>'+h(r.config.name)+'<small>'+h(r.config.model||labels[r.config.kind])+' · '+h(short(r.id))+'</small></span></label>').join("")+
    '<div class="field-label">审查策略（可多选；深度策略仅支持 CLI）</div>'+strategyOptions(d).map(([id,name])=>'<label class="check"><input name="strategy_ids" type="checkbox" value="'+h(id)+'" '+(id==="baseline-v1"?'checked':'')+'><span>'+h(name)+'</span></label>').join("")+
    '<details><summary>增加项目资料对照（可选）</summary><p>为数据集的每个仓库选择一个已确认版本；额外运行带资料的深度策略，与不带资料的策略对照。</p>'+(d.project_knowledge||[]).map(k=>'<label class="check"><input name="knowledge_version_ids" type="checkbox" value="'+h(k.id)+'"><span>'+h(k.name)+'</span></label>').join('')+'</details>'+
    grid(field("repeats","每个组合重复运行次数",3,"number"),select("comparison_type","实验目的",[["system","完整系统对比"],["controlled","受控变量实验"]]))+
    field("timeout_seconds","各策略统一时间预算（秒）",1200,"number","策略对照默认固定为 20 分钟，避免把额外预算误认为策略收益。")+
    select("judge_reviewer_version_id","匹配方式",judgeOptions(d))+
    area("control_note","实验说明与受控条件","","比较模型时记录固定的 Prompt、工具和预算；比较工作流时记录固定的模型。")+
    note("本操作会实际执行所有样本 × 模型接入 × 策略 × 重复次数的组合，可在报告页取消。")};
  if(type==="diagnose-miss") return {title:"记录漏报归因",submit:"保存评分修订",html:
    select("cause","原因",[["unknown","原因未知"],["context_missing","上下文未获取"],["behavior_misunderstood","行为理解错误"],["not_discovered","未生成候选"],["verifier_loss","复核误杀"],["budget_or_tool_failure","预算或工具失败"]])+
    area("reason","依据","","请引用源码、阶段候选或工具记录；读取次数本身不能证明漏报原因。")};
  if (type==="adjudicate") {
    const e=ctx.evaluation,row=e.rows.find(r=>r.finding_id===ctx.findingId);
    return {title:"人工裁决 Review 结果",submit:"保存为新评分修订",html:
      note("每条参考问题最多被命中一次。有效的新发现可以送回数据集，审核后纳入下一版，旧版本保持不变。")+
      select("decision","裁决结果",["matched","confirmed_false","novel_valid","unresolved","out_of_scope","duplicate"].map(x=>[x,labels[x]]),row.decision)+
      select("reference_id","匹配的参考问题（选择「命中」时必填）",[["","请选择"],...e.references.map(r=>[r.id,r.title+" · "+r.path+":"+r.start_line])],row.reference_id||"")+
      area("reason","裁决理由",row.source==="human"?row.reason:"")};
  }
  throw new Error("未知表单："+type);
}
