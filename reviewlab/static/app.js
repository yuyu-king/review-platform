import {api,connect,h,find} from "./api.js";
import {renderPage} from "./views.js";
import {formDefinition,evidenceFields} from "./forms.js";
import {createCommitPicker} from "./commit-picker.js";

const state={data:{samples:[],changes:[],dataset_versions:[],reviewer_versions:[],runs:[],evaluations:[],experiments:[]},
  route:["overview"],change:null,files:[],filesSide:"head",source:null,artifacts:null,report:null};
let modal=null,refreshing=false,refreshPending=false,toastTimer,sourceGeneration=0,commitPicker=null;
const main=document.querySelector("#main"),dialog=document.querySelector("#dialog"),form=document.querySelector("#dialog-form");
const routeKey=()=>location.hash.replace(/^#\/?/,"")||"overview";
function toast(message,error=false) {
  const target=document.querySelector("#toast");
  target.textContent=message;
  target.style.background=error?"#8d4941":"#244332";
  target.classList.add("visible");
  clearTimeout(toastTimer);
  toastTimer=setTimeout(()=>target.classList.remove("visible"),error?7000:3500);
}
function navigate(target) {location.hash="#/"+target;}
function render() {
  const oldScroll=document.querySelector("#code-view")?.scrollTop||0;
  const expanded=[...main.querySelectorAll("details[id][open]")].map(el=>el.id);
  main.innerHTML=renderPage(state);
  for(const id of expanded){const el=document.getElementById(id);if(el)el.open=true;}
  const viewer=document.querySelector("#code-view");
  if(viewer) viewer.scrollTop=oldScroll;
  const section={sample:"datasets",run:"reviews",evaluation:"reviews",experiment:"experiments"}[state.route[0]]||state.route[0];
  for(const anchor of document.querySelectorAll("[data-nav]")) anchor.classList.toggle("active",anchor.dataset.nav===section);
}
async function loadDetail(key) {
  const route=key.split("/");
  let changeId;
  if(route[0]==="sample") changeId=find(state.data,"samples",route[1])?.change_id;
  if(route[0]==="run") changeId=find(state.data,"runs",route[1])?.change_id;
  if(route[0]==="evaluation") changeId=find(state.data,"evaluations",route[1])?.change_id;
  state.change=changeId?find(state.data,"changes",changeId):null;
  if(route[0]==="run") {
    const artifacts=await api("runs/"+route[1]+"/artifacts");
    if(routeKey()===key)state.artifacts=artifacts;
  }
  if(route[0]==="experiment") {
    const report=await api("experiments/"+route[1]+"/report");
    if(routeKey()===key)state.report=report;
  }
}
async function refresh() {
  if(refreshing){refreshPending=true;return;}
  refreshing=true;
  try {
    state.data=await api("state");
    const key=routeKey();
    state.route=key.split("/");
    await loadDetail(key);
    if(routeKey()===key)render();
    document.querySelector("#connection-status").textContent="本地服务已连接";
  } catch(error) {
    document.querySelector("#connection-status").textContent="服务连接异常";
    toast(error.message,true);
    if(!main.children.length) main.innerHTML='<div class="notice error">'+h(error.message)+'</div>';
  } finally {refreshing=false;if(refreshPending){refreshPending=false;queueMicrotask(refresh);}}
}
function openForm(type,context={}) {
  commitPicker?.dispose();commitPicker=null;
  const ctx={state,...context};
  const def=formDefinition(type,ctx);
  modal={type,ctx};
  document.querySelector("#dialog-title").textContent=def.title;
  document.querySelector("#dialog-content").innerHTML=def.html;
  document.querySelector("#dialog-submit").textContent=def.submit||"确认";
  document.querySelector("#form-error").textContent="";
  dialog.classList.toggle("wide",!!def.wide);
  for(const input of dialog.querySelectorAll('input[name$="_price_per_million"]'))input.step="any";
  for(const input of dialog.querySelectorAll('input[type="number"]'))input.min="0";
  if(type==="reviewer")toggleProvider();
  if(type==="freeze-dataset")updateDatasetSplit();
  document.querySelector("#dialog-submit").disabled=!!def.disabled;
  dialog.showModal();
  if(type==="import-sample")commitPicker=createCommitPicker(form,document.querySelector("#dialog-submit"));
}
function updateDatasetSplit() {
  const split=form.querySelector('[name="split"]').value;
  for(const input of form.querySelectorAll('[name="sample_ids"]')) {
    input.disabled=input.dataset.split!=="all"&&input.dataset.split!==split;
    input.checked=!input.disabled;
    input.closest("label").hidden=input.disabled;
  }
}
function toggleProvider() {
  const kind=form.querySelector('[name="kind"]')?.value;
  for(const section of dialog.querySelectorAll("[data-provider-section]")) {
    const sectionKind=section.dataset.providerSection;
    const visible=sectionKind==="api"?kind==="openai_compatible":sectionKind==="claude"?kind==="claude_cli":kind!=="openai_compatible";
    section.hidden=!visible;
    for(const input of section.querySelectorAll("input,select,textarea"))input.disabled=!visible;
  }
}
async function showSource(path,side="head",start=1) {
  if(!state.change) return;
  const id=state.change.id,generation=++sourceGeneration;
  const result=await api("changes/"+id+"/file?path="+encodeURIComponent(path)+"&side="+side+"&start="+start+"&count=250");
  if(generation!==sourceGeneration||state.change?.id!==id)return;
  state.source=result;state.filesSide=side;render();
  const disclosure=document.querySelector("#review-code");if(disclosure){disclosure.open=true;disclosure.scrollIntoView({block:"start",behavior:"smooth"});}
  const viewer=document.querySelector("#code-view");
  if(viewer)viewer.scrollTop=0;
}
function selectedSample() {
  if(state.route[0]==="run") {
    const run=find(state.data,"runs",state.route[1]);
    return state.data.samples.find(sample=>sample.change_id===run?.change_id);
  }
  return find(state.data,"samples",state.route[1]);
}
async function action(target) {
  const kind=target.dataset.action,id=target.dataset.id;
  if(kind==="close-dialog"){dialog.close();return;}
  if(kind==="audit-prelabel"){
    const findings=document.querySelector("#run-findings");
    findings?.scrollIntoView({behavior:"smooth",block:"start"});findings?.focus({preventScroll:true});return;
  }
  if(kind==="navigate"){navigate(target.dataset.target);return;}
  if(kind==="import-sample"||kind==="import-benchmark"||kind==="freeze-dataset"||kind==="new-experiment"){openForm(kind);return;}
  if(kind==="new-reviewer"){openForm("reviewer");return;}
  if(kind==="edit-reviewer"){openForm("reviewer",{reviewer:find(state.data,"reviewer_versions",id)});return;}
  if(kind==="delete-reviewer"){openForm("delete-reviewer",{reviewer:find(state.data,"reviewer_versions",id)});return;}
  if(kind==="run-reviewer"){openForm("new-run",{reviewerId:id});return;}
  if(kind==="new-run"){openForm("new-run");return;}
  if(kind==="project-knowledge"){openForm("project-knowledge");return;}
  if(kind==="verify-finding"||kind==="verify-existing-tests"){
    const status=await api("verification/availability");
    if(!status.ready)throw new Error(status.reason);
    await api("verifications",{review_run_id:state.route[1],finding_id:id,mode:kind==="verify-existing-tests"?"existing_tests":"probe"});toast("已创建容器验证任务");await refresh();return;
  }
  if(kind==="cancel-verification"){await api("verifications/"+id+"/cancel",{});await refresh();return;}
  if(kind==="diagnose-miss"){openForm("diagnose-miss",{evaluation:find(state.data,"evaluations",state.route[1]),referenceId:id});return;}
  if(kind==="prelabel"){
    const sample=find(state.data,"samples",id);openForm("new-run",{changeId:sample.change_id,purpose:"annotation"});return;
  }
  if(kind==="merge-candidates") {
    const sample=selectedSample(),candidate=sample?.candidates.find(c=>c.id===id);
    if(!candidate)throw new Error("未找到候选问题，请刷新后重试");
    openForm("merge-candidates",{sample,candidate,expectedRevision:sample.revision});return;
  }
  if(kind==="set-candidate-status"||kind==="delete-candidate") {
    const sample=selectedSample(),candidate=sample?.candidates.find(c=>c.id===id);
    if(!candidate)throw new Error("未找到候选问题，请刷新后重试");
    target.disabled=true;
    try {
      if(kind==="delete-candidate")await api("samples/"+sample.id+"/delete-candidate",{candidate_id:id,expected_revision:sample.revision});
      else await api("samples/"+sample.id+"/annotations",{candidate_id:id,expected_revision:sample.revision,
        finding:candidate.finding,status:target.dataset.status,reason:candidate.reason||""});
      toast(kind==="delete-candidate"?"已删除并从候选中排除":"判断已保存");await refresh();
    } finally {target.disabled=false;}
    return;
  }
  if(kind==="add-annotation"||kind==="edit-annotation"||kind==="revise-candidate") {
    const sample=selectedSample();
    if(!sample)throw new Error("未找到关联样本，请刷新页面后重试");
    const candidate=kind!=="add-annotation"?sample.candidates.find(c=>c.id===id):null;
    if(kind!=="add-annotation"&&!candidate)throw new Error("候选问题已更新，请刷新页面后重试");
    openForm(kind==="edit-annotation"?"judge-candidate":"annotation",{sample,candidate,expectedRevision:sample.revision});return;
  }
  if(kind==="add-evidence") {
    const list=document.querySelector("#evidence-list"),count=list.querySelectorAll("[data-evidence-index]").length;
    if(count>=50)throw new Error("最多添加 50 条证据");
    list.insertAdjacentHTML("beforeend",evidenceFields({},count));return;
  }
  if(kind==="mark-reviewed"){openForm(kind,{sample:find(state.data,"samples",id)});return;}
  if(kind==="score-run"||kind==="rescore") {
    const evaluation=kind==="rescore"?find(state.data,"evaluations",id):null;
    const run=find(state.data,"runs",evaluation?.review_run_id||id);
    openForm("score-run",{run,evaluation});return;
  }
  if(kind==="adjudicate"){
    openForm("adjudicate",{evaluation:find(state.data,"evaluations",state.route[1]),findingId:id});return;
  }
  if(kind==="propose-finding") {
    const evaluation=find(state.data,"evaluations",state.route[1]);
    const sample=state.data.samples.find(s=>s.change_id===evaluation.change_id);
    if(!sample)throw new Error("未找到该变更的可编辑样本");
    await api("samples/"+sample.id+"/proposals",{evaluation_id:evaluation.id,finding_id:id});
    toast("已送回数据集候选列表，审核后发布新版本");await refresh();return;
  }
  if(kind==="cancel-run"||kind==="retry-run") {
    const result=await api("runs/"+id+"/"+(kind==="cancel-run"?"cancel":"retry"),{});
    toast(kind==="cancel-run"?"已请求取消":"已创建新的重试运行");
    if(kind==="retry-run")navigate("run/"+result.id);
    await refresh();return;
  }
  if(kind==="cancel-experiment"){await api("experiments/"+id+"/cancel",{});toast("已请求取消实验");await refresh();return;}
  if(kind==="select-diff-file"){sourceGeneration++;state.source=null;state.diffPath=target.dataset.path;render();document.querySelector("#code-view").scrollTop=0;return;}
  if(kind==="show-diff"){sourceGeneration++;state.source=null;render();return;}
  if(kind==="source-anchor"){await showSource(target.dataset.path,target.dataset.side,Math.max(1,Number(target.dataset.line)-8));return;}
  if(kind==="source-next"&&state.source){await showSource(state.source.path,state.source.side,state.source.start_line+250);return;}
  if(kind==="source-prev"&&state.source){await showSource(state.source.path,state.source.side,Math.max(1,state.source.start_line-250));return;}
}
document.addEventListener("click",event=>{
  const target=event.target.closest("[data-action]");
  if(!target)return;
  event.preventDefault();
  action(target).catch(error=>toast(error.message,true));
});
document.addEventListener("change",event=>{
  const target=event.target;
  if(target.name==="target_id"&&modal?.type==="merge-candidates"){
    const candidate=modal.ctx.sample.candidates.find(c=>c.id===target.value),preview=document.querySelector("#merge-target-preview");
    preview.hidden=!candidate;preview.textContent=candidate?candidate.finding.description:"";return;
  }
  if(target.name==="split"&&modal?.type==="freeze-dataset"){updateDatasetSplit();return;}
  if(target.name==="kind"){toggleProvider();return;}
  if(target.id==="source-side"&&state.source) {
    showSource(state.source.path,target.value,state.source.start_line).catch(error=>{render();toast(error.message,true);});
  }
});
form.addEventListener("submit",async event=>{
  event.preventDefault();
  const button=document.querySelector("#dialog-submit");
  if(button.disabled||!modal)return;
  button.disabled=true;
  document.querySelector("#form-error").textContent="";
  const {type,ctx}=modal,fd=new FormData(form),payload=Object.fromEntries(fd);
  let result,route;
  try {
    if(type==="import-sample"){result=await api("samples",payload);route="sample/"+result.id;}
    if(type==="freeze-dataset"){payload.sample_ids=fd.getAll("sample_ids");result=await api("datasets",payload);route="datasets";}
    if(type==="import-benchmark"){
      const file=fd.get("manifest");if(!file?.size)throw new Error("请选择 manifest.json");
      result=await api("benchmarks/import",JSON.parse(await file.text()));route="datasets";
    }
    if(type==="merge-candidates") {
      if(!payload.target_id)throw new Error("请选择保留的目标问题");
      result=await api("samples/"+ctx.sample.id+"/merge-candidates",{source_id:ctx.candidate.id,target_id:payload.target_id,expected_revision:ctx.expectedRevision});
    }
    if(type==="judge-candidate") {
      result=await api("samples/"+ctx.sample.id+"/annotations",{candidate_id:ctx.candidate.id,
        expected_revision:ctx.expectedRevision,finding:ctx.candidate.finding,status:payload.status,reason:payload.reason||""});
    }
    if(type==="annotation") {
      payload.start_line=Number(payload.start_line);payload.end_line=Number(payload.end_line);
      const evidence=[];
      for(const row of form.querySelectorAll("[data-evidence-index]")) {
        const i=row.dataset.evidenceIndex,path=fd.get("ep_"+i)?.trim();
        if(path)evidence.push({path,side:fd.get("es_"+i),start_line:Number(fd.get("el_"+i)),reason:fd.get("er_"+i)});
      }
      result=await api("samples/"+ctx.sample.id+"/annotations",{
        candidate_id:ctx.candidate?.id,expected_revision:ctx.expectedRevision,status:payload.status,reason:payload.reason,
        finding:{path:payload.path,side:payload.side,start_line:payload.start_line,end_line:payload.end_line,
          title:payload.title,description:payload.description,category:payload.category,severity:payload.severity,
          context_level:payload.context_level,evidence}});
    }
    if(type==="mark-reviewed")result=await api("samples/"+ctx.sample.id+"/reviewed",payload);
    if(type==="new-run"){result=await api("runs",payload);route="run/"+result.id;}
    if(type==="project-knowledge"){
      result=await api("project-knowledge",{name:payload.name,repository_id:payload.repository_id,confirmed:fd.has("confirmed"),
        entries:[{path_glob:payload.path_glob,content:payload.content,source:payload.source}]});
    }
    if(type==="reviewer") {
      for(const key of ["timeout_seconds","max_output_tokens","max_rounds"])payload[key]=Number(payload[key]);
      payload.use_tools=fd.has("use_tools");payload.json_mode=fd.has("json_mode");payload.skip_safe_check=fd.has("skip_safe_check");
      result=await api(ctx.reviewer?"reviewers/"+ctx.reviewer.id+"/update":"reviewers",payload);route="reviewers";
    }
    if(type==="delete-reviewer"){result=await api("reviewers/"+ctx.reviewer.id+"/delete",{});route="reviewers";}
    if(type==="score-run"){
      if(ctx.evaluation)payload.rescored_from=ctx.evaluation.id;
      result=await api("evaluations",payload);route="evaluation/"+result.id;
    }
    if(type==="new-experiment"){
      payload.reviewer_version_ids=fd.getAll("reviewer_version_ids");payload.repeats=Number(payload.repeats);
      payload.strategy_ids=fd.getAll("strategy_ids");
      payload.knowledge_version_ids=fd.getAll("knowledge_version_ids");
      if(!payload.strategy_ids.length)throw new Error("请选择至少一个审查策略");
      result=await api("experiments",payload);route="experiment/"+result.id;
    }
    if(type==="diagnose-miss"){
      result=await api("evaluations/"+ctx.evaluation.id+"/diagnose-miss",{...payload,reference_id:ctx.referenceId});route="evaluation/"+result.id;
    }
    if(type==="adjudicate"){
      payload.finding_id=ctx.findingId;
      result=await api("evaluations/"+ctx.evaluation.id+"/adjudicate",payload);route="evaluation/"+result.id;
    }
    dialog.close();modal=null;toast("已保存");
    if(route)navigate(route);
    await refresh();
  } catch(error) {document.querySelector("#form-error").textContent=error.message;}
  finally {button.disabled=false;}
});
dialog.addEventListener("close",()=>{commitPicker?.dispose();commitPicker=null;});
dialog.addEventListener("click",event=>{if(event.target===dialog)dialog.close();});
window.addEventListener("hashchange",()=>{
  state.diffPath=null;
  sourceGeneration++;state.source=null;state.files=[];state.filesChangeId=null;state.report=null;state.artifacts=null;
  state.route=routeKey().split("/");
  refresh();
});
document.addEventListener("visibilitychange",()=>{
  if(!document.hidden)refresh();
});
setInterval(()=>{
  const busy=state.data.runs.some(r=>["queued","running"].includes(r.status))||
    state.data.experiments.some(e=>["queued","running"].includes(e.status))||
    (state.data.verifications||[]).some(v=>["queued","running"].includes(v.status));
  if(busy)refresh();
},2500);
connect().then(refresh).catch(error=>{
  main.innerHTML='<div class="notice error">无法连接本地服务：'+h(error.message)+'</div>';
  document.querySelector("#connection-status").textContent="服务未连接";
});
