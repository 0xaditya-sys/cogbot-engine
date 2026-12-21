"use strict";
// Portable installations stay intact. An opted-in launcher can hand off to a
// newer, separately installed release after checking its digest and engine.
const fs=require("node:fs");
const path=require("node:path");
const {createHash}=require("node:crypto");
const {execFile}=require("node:child_process");
const execute=require("node:util").promisify(execFile);
const {pipeline}=require("node:stream/promises");
const repo="0xaditya-sys/cogbot-engine";
const targets={
  "win32-x64":["Cogbot-Windows-x64.zip","Cogbot/Cogbot.exe","Cogbot/resources/engine/CogbotEngine.exe"],
  "linux-x64":["Cogbot-Linux-x64.tar.gz","Cogbot/Cogbot","Cogbot/resources/engine/CogbotEngine"],
  "darwin-arm64":["Cogbot-macOS-arm64.zip","Cogbot.app/Contents/MacOS/Cogbot","Cogbot.app/Contents/Resources/engine/CogbotEngine"]
};
function newer(a,b) {
  const version=/^\d{1,6}\.\d{1,6}\.\d{1,6}$/;
  if (!version.test(a)||!version.test(b)) return false;
  const x=a.split(".").map(Number),y=b.split(".").map(Number);
  return (x[0]-y[0]||x[1]-y[1]||x[2]-y[2])>0;
}
function target(platform=process.platform,arch=process.arch){
  return targets[platform+"-"+arch];
}
function installed(root,version,current) {
  if (!target()||!newer(version,current)) return null;
  const folder=path.join(root,version);
  const exe=path.join(folder,target()[1]);
  try {
    if (fs.lstatSync(folder).isSymbolicLink()||!fs.statSync(exe).isFile()||
        !fs.realpathSync(exe).startsWith(fs.realpathSync(folder)+path.sep)||
        fs.readFileSync(path.join(folder,"verified"),"utf8")!==version) return null;
    return exe;
  } catch {return null;}
}
async function get(url,timeout){
  const response=await fetch(url,{signal:AbortSignal.timeout(timeout),headers:{"User-Agent":"Cogbot-desktop"}});
  if (!response.ok||!response.url.startsWith("https://")) throw Error("GitHub download unavailable.");
  return response;
}
async function download(body,dest,asset) {
  const hash=createHash("sha256");
  let count=0;
  if (!/^sha256:[a-f0-9]{64}$/.test(asset.digest)||!Number.isSafeInteger(asset.size)||asset.size>600000000)
    throw Error("Invalid release asset metadata.");
  await pipeline(body,async function*(chunks){
    for await(const bytes of chunks){
      count+=bytes.length;
      if(count>asset.size) throw Error("Unexpected download size.");
      hash.update(bytes);
      yield bytes;
    }
  },fs.createWriteStream(dest,{flags:"wx",mode:0o600}));
  if(count!==asset.size || "sha256:"+hash.digest("hex")!==asset.digest) throw Error("Release checksum mismatch.");
}
async function check(root,current) {
  if(!target()) throw Error("No package for this architecture.");
  const [name,exe,engine]=target();
  const data=await (await get("https://api.github.com/repos/"+repo+"/releases/latest",12000)).json();
  const tag=data.tag_name, version=tag?.slice(1);
  if(data.draft||data.prerelease||!tag?.startsWith("v")||!newer(version,current)) return null;
  if(installed(root,version,current)) return version;
  const asset=data.assets.find(a=>a.name===name);
  if(!asset) throw Error("Missing desktop package.");
  fs.mkdirSync(root,{recursive:true,mode:0o700});
  const tmp=fs.mkdtempSync(path.join(root,"incoming-"));
  try {
    const archive=path.join(tmp,name),dir=path.join(tmp,"app");
    fs.mkdirSync(dir);
    const response=await get("https://github.com/"+repo+"/releases/download/"+tag+"/"+name,300000);
    await download(response.body,archive,asset);
    const opts={timeout:180000,windowsHide:true,cwd:tmp};
    if (process.platform==="darwin") await execute("/usr/bin/ditto",["-x","-k",archive,dir],opts);
    else await execute(process.platform==="win32"?path.join(process.env.SystemRoot,"System32","tar.exe"):"/usr/bin/tar",
                       ["-xf",archive,"-C",dir],opts);
    const test=await execute(path.join(dir,engine),["--version"],opts);
    if(test.stdout.trim()!=="Cogbot "+version||!fs.statSync(path.join(dir,exe)).isFile())
      throw Error("The extracted version did not pass verification.");
    fs.writeFileSync(path.join(dir,"verified"),version);
    fs.renameSync(dir,path.join(root,version));
    return version;
  } finally {fs.rmSync(tmp,{recursive:true,force:true});}
}
module.exports={newer,target,installed,download,check};
