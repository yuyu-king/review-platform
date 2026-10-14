import {test} from "node:test";
import assert from "node:assert/strict";
import {formDefinition} from "../reviewlab/static/forms.js";
import {deepReviewDetails,reviewScopeDetails} from "../reviewlab/static/deep-review.js";

test("scope notes do not masquerade as executed verification records",()=>{
 const run={id:"run",coverage_limits:Array.from({length:8},(_,i)=>"Scope note "+i),
  verification_verdicts:[{decision:"supported"}],stages:[
   {id:"understand",output:{tasks:[{task_id:"a",risk:"Inheritance"},{task_id:"b",risk:"<script>Tests</script>"}]}},
   {id:"discover",output:{task_results:[{task_id:"a",status:"checked"},{task_id:"b",status:"incomplete",reason:"Budget exhausted"}]}},
   {id:"verify",status:"succeeded"}]};
 const html=reviewScopeDetails(run);
 assert.match(html,/审查范围与局限/);
 assert.doesNotMatch(html,/8 条记录|<script>|<details[^>]*open/);
 assert.match(html,/1 \/ 2 项有完成记录/);
 assert.match(html,/Budget exhausted/);
 assert.match(html,/执行验证：未运行测试或最小复现/);
 assert.match(html,/各阶段原始说明/);
 assert.match(html,/Scope note 7/);
 const executed=reviewScopeDetails(run,[{review_run_id:"run",mode:"existing_tests",status:"incomplete"}]);
 assert.match(executed,/项目已有测试：验证未完成/);
 assert.doesNotMatch(executed,/执行验证：未运行测试/);
});

test("deep stage content is escaped and collapsed by default",()=>{
 const html=deepReviewDetails({stages:[{id:"verify",status:"incomplete",error:"<script>bad</script>"}],
  candidate_findings:[{candidate_id:"x",title:"<img>",description:"pending"}]});
 assert.doesNotMatch(html,/<script>|<img>|<details[^>]*open/);
 assert.match(html,/&lt;script&gt;/);
 assert.match(html,/未完成复核/);
});
const run={id:"r1",status:"succeeded",change_id:"c1",reviewer_version_id:"api"};
const ctx=versions=>({run,state:{data:{runs:[run],changes:[{id:"c1",title:"test"}],dataset_versions:versions,
reviewer_versions:[{id:"api",config:{kind:"openai_compatible",name:"deepseek"}},
{id:"cli",config:{kind:"codex_cli",name:"Codex CLI"}},
{id:"deleted",deleted_at:"today",config:{kind:"openai_compatible",name:"Archived"}}]}}});
test("new review has an optional per-run budget with defaults preserved",()=>{
 const form=formDefinition("new-run",ctx([]));
 assert.match(form.html,/时间预算（选填）/);
 assert.match(form.html,/name="timeout_minutes" type="number" value=""/);
 assert.match(form.html,/1–120 分钟/);
 assert.match(form.html,/各阶段按比例调整/);
 assert.match(form.html,/自动读取代码快照中的 AGENTS.md/);
 assert.doesNotMatch(form.html,/knowledge_version_id|项目资料（选填）/);
 const experiment=formDefinition("new-experiment",ctx([]));
 assert.doesNotMatch(experiment.html,/knowledge_version_ids|增加项目资料对照/);
});
test("scoring requires a frozen version containing this change",()=>{
 for(const versions of [[],[{id:"unrelated",samples:[{change_id:"c2"}]}]]) {
  const form=formDefinition("score-run",ctx(versions));
  assert.equal(form.disabled,true);
  assert.match(form.html,/请先审核样本并冻结数据集/);
 }
 const form=formDefinition("score-run",ctx([{id:"v1",name:"bench",version:"1",samples:[{change_id:"c1"}]}]));
 assert.equal(form.disabled,false);
 assert.match(form.html,/value="v1"/);
});
test("Judge options contain only active API integrations and explain unmatched findings",()=>{
 const form=formDefinition("score-run",ctx([]));
 const options=form.html.split('name="judge_reviewer_version_id"')[1];
 assert.match(options,/deepseek/);
 assert.doesNotMatch(options,/Codex CLI|Archived/);
 assert.match(options,/未匹配不代表误报/);
});

test("candidate review asks only for a decision and optional note",()=>{
 const candidate={id:"c",status:"pending",reason:"",finding:{title:"A finding",path:"src/Test.java",start_line:3,description:"Details",evidence:[{path:"src/Test.java",start_line:3,reason:"Evidence"}]}};
 const form=formDefinition("judge-candidate",{state:{data:{}},candidate});
 assert.match(form.html,/审核备注（选填）/);
 assert.match(form.html,/name="status"/);
 assert.match(form.html,/name="reason"/);
 assert.doesNotMatch(form.html,/name="(?:path|side|start_line|end_line|title|ep_0)"/);
});

test("merge offers only confirmed target opinions",()=>{
 const finding={path:"f.java",side:"head",title:"test",description:"detail",start_line:1};
 const candidate={id:"source",finding,status:"pending"};
 const sample={candidates:[candidate,...["confirmed","pending","rejected","uncertain"].map(status=>({id:status,status,finding}))]};
 const form=formDefinition("merge-candidates",{state:{data:{}},sample,candidate});
 assert.match(form.html,/value="confirmed"/);
 for(const status of ["pending","rejected","uncertain"])assert.ok(!form.html.includes('value="'+status+'"'));
 sample.candidates=sample.candidates.filter(c=>c.status!=="confirmed");
 assert.equal(formDefinition("merge-candidates",{state:{data:{}},sample,candidate}).disabled,true);
});

test("complete review requires no input and still blocks pending opinions",()=>{
 const ctx={state:{data:{}},sample:{candidates:[{status:"confirmed"}]}};
 const form=formDefinition("mark-reviewed",ctx);
 assert.equal(form.disabled,false);assert.doesNotMatch(form.html,/<input|<textarea|<select/);
 ctx.sample.candidates.push({status:"pending"});
 assert.equal(formDefinition("mark-reviewed",ctx).disabled,true);
});
