import {api,h} from "./api.js";
import {field,select} from "./forms.js";

// Modal-local controller: stale requests cannot update a different repository or a reopened form.
export function createCommitPicker(form,submit) {
  const pathInput=form.querySelector('[name="repository_path"]');
  const fields=form.querySelector("#commit-fields");
  const manual=form.querySelector('[name="manual_commits"]');
  const status=form.querySelector("#repository-status");
  const refresh=form.querySelector("[data-commit-refresh]");
  const more=form.querySelector("[data-commit-more]");
  let closed=false,timer,generation=0,loading=false,path="",entries=[],info=null;
  let autoValues={base_commit:"",head_commit:""};
  pathInput.required=true;
  function values() {
    return Object.fromEntries(["base_commit","head_commit"].map(name=>[name,fields.querySelector('[name="'+name+'"]')?.value||""]));
  }
  function syncEnabled() {
    if(closed)return;
    submit.disabled=!pathInput.value.trim()||(!manual.checked&&loading)||
      !fields.querySelector('[name="base_commit"]')?.value||!fields.querySelector('[name="head_commit"]')?.value;
    refresh.disabled=loading||!pathInput.value.trim();
    more.disabled=loading;
  }
  function renderChoices(previous=autoValues) {
    if(manual.checked){syncEnabled();return;}
    const options=[["","请选择提交"],...entries.map(commit=>[commit.sha,
      commit.short_sha+" · "+commit.authored_at.slice(0,10)+" · "+commit.subject+" · "+commit.author+
      (commit.refs?" ["+commit.refs+"]":"")])];
    const available=new Set(entries.map(c=>c.sha));
    const base=available.has(previous.base_commit)?previous.base_commit:info?.default_base_commit||"";
    const head=available.has(previous.head_commit)?previous.head_commit:info?.default_head_commit||"";
    autoValues={base_commit:base,head_commit:head};
    fields.innerHTML='<div class="grid-two">'+select("base_commit","Base commit · 变更前",options,base)+
      select("head_commit","Head commit · 变更后",options,head)+'</div>';
    for(const element of fields.querySelectorAll("select")) {
      element.required=true;
      element.disabled=!entries.length;
      for(const option of element.options) {
        const commit=entries.find(c=>c.sha===option.value);
        if(commit)option.title=commit.sha+"\n"+commit.subject+"\n"+commit.author+" · "+commit.authored_at+"\n"+commit.refs;
      }
    }
    syncEnabled();
  }
  async function load(append=false) {
    clearTimeout(timer);
    const currentPath=pathInput.value.trim();
    if(!currentPath||closed||loading)return;
    const request=++generation;
    const previous=manual.checked?autoValues:values();
    loading=true;syncEnabled();
    status.textContent=append?"正在加载更早的提交…":"正在识别仓库与提交…";
    status.classList.remove("error-text");
    try {
      const result=await api("repositories/commits",{
        repository_path:currentPath,limit:100,offset:append?info?.next_offset||0:0});
      if(closed||request!==generation||currentPath!==pathInput.value.trim())return;
      path=currentPath;
      const merged=[...(append?entries:[]),...result.commits,...result.default_commits];
      entries=[...new Map(merged.map(c=>[c.sha,c])).values()];
      info=result;
      more.hidden=!result.has_more;
      loading=false;
      renderChoices(previous);
      status.textContent=entries.length?
        result.repository_name+" · "+(result.branch||"Detached HEAD")+" · 已读取 "+entries.length+" 条提交"+
        (!result.default_base_commit?"；当前 HEAD 没有父提交，请手动选择 Base。":""):
        "该仓库还没有提交，请先创建提交后再导入。";
    } catch(error) {
      if(closed||request!==generation)return;
      loading=false;
      if(!append){entries=[];info=null;more.hidden=true;renderChoices({});}
      status.textContent=error.message;
      status.classList.add("error-text");
    } finally {
      if(!closed&&request===generation){loading=false;syncEnabled();}
    }
  }
  function schedule() {
    clearTimeout(timer);
    const next=pathInput.value.trim();
    if(next===path&&(info||loading))return;
    generation++;loading=false;path=next;entries=[];info=null;autoValues={base_commit:"",head_commit:""};
    more.hidden=true;
    renderChoices({});
    status.classList.remove("error-text");
    status.textContent=next?"正在等待读取仓库…":"填写仓库路径后，自动读取提交记录。";
    if(next)timer=setTimeout(()=>load(),650);
  }
  pathInput.addEventListener("input",schedule);
  pathInput.addEventListener("blur",()=>{
    clearTimeout(timer);
    if(pathInput.value.trim()&&!info&&!loading)load();
  });
  refresh.addEventListener("click",()=>load());
  more.addEventListener("click",()=>load(true));
  fields.addEventListener("input",syncEnabled);
  fields.addEventListener("change",syncEnabled);
  manual.addEventListener("change",()=>{
    const previous=values();
    if(manual.checked) {
      autoValues=previous;
      fields.innerHTML='<div class="grid-two">'+field("base_commit","Base commit / 引用",previous.base_commit)+
        field("head_commit","Head commit / 引用",previous.head_commit)+'</div>';
      for(const element of fields.querySelectorAll("input"))element.required=true;
      syncEnabled();
    } else renderChoices(previous);
  });
  renderChoices({});
  return {dispose(){closed=true;generation++;clearTimeout(timer);}};
}
