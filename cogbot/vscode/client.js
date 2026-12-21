"use strict";
const {spawn}=require("node:child_process");
const path=require("node:path");
const os=require("node:os");
const fs=require("node:fs");
const readline=require("node:readline");

function launch(binary) {
  const home=os.homedir(), win=process.platform==="win32";
  if (binary && !path.isAbsolute(binary)) throw Error("Choose an absolute Cogbot executable path.");
  const managed=path.join(home,".local","bin","cogbot");
  const command=binary || (win?process.env.ComSpec:fs.existsSync(managed)?managed:"cogbot");
  const args=win&&!binary?["/d","/c","cogbot.cmd","acp","--lite"]:["acp","--lite"];
  return spawn(command,args,{cwd:home,windowsHide:true,env:{...process.env,PYTHONUTF8:"1"},stdio:["pipe","pipe","pipe"]});
}

async function request({binary,cwd,text,mode,permission,progress,token}) {
  const child=launch(binary);
  child.stderr.resume();
  let seq=0, answer="", sessionId, stopped=false;
  const pending=new Map();
  const send=body=>{if(!stopped) child.stdin.write(JSON.stringify({jsonrpc:"2.0",...body})+"\n");};
  function fail(error) {
    if (stopped) return;
    stopped=true;
    for (const p of pending.values()) p.reject(error);
    pending.clear();
    child.stdin.end();
    child.kill();
  }
  function call(method,params){
    return new Promise((resolve,reject)=>{
      if (stopped) return reject(Error("Cogbot stopped."));
      pending.set(++seq,{resolve,reject});
      send({id:seq,method,params});
    });
  }
  child.on("error",()=>fail(Error("Cannot launch Cogbot. Install the CLI or configure cogbot.executable.")));
  child.stdin.on("error",()=>fail(Error("Cogbot input closed.")));
  child.on("exit",()=>fail(Error("Agent closed. Check cogbot --version and cogbot setup.")));
  const timeout=setTimeout(()=>fail(Error("Cogbot timed out.")),900000);
  const cancel=token?.onCancellationRequested(()=>{
    if (sessionId) send({method:"session/cancel",params:{sessionId}});
    fail(Error("Cancelled."));
  });
  readline.createInterface({input:child.stdout}).on("line",async line=>{
    try {
      const msg=JSON.parse(line);
      if (!msg.method) {
        const p=pending.get(msg.id);
        pending.delete(msg.id);
        if (msg.error) p?.reject(Error(msg.error.message)); else p?.resolve(msg.result);
      } else if (msg.params.sessionId===sessionId && msg.method==="session/update") {
        const u=msg.params.update;
        if (u.sessionUpdate==="agent_message_chunk") answer+=u.content.text;
        if (u.title) progress?.(u.title);
      } else if (msg.method==="session/request_permission") {
        const ok=mode==="code" && sessionId && msg.params.sessionId===sessionId &&
          await permission(msg.params.toolCall);
        send({id:msg.id,result:{outcome:{outcome:"selected",optionId:ok?"apply":"reject"}}});
      }
    } catch(err){fail(err);}
  });
  try {
    await call("initialize",{protocolVersion:1,clientCapabilities:{}});
    sessionId=(await call("session/new",{cwd,mcpServers:[]})).sessionId;
    const response=await call("session/prompt",{sessionId,prompt:[{type:"text",text}],_meta:{cogbotMode:mode}});
    if(response.stopReason!=="end_turn") throw Error("Request cancelled.");
    return answer;
  } finally {
    clearTimeout(timeout);
    cancel?.dispose();
    fail(Error("Request completed."));
  }
}
module.exports={request};
