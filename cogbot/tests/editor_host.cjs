const assert=require("node:assert/strict");
const vscode=require("vscode");
const http=require("node:http");
const {once}=require("node:events");
const path=require("node:path"), fs=require("node:fs");
exports.run=async()=>{
  const ext=vscode.extensions.getExtension("0xaditya-sys.cogbot");
  assert.ok(ext);
  await ext.activate();
  const commands=await vscode.commands.getCommands(true);
  for(const name of ["edit","inline","explain","ask"]) assert.ok(commands.includes("cogbot."+name));
  console.log("Activated Cogbot in the VS Code extension host.");
  const seen=[];
  const server=http.createServer(async(req,res)=>{
    let body="";
    for await (const bytes of req) body+=bytes;
    const messages=JSON.parse(body).messages;
    seen.push(messages.at(-1).content);
    res.setHeader("content-type","application/json");
    res.end(JSON.stringify({choices:[{message:{role:"assistant",content:seen.length===1?"42":"Use a number here."},finish_reason:"stop"}]}));
  }).listen(0,"127.0.0.1");
  await once(server,"listening");
  const diagnostics=vscode.languages.createDiagnosticCollection("cogbot-test");
  try {
    const dir=vscode.workspace.workspaceFolders[0].uri.fsPath;
    const config=path.join(process.env.COGBOT_TEST_HOME,".cogbot");
    fs.mkdirSync(config,{recursive:true});
    fs.writeFileSync(path.join(config,"settings.json"),JSON.stringify({provider:"local",model:"test",port:server.address().port}));
    const doc=await vscode.workspace.openTextDocument(path.join(dir,"sample.py"));
    const ed=await vscode.window.showTextDocument(doc);
    const pos=new vscode.Position(0,8);
    ed.selection=new vscode.Selection(pos,pos);
    await vscode.commands.executeCommand("cogbot.inline");
    assert.match(seen[0],/value = <CURSOR>/);
    diagnostics.set(doc.uri,[new vscode.Diagnostic(doc.lineAt(0).range,"Missing numeric value")]);
    await new Promise(r=>setTimeout(r,500));
    await vscode.commands.executeCommand("cogbot.explain");
    assert.match(seen[1],/Missing numeric value/);
    console.log("Editor inline and diagnostic requests passed against a local model fixture.");
  } finally {diagnostics.dispose();server.close();}
};
