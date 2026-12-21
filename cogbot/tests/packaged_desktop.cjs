// Run the actual extracted Windows app on the CI worker, including its bundled engine.
const { _electron: electron } = require("playwright");
const path = require("node:path");
const fs = require("node:fs");
const os = require("node:os");
const assert = require("node:assert/strict");

(async () => {
  const base=fs.mkdtempSync(path.join(os.tmpdir(),"Cogbot test "));
  const folder=path.join(base,"Atlas");
  fs.mkdirSync(folder);
  fs.writeFileSync(path.join(folder,"sample.py"),"print('hello')\n");
  fs.mkdirSync("captures",{recursive:true});
  const executablePath=path.resolve(process.argv[2]);
  const desktop=await electron.launch({
    executablePath, args:["--project="+folder,"--user-data-dir="+path.join(base,"profile")],
    timeout:60000,env:{...process.env,COGBOT_MODEL:"qwen3-coder",COGBOT_PROVIDER:"local"}
  });
  try {
    const page=await desktop.firstWindow({timeout:60000});
    page.setDefaultTimeout(15000);
    const errors=[];
    page.on("pageerror",e=>errors.push(e.message));
    await page.locator("#root").filter({hasText:"Atlas"}).waitFor();
    assert.equal(await page.evaluate(()=>typeof require),"undefined");
    assert.equal(await page.evaluate(()=>typeof window.Terminal),"function");
    assert.equal(await page.evaluate(()=>window.cogbotDesktop.platform),process.platform);
    assert.equal(await desktop.evaluate(({app})=>app.isPackaged),true);
    assert.equal(await desktop.evaluate(({app})=>app.getVersion()),"0.17.0");
    await page.screenshot({animations:"disabled",path:"captures/windows.png"});
    await page.keyboard.press("Control+Equal");
    await page.waitForFunction(async()=> (await window.cogbotDesktop.recent()).zoom>1);
    await page.keyboard.press("Control+0");
    await page.waitForFunction(async()=> (await window.cogbotDesktop.recent()).zoom===1);
    await page.keyboard.press("Control+b");
    await page.waitForFunction(()=>document.querySelector("#side").inert);
    await page.keyboard.press("Control+b");
    await page.waitForFunction(()=>!document.querySelector("#side").inert);
    await page.keyboard.press("Control+,");
    await page.locator("#pointer").check();
    await page.locator("#opt-notify").uncheck();
    await page.waitForFunction(async()=>!(await window.cogbotDesktop.preferences()).notify);
    assert.equal(await page.evaluate(async()=>(await window.cogbotDesktop.preferences()).automatic),false);
    await page.waitForFunction(async()=> (await window.cogbotDesktop.recent()).pointer);
    await page.keyboard.press("Escape");
    assert.equal(await page.locator("#send").evaluate(el=>getComputedStyle(el).cursor),"pointer");
    await page.evaluate(()=>window.cogbotDesktop.taskState(1,false));
    await desktop.evaluate(({BrowserWindow})=>BrowserWindow.getAllWindows()[0].close());
    assert.equal(await desktop.evaluate(({BrowserWindow})=>BrowserWindow.getAllWindows()[0].isVisible()),false);
    await page.evaluate(()=>window.cogbotDesktop.taskState(0,true));
    assert.equal(await desktop.evaluate(({BrowserWindow})=>BrowserWindow.getAllWindows()[0].isVisible()),true);
    const server=require("node:http").createServer((req,res)=>{
      res.setHeader("Content-Type","text/html");
      res.end("<title>Testing</title><h1>Local preview</h1><script>console.error('sample error')</script>");
    });
    await new Promise(resolve=>server.listen(0,"127.0.0.1",resolve));
    try {
      await page.locator("[data-tab=preview]").click();
      await page.locator("#address").fill("http://127.0.0.1:"+server.address().port);
      await page.locator("[data-act=loadPreview]").click();
      await page.locator("#previewStatus").filter({hasText:"HTTP 200"}).waitFor();
      const preview=await desktop.evaluate(async({webContents})=>{
        const wc=webContents.getAllWebContents().find(c=>c.getTitle()==="Testing");
        return wc.executeJavaScript("[document.body.innerText,typeof window.cogbotDesktop,typeof require]");
      });
      assert.deepEqual(preview,["Local preview","undefined","undefined"]);
      await page.locator("#address").fill("https://example.invalid");
      await page.locator("[data-act=loadPreview]").click();
      await page.locator("#previewStatus").filter({hasText:"local HTTP"}).waitFor();
      await page.locator("[data-tab=preview]").click();
    } finally { server.close(); }
    await page.keyboard.press("Control+p");
    await page.locator("#filter").fill("sample");
    await page.keyboard.press("Enter");
    await page.locator("#editor").waitFor();
    assert.equal(await page.locator("#editor").inputValue(),"print('hello')\n");
    await page.locator("#editor").fill("print('staged')\n");
    await page.keyboard.press("Control+s");
    await page.locator("#file .pass").waitFor();
    assert.equal(fs.readFileSync(path.join(folder,"sample.py"),"utf8"),"print('hello')\n");
    await page.locator("header [data-tab=changes]").click();
    await page.locator(".fileDiff").waitFor();
    await page.locator("[data-act=splitView]").click();
    await page.locator(".compare .plus").waitFor();
    await page.locator(".pickHunk").check();
    await page.locator("[data-act=reject]").click();
    await page.locator(".fileDiff").waitFor({state:"detached"});
    await page.locator("[data-act=reviewUndo]").click();
    await page.locator(".fileDiff .plus").first().click();
    await page.locator("#feedback").fill("Keep the existing output format.");
    await page.locator("[data-act=saveNote]").click();
    await page.locator(".reviewNote").waitFor();
    await page.locator("[data-act=tests]").click();
    await page.locator("#dialog summary").click();
    await page.locator("#reviewModel").fill("local-reviewer");
    await page.locator("#rounds").fill("6");
    await page.locator("#testCommand").fill("python -m unittest discover");
    await page.locator("[data-act=saveTests]").click();
    await page.locator("[data-act=verify]").waitFor();
    await page.screenshot({animations:"disabled",path:"captures/windows-review.png"});
    await page.locator("[data-act=discard]").click();
    await page.locator("[data-act=confirm]").click();
    await page.locator(".fileDiff").waitFor({state:"detached"});
    await page.keyboard.press("Control+p");
    await page.locator("#filter").fill("sample");
    await page.keyboard.press("Enter");
    await page.locator("[data-act=moveFile]").click();
    await page.locator("#toPath").fill("lib/renamed.py");
    await page.locator("[data-act=changePath]").click();
    await page.locator(".fileDiff").filter({hasText:"Deleted"}).waitFor();
    assert.equal(await page.locator(".fileDiff").count(),2);
    assert.ok(!fs.existsSync(path.join(folder,"lib","renamed.py")));
    await page.locator("[data-act=discard]").click();
    await page.locator("[data-act=confirm]").click();
    await page.waitForFunction(()=>document.querySelectorAll(".fileDiff").length===0);
    assert.equal(fs.readFileSync(path.join(folder,"sample.py"),"utf8"),"print('hello')\n");
    assert.ok(!fs.existsSync(path.join(folder,"lib","renamed.py")));
    assert.deepEqual(errors,[]);
    console.log("The extracted desktop app opened Atlas, staged a proposal and discarded it.");
  } finally {
    await desktop.close();
    fs.rmSync(base,{recursive:true,force:true,maxRetries:4});
  }
})().catch(e=>{console.error(e.message.replace(/http:\S+/g,"workspace"));process.exitCode=1;});
