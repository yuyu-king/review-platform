/* All state belongs to the disposable browser fixture; no real model calls. */
const {chromium}=require(process.env.REVIEWLAB_PLAYWRIGHT||"playwright");
const fs=require("node:fs"),path=require("node:path"),assert=require("node:assert/strict");
(async()=>{
 const fixture=JSON.parse(fs.readFileSync(path.join(__dirname,"../.verification/browser-fixture.json"),"utf8"));
 assert.ok(fixture.deep_run_id,"Start browser_fixture with REVIEWLAB_DEEP_FIXTURE=1");
 const browser=await chromium.launch({headless:true,executablePath:process.env.REVIEWLAB_BROWSER});
 try{
  const page=await browser.newPage({viewport:{width:1100,height:800}}),errors=[];
  page.on("pageerror",e=>errors.push(e.message));
  await page.goto(fixture.url+"/#/run/"+fixture.deep_run_id);
  await page.locator(".finding-card").waitFor();
  const stages=page.locator("details").filter({has:page.locator("summary",{hasText:"审查阶段与候选记录"})}).first();
  assert.equal(await stages.getAttribute("open"),null);
  await page.getByText("审查阶段与候选记录",{exact:true}).click();
  for(const title of ["理解变更 · 完成","探索与发现 · 完成","独立复核 · 完成","合并与输出 · 完成"]){
   assert.equal(await page.getByText(title,{exact:true}).isVisible(),true);
  }
  await page.getByText("审查阶段与候选记录",{exact:true}).click();
  await page.screenshot({path:path.join(__dirname,"../.verification/deep-review.png"),fullPage:true});
  await page.goto(fixture.url+"/#/sample/"+fixture.sample_id);
  await page.locator('[data-action="prelabel"]').first().click();
  const dialog=page.locator("dialog[open]");
  assert.equal(await dialog.locator('[name="strategy_id"]').inputValue(),"baseline-v1");
  await dialog.locator('[name="strategy_id"]').selectOption("deep-java-v1");
  await page.keyboard.press("Escape");
  await page.setViewportSize({width:390,height:844});
  await page.goto(fixture.url+"/#/run/"+fixture.deep_run_id);
  await page.locator(".finding-card").waitFor();
  assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
  assert.deepEqual(errors,[]);
  console.log("PASS: deep stages folded, all stages visible on demand, baseline default, Java optional, mobile fits");
 }finally{await browser.close();}
})().catch(error=>{console.error(error);process.exit(1)});
