const {test}=require("node:test");
const assert=require("node:assert/strict");
const fs=require("node:fs"), os=require("node:os"), path=require("node:path");
const {Readable}=require("node:stream");
const {createHash}=require("node:crypto");
const u=require("../desktop_app/updates.cjs");
test("select stable upgrades and skip rollbacks or unknown targets",()=>{
  assert.ok(u.newer("0.18.0","0.17.9"));
  for(const v of ["0.16.0","0.17.9","0.17.10-beta","../0.18.0"]) assert.ok(!u.newer(v,"0.17.9"));
  assert.equal(u.target("linux","arm64"),undefined);
});
test("verify streamed update bytes and refuse a corrupted or truncated package",async t=>{
  const folder=fs.mkdtempSync(path.join(os.tmpdir(),"update-test"));
  t.after(()=>fs.rmSync(folder,{recursive:true,force:true}));
  const data=Buffer.from("package"), asset={size:data.length,digest:"sha256:"+createHash("sha256").update(data).digest("hex")};
  const download=text=>u.download(Readable.from([Buffer.from(text)]),path.join(folder,text),asset);
  await download("package");
  for (const bad of ["corrupt","bad","too_long"]) await assert.rejects(download(bad));
  const version="0.18.0", exe=path.join(folder,version,u.target()[1]);
  fs.mkdirSync(path.dirname(exe),{recursive:true});
  fs.writeFileSync(exe,"");
  assert.equal(u.installed(folder,version,"0.17.0"),null);
  fs.writeFileSync(path.join(folder,version,"verified"),version);
  assert.equal(u.installed(folder,version,"0.17.0"),exe);
});
