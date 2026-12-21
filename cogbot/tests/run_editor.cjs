const {runTests}=require("@vscode/test-electron");
const path=require("node:path"), os=require("node:os"), fs=require("node:fs");
const home=fs.mkdtempSync(path.join(os.tmpdir(),"cogbot-editor-"));
const repo=path.join(home,"fixture");
fs.mkdirSync(repo);
fs.writeFileSync(path.join(repo,"sample.py"),"value = \n");
fs.writeFileSync(path.join(home,"cogbot"),'#!/bin/sh\nexport HOME="$COGBOT_TEST_HOME"\nexec python3 -I "' +path.resolve("cogbot/start.py")+'" "$@"\n',{mode:0o700});
runTests({extensionDevelopmentPath:path.resolve("cogbot/vscode"),extensionTestsPath:path.resolve("cogbot/tests/editor_host.cjs"),
  extensionTestsEnv:{PATH:home+path.delimiter+process.env.PATH,COGBOT_TEST_HOME:home,COGBOT_PROVIDER:"local",COGBOT_MODEL:"test"},
  launchArgs:[repo,"--disable-extensions","--disable-workspace-trust","--no-sandbox","--disable-gpu"]})
  .catch(err=>{console.error(err);process.exitCode=1;})
  .finally(()=>fs.rmSync(home,{recursive:true,force:true}));
