// Drive the real extension transport and CLI against deterministic HTTP tool calls.
const {request}=require("../vscode/client");
const assert=require("node:assert/strict");
const fs=require("node:fs"),os=require("node:os"),path=require("node:path");
const http=require("node:http");
const {once}=require("node:events");
async function main(){
  const home=fs.mkdtempSync(path.join(os.tmpdir(),"cogbot editor "));
  const cwd=path.join(home,"project"), binary=path.join(home,"cogbot");
  fs.mkdirSync(cwd);
  const a=path.join(cwd,"a.py"), b=path.join(cwd,"b.py");
  fs.writeFileSync(a,"A = 1\n");fs.writeFileSync(b,"B = 1\n");
  fs.writeFileSync(binary,'#!/bin/sh\nexec python3 -I "' +path.resolve("cogbot/start.py")+'" "$@"\n',{mode:0o700});
  const server=http.createServer(async(req,res)=>{
    let body="";
    for await (const data of req) body+=data;
    const {messages,tools}=JSON.parse(body);
    const last=messages.at(-1);
    const code=tools.some(t=>t.function.name==="cog_edit");
    const message=code&&last.role==="user"?{role:"assistant",content:null,tool_calls:["a","b"].map((key,i)=>({
      id:"change"+i,type:"function",function:{name:"cog_edit",arguments:JSON.stringify({path:key+".py",old:"1",new:"2"})}
    }))}:{role:"assistant",content:code?"Proposal ready.":"hello from ACP"};
    res.setHeader("content-type","application/json");
    res.end(JSON.stringify({choices:[{message,finish_reason:"stop"}]}));
  }).listen(0,"127.0.0.1");
  await once(server,"listening");
  try {
    process.env.HOME=home;
    process.env.COGBOT_PROVIDER="local";process.env.COGBOT_MODEL="test";
    fs.mkdirSync(path.join(home,".cogbot"));
    fs.writeFileSync(path.join(home,".cogbot","settings.json"),JSON.stringify({provider:"local",model:"test",port:server.address().port}));
    const opts={cwd,binary,text:"Please change both files."};
    assert.equal(await request({...opts,mode:"plan"}),"hello from ACP");
    for (const allow of [false,true]){
      let called=0;
      const result=await request({...opts,mode:"code",permission:async call=>{
        called++;
        assert.equal(fs.readFileSync(a,"utf8"),"A = 1\n");
        assert.deepEqual(call.content.map(c=>c.newText),["A = 2\n","B = 2\n"]);
        return allow;
      }});
      assert.equal(called,1);
      assert.match(result,allow?/Applied/:/Discarded/);
      assert.equal(fs.readFileSync(a,"utf8"),allow?"A = 2\n":"A = 1\n");
      assert.equal(fs.readFileSync(b,"utf8"),allow?"B = 2\n":"B = 1\n");
    }
    console.log("VS Code transport and ACP multi-file refusal and approval passed.");
  } finally {server.close();fs.rmSync(home,{recursive:true,force:true});}
}
main().catch(e=>{console.error(e);process.exitCode=1;});
