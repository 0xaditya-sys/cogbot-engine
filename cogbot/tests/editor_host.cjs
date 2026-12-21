const assert=require("node:assert/strict");
const vscode=require("vscode");
exports.run=async()=>{
  const ext=vscode.extensions.getExtension("0xaditya-sys.cogbot");
  assert.ok(ext);
  await ext.activate();
  const commands=await vscode.commands.getCommands(true);
  for(const name of ["edit","inline","explain","ask"]) assert.ok(commands.includes("cogbot."+name));
  console.log("Activated Cogbot in the VS Code extension host.");
};
