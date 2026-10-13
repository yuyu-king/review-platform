/* Browser-only save fixture: verifies inline adjudication without modifying user data. */
const {chromium}=require(process.env.REVIEWLAB_PLAYWRIGHT||"playwright");
const assert=require("node:assert/strict");
(async()=>{
 const browser=await chromium.launch({headless:true,executablePath:process.env.REVIEWLAB_BROWSER});
 try {
  const page=await browser.newPage();
  const origin=process.env.REVIEWLAB_URL||"http://localhost:4317";
  const response=await page.request.get(origin+"/api/state");
  const fixture=await response.json();
  const run=fixture.data.runs.find(r=>r.status==="succeeded"&&r.purpose==="annotation"&&r.findings.length);
  assert.ok(run,"requires a completed prelabel run with candidates");
  const sample=fixture.data.samples.find(s=>s.change_id===run.change_id);
  const candidate=sample.candidates.find(c=>c.source_run_ids.includes(run.id));
  assert.ok(candidate);
  let submitted=false;
  await page.route("**/api/state",route=>route.fulfill({json:fixture}));
  await page.route("**/api/samples/"+sample.id+"/annotations",async route=>{
   const payload=route.request().postDataJSON();
   assert.equal(payload.candidate_id,candidate.id);
   assert.equal(payload.expected_revision,sample.revision);
   assert.equal(payload.status,"confirmed");
   assert.equal(payload.reason,"Browser-only inline audit verification");
   candidate.status="confirmed";candidate.reason=payload.reason;sample.revision++;
   submitted=true;await route.fulfill({json:{data:sample}});
  });
  const url=origin+"/#/run/"+run.id;
  await page.goto(url);
  await page.locator("#run-findings").waitFor();
  assert.equal(page.url(),url);
  await page.getByRole("button",{name:"备注",exact:true}).first().click();
  const dialog=page.locator("dialog[open]");
  await dialog.locator('[name="status"]').selectOption("confirmed");
  await dialog.locator('[name="reason"]').fill("Browser-only inline audit verification");
  await dialog.getByRole("button",{name:"保存判断",exact:true}).click();
  await dialog.waitFor({state:"hidden"});
  await page.locator(".audit-note summary").first().click();
  await page.getByText("Browser-only inline audit verification",{exact:true}).waitFor();
  assert.equal(page.url(),url);assert.ok(submitted);
  console.log("Inline prelabel audit opens and saves on the run page; real annotations unchanged.");
 } finally {await browser.close();}
})().catch(e=>{console.error(e);process.exit(1)});
