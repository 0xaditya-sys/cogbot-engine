// Exercise the actual platform archive through the downloader without replacing the running app.
const fs=require("node:fs"), os=require("node:os"), path=require("node:path"), assert=require("node:assert/strict");
const {createHash}=require("node:crypto");
const updates=require("../desktop_app/updates.cjs");
async function verify(){
  const [name]=updates.target();
  const archive=path.resolve(name);
  const root=fs.mkdtempSync(path.join(os.tmpdir(),"Cogbot updater "));
  const hash=createHash("sha256");
  for await(const chunk of fs.createReadStream(archive)) hash.update(chunk);
  const asset={name,size:fs.statSync(archive).size,digest:"sha256:"+hash.digest("hex")};
  const version=require("../desktop_app/package.json").version;
  global.fetch=async url=>{
    if(url.endsWith("/releases/latest"))
      return {url,ok:true,json:async()=>({tag_name:"v"+version,assets:[asset]})};
    assert.ok(url.endsWith("/v"+version+"/"+name));
    return {url,ok:true,body:fs.createReadStream(archive)};
  };
  try{
    assert.equal(await updates.check(root,"0.18.0"),version);
    assert.ok(updates.installed(root,version,"0.18.0"));
    assert.equal(await updates.check(root,version),null);
    console.log("Verified staged update with actual "+name);
  } finally {fs.rmSync(root,{recursive:true,force:true,maxRetries:5,retryDelay:200});}
}
verify().catch(e=>{console.error(e);process.exitCode=1;});
