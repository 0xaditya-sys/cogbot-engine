const {runTests}=require("@vscode/test-electron");
const path=require("node:path");
runTests({extensionDevelopmentPath:path.resolve("cogbot/vscode"),extensionTestsPath:path.resolve("cogbot/tests/editor_host.cjs"),
  launchArgs:["--disable-extensions","--disable-workspace-trust","--no-sandbox","--disable-gpu"]})
  .catch(err=>{console.error(err);process.exitCode=1;});
