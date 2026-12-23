"use strict";
const $ = id => document.getElementById(id);
const esc = value => String(value ?? "").replace(/[&<>"']/g, ch =>
  ({"&":"&amp;", "<":"&lt;", ">":"&gt;", '"':"&quot;", "'":"&#39;"})[ch]);
const icons = {
  globe:"M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M2 12h20M12 2q-8 10 0 20 8-10 0-20",
  forward:"M4 12h16m-7-7 7 7-7 7",
  check:"m4 12 5 5 11-11", thread:"M20 15a3 3 0 0 1-3 3H9l-5 4V6a3 3 0 0 1 3-3h10a3 3 0 0 1 3 3z",
  compose:"M12 4H6a3 3 0 0 0-3 3v11a3 3 0 0 0 3 3h11a3 3 0 0 0 3-3v-6M18 3a2 2 0 0 1 3 3l-10 10-4 1 1-4z",
  addFolder:"M10 19H5a2 2 0 0 1-2-2V6q0-2 2-2h5l2 3h7q2 0 2 2v2M17 13v8m-4-4h8",
  filter:"M3 6h18M6 12h12M9 18h6",commit:"M2 12h5m10 0h5M7 12a5 5 0 1 1 10 0 5 5 0 0 1-10 0",
  files:"M8 16V3h8l4 4v9zM8 8H4v13h12v-5M15 3v5h5",local:"M3 5h18v12H3zM8 21h8m-4-4v4",
  shield:"M12 2 4 5v6c0 5 3 8 8 11 5-3 8-6 8-11V5zM9 12l2 2 4-5",
  panel:"M4 4h16q2 0 2 2v12q0 2-2 2H4q-2 0-2-2V6q0-2 2-2M9 4v16",
  split:"M4 4h16q2 0 2 2v12q0 2-2 2H4q-2 0-2-2V6q0-2 2-2M15 4v16",
  plus:"M12 5v14M5 12h14", close:"M6 6l12 12M6 18 18 6", back:"M20 12H4m7-7-7 7 7 7",
  up:"M12 20V4m-7 7 7-7 7 7", down:"m6 9 6 6 6-6",
  folder:"M3 6q0-2 2-2h5l3 3h6q2 0 2 2v9q0 2-2 2H5q-2 0-2-2z",
  layers:"m12 3 10 5-10 5L2 8zM2 12l10 5 10-5M2 16l10 5 10-5",
  diff:"M5 3h14q2 0 2 2v14q0 2-2 2H5q-2 0-2-2V5q0-2 2-2M9 9h6m-3-3v6m-3 4h6",
  branch:"M6 3v12m0 6a3 3 0 1 0 0-6 3 3 0 1 0 0 6M18 9a3 3 0 1 0 0-6 3 3 0 1 0 0 6M18 9q0 8-9 9",
  github:"M9 22v-3q-4 1-5-2l-1-1m12 6v-4q0-1-1-2c5-.5 7-3 7-7q0-2-2-4 1-2 0-4-2 0-4 2-3-1-6 0Q7 1 5 1q-1 2 0 4-2 2-2 4 0 6 7 7-1 1-1 3",
  chart:"M4 20V11m7 9V4m8 16V8", settings:"M4 7h5m6 0h5M4 17h9m6 0h1M9 7a3 3 0 1 0 6 0 3 3 0 1 0-6 0M13 17a3 3 0 1 0 6 0 3 3 0 1 0-6 0",
  terminal:"m4 5 7 7-7 7m9 0h7", trash:"M3 6h18M9 6V3h6v3M6 6l1 15h10l1-15M10 10v7m4-7v7",
  search:"M18 10a8 8 0 1 1-16 0 8 8 0 1 1 16 0m-2 6 6 6",
  compass:"M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M16 8l-3 6-5 2 3-6z",
  issue:"M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M14 12a2 2 0 1 1-4 0 2 2 0 1 1 4 0",
  code:"m7 6-6 6 6 6m10-12 6 6-6 6M14 4l-4 16", plan:"M9 6h12M9 12h12M9 18h12M3 6h1M3 12h1M3 18h1",
  auto:"M14 2 4 14h7l-1 8 10-12h-7z", refresh:"M20 11a8 8 0 1 0-2 7M20 4v7h-7"
};
const icon = name => '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="'+icons[name]+'"/></svg>';
document.querySelectorAll("[data-i]").forEach(el => {
  el.insertAdjacentHTML("afterbegin", icon(el.dataset.i));
  if (el.title) el.setAttribute("aria-label",el.title);
});
const modes = {
  code:["Code","Propose edits across files"], plan:["Plan","Outline an implementation"],
  review:["Review","Inspect code without editing"], auto:["Auto","Run a background task"],
  parallel:["Parallel","Coordinate up to three editors"]
};
const key = location.hash.slice(1) || sessionStorage.getItem("cogbot");
if (key) sessionStorage.setItem("cogbot",key);
history.replaceState(null,"","/");
const mobile = matchMedia("(max-width:800px)");
function collapse(value) {
  document.body.classList.toggle("collapsed",value);
  $("side").inert=value;
}
collapse(mobile.matches);
mobile.addEventListener("change",e=>collapse(e.matches));
let state, busy=false, mode="code", tab="", tasks=[], pending="", current="", dirty=false;
let originalDigest=null, selected=[], toastTimer, pollTimer, lastTasks="", requestNumber=0, runningPrompt="";
const button = (act,label,cls="outline",data="") => '<button class="'+cls+'" data-act="'+act+'" '+data+'>'+label+'</button>';
const desktop=window.cogbotDesktop;
document.body.classList.toggle("standalone",!!desktop);
document.body.classList.toggle("windows",desktop?.platform==="win32");
const historyStack=[""];
let position=0;
let recentFolders=[],zoomPercent=100;
function navigate(panel) {
  if (panel===historyStack[position]) return;
  historyStack.splice(position+1);
  historyStack.push(panel);
  position=historyStack.length-1;
  navigationButtons();
}
function navigationButtons() {
  document.querySelector("[data-act=prev]").disabled=position===0;
  document.querySelector("[data-act=next]").disabled=position===historyStack.length-1;
}
function move(delta) {
  if (dirty||busy||position+delta<0||position+delta>=historyStack.length) return;
  position+=delta;
  openTab(historyStack[position]);
  navigationButtons();
}
function projectRows() {
  return recentFolders.map(p=>button("reopen",icon("folder")+'<span class="truncate">'+esc(p.name)+'</span>',"",
    'data-id="'+esc(p.id)+'" title="'+esc(p.folder)+'"')).join("");
}
async function syncProjects() {
  if (!desktop) return;
  const prefs=await desktop.recent();
  recentFolders=prefs.items;
  zoomPercent=Math.round(prefs.zoom*100);
  document.body.classList.toggle("pointer",prefs.pointer);
  $("otherProjects").innerHTML=projectRows();
}
async function projects() {
  await syncProjects();
  modal("Projects",'<div class="choices">'+button("files",icon("folder")+'<span class="truncate">'+esc(state.project)+'</span>'+icon("check"),"active")+
    projectRows()+'</div><p>'+esc(state.root)+'</p>',
    desktop?button("folder","Open folder…","primary"):button("files","Project files","primary"));
}
async function zoom(step) {
  if (!desktop) return;
  zoomPercent=Math.round(100*await desktop.zoom(step));
  toast(zoomPercent+"%");
  if ($("zoomLevel")) $("zoomLevel").textContent=zoomPercent+"%";
}
function palette(commands=false) {
  const actions=[["explore","Explore codebase","compass"],["review","Review code","search"],
    ["issue","Fix an issue","issue"],["auto","Start autonomous task","auto"],["parallel","Parallel task","layers"],
    ["quickOpen","Open file","files"],["terminal","Toggle terminal","terminal"],["reviewDiff","Review changes","diff"],
    ["settings","Settings","settings"]];
  modal(commands?"Commands":"Search",'<input id="lookup" aria-label="Search workspace" placeholder="Search threads, files and commands" autocomplete="off"><div class="choices" id="results"></div>',"");
  const lookup=$("lookup");
  lookup.oninput=()=>{
    const q=lookup.value.trim().toLowerCase();
    const matches=str=>str.toLowerCase().includes(q);
    const threads=state.recent.filter(r=>matches(r.title)).map(r=>
      button("resume",icon("thread")+'<span class="truncate">'+esc(r.title)+'</span>',"",'data-id="'+esc(r.id)+'"'));
    const list=actions.filter(([,title])=>matches(title)).map(([act,title,img])=>button(act,icon(img)+title,""));
    const custom=Object.entries(state.commands).filter(([name])=>matches(name)).map(([name,c])=>
      button("custom",icon("auto")+esc(name)+" · "+esc(c.mode),"",'data-id="'+esc(name)+'"'));
    for (const group of ["agent","workflow"]) {
      for(const name of state[group+"s"].filter(matches))
        custom.push(button(group,icon("layers")+esc(name)+" · "+group,"",'data-id="'+esc(name)+'"'));
    }
    const files=state.files.filter(matches).slice(0,30).map(path=>button("openFile",icon("files")+'<span class="truncate">'+esc(path)+'</span>',"",'data-id="'+esc(path)+'"'));
    const rows=commands?[...custom,...list,...threads,...files]:[...threads,...custom,...list,...files];
    $("results").innerHTML=rows.join("")||"<p>No matching items</p>";
  };
  $("dialog").onkeydown=e=>{
    if (e.isComposing || !lookup.isConnected) return;
    const rows=Array.from($("results").querySelectorAll("button"));
    if (!rows.length) return;
    if (e.key==="Enter" && e.target===lookup) {
      e.preventDefault();
      rows[0].click();
    } else if (e.key==="ArrowDown"||e.key==="ArrowUp") {
      e.preventDefault();
      const index=rows.indexOf(document.activeElement);
      const next=index+(e.key==="ArrowDown"?1:-1);
      (next===-1||next===rows.length?lookup:rows.at(next<0?-1:next)).focus();
    }
  };
  lookup.oninput();
  lookup.focus();
}
function historySearch() {
  if (state.private) return toast("Local session storage is disabled.");
  modal("Search saved messages",'<p>Search the last 100 saved threads in this project.</p>'+
    '<div class="row"><input id="queryHistory" aria-label="Search messages" maxlength="200" autocomplete="off">'+
    button("findHistory","Find","primary")+'</div><div id="historyResults" class="choices" aria-live="polite"></div>',"");
  const field=$("queryHistory");
  field.onkeydown=e=>{
    if (e.key==="Enter" && !e.isComposing) {e.preventDefault();action("findHistory").catch(error);}
  };
  field.oninput=()=>{$("historyResults").textContent="";};
  field.focus();
}
async function findHistory() {
  const field=$("queryHistory"), text=field.value, results=$("historyResults");
  if (!text.trim()) return field.focus();
  $("error").textContent="";
  results.textContent="Searching…";
  try {
    const hits=await api("history",{text});
    if (!field.isConnected || field.value!==text) return;
    results.innerHTML=hits.map(m=>button("resume",'<small>'+esc(m.role)+' · '+age(m.time)+' · '+esc(m.id)+
      '</small><span>'+esc(m.snippet)+'</span>',"",'data-id="'+esc(m.id)+'"')).join("")||"<p>No matching messages</p>";
  } catch(e) {results.textContent="";throw e;}
}
function accessDetails() {
  modal("Default permissions",'<p>Chat can read project files and propose changes. Only Apply all writes the reviewed files to your project.</p>'+
    '<h3>Terminal</h3><p>'+esc($("scope").textContent)+'. Approve individual commands or one isolated Docker shell session.</p>'+
    '<h3>Background agents</h3><p>Agents can run the configured Docker tests and collect a proposal. Changes still need your approval.</p>'+
    '<h3>Model</h3><p>'+esc(state.provider)+(state.providers[state.provider]?' receives prompts, selected files and tool results.':' runs locally.')+'</p>',
    button("close","Done","primary"));
}

function toast(message) {
  $("toast").textContent=message;
  $("toast").hidden=false;
  clearTimeout(toastTimer);
  toastTimer=setTimeout(()=>$("toast").hidden=true,4700);
}
function error(err) {
  if ($("dialog").open && $("error")) $("error").textContent=err.message;
  else toast(err.message);
}
async function api(action,data={}) {
  const r=await fetch("/api",{method:"POST",headers:{"Content-Type":"application/json","Authorization":"Bearer "+key},
    body:JSON.stringify({action,rev:state?.rev,...data})});
  const body=await r.json();
  if (!r.ok) throw new Error(body.error || "Request failed");
  return body;
}
function connected(ok) {
  document.body.classList.toggle("offline",!ok);
  if (!ok) $("notice").textContent="Connection lost. Reopen the workspace.";
  else if ($("notice").textContent.startsWith("Connection lost")) setMode(mode);
}
async function run(action,data={}) {
  if (busy) throw new Error("Wait for the current action to finish.");
  if (dirty && action!=="edit") throw new Error("Stage or revert your editor changes first.");
  busy=true;
  $("send").disabled=true;
  if ($("error")) $("error").textContent="";
  pollSoon();
  try {
    const response=await api(action,data);
    state=response.state;
    return response.result;
  } catch(e) {
    try { state=await api("state"); } catch { connected(false); }
    throw e;
  } finally {
    busy=false;
    pending="";
    $("send").disabled=false;
    render();
    pollSoon();
  }
}
let polling=false;
const commandHistory=[];
let historyIndex=0;
function pollSoon() {
  clearTimeout(pollTimer);
  pollTimer=setTimeout(poll,80);
}
async function poll() {
  if (polling) return;
  polling=true;
  try {
    const snapshot=await api("live");
    connected(true);
    shellState(snapshot.shell);
    const timelineKey=JSON.stringify(snapshot.timeline);
    if (timelineKey!==lastTimeline) {timeline=snapshot.timeline;lastTimeline=timelineKey;renderTimeline();}
    if (previewActive) desktop.metrics().then(previewMetrics).catch(error);
    const json=JSON.stringify(snapshot.tasks);
    if (json!==lastTasks) {
      const completed=snapshot.tasks.some(t=>t.finished&&tasks.some(old=>old.id===t.id&&!old.finished));
      tasks=snapshot.tasks;
      lastTasks=json;
      const active=tasks.filter(t=>!t.finished);
      $("running").textContent=active.length || "";
      if (desktop) desktop.taskState(active.length,completed).catch(error);
      $("activity").innerHTML=active.length?'<div class="section">In progress</div>'+active.map(t=>
        button("monitor",'<i></i><span class="truncate">'+esc(t.goal)+'</span><small>'+esc(t.status)+'</small>',"",
          'data-id="'+esc(t.id)+'"')).join(""):"";
      if (tab==="agents") agents();
    }
    if (pending && $("stream") && snapshot.stream && $("stream").textContent!==snapshot.stream) {
      $("stream").textContent=snapshot.stream;
      $("stream").classList.remove("wait");
      $("messages").scrollTop=$("messages").scrollHeight;
    }
    const p=snapshot.prompt;
    if (p && p.id!==runningPrompt) {
      runningPrompt=p.id;
      $("approval").innerHTML='<h2>Approve '+esc(p.word)+'?</h2><pre>'+esc(p.details)+'</pre><div class="actions">'+
        button("deny","Decline")+button("allow","Approve","primary")+'</div>';
      $("approval").showModal();
    } else if (!p) {
      runningPrompt="";
      $("approval").close();
    }
  } catch { connected(false); }
  finally {
    polling=false;
    clearTimeout(pollTimer);
    pollTimer=setTimeout(poll,busy || shellActive ? 260 : tasks.some(t=>!t.finished) ? 950 : 4000);
  }
}
async function answer(allow) {
  $("approval").close();
  await api("approve",{id:runningPrompt,allow});
}
$("approval").oncancel=e=>{e.preventDefault(); answer(false).catch(error);};
function age(stamp) {
  const minutes=Math.floor((Date.now()-stamp)/60000);
  if (minutes<1) return "now";
  if (minutes<60) return minutes+"m";
  if (minutes<1440) return Math.floor(minutes/60)+"h";
  return Math.floor(minutes/1440)+"d";
}
function render() {
  if (!state) return;
  document.title=state.project+" · Cogbot";
  $("root").textContent=state.project;
  $("repoName").textContent=state.project;
  $("repoToggle").title=state.root;
  $("project").title=state.root;
  $("branch").innerHTML=icon("branch")+"<span>"+esc(state.branch||"Local folder")+"</span>";
  $("threadTitle").textContent=state.messages[0]?.content.split("\n")[0]||(state.edits.length?"Review changes":"New thread");
  $("fork").hidden=!state.saved;
  $("threadTitle").title=state.parent?"Fork of "+state.parent:$("threadTitle").textContent;
  $("count").textContent=state.edits.length||"";
  $("recent").innerHTML=state.recent.map(r=>button("resume",(r.fork?icon("branch"):"")+'<span class="truncate">'+esc(r.title)+'</span><small>'+age(r.time)+'</small>',r.id===state.session?"active":"",
    'data-id="'+esc(r.id)+'" title="'+esc(r.id+" · "+r.model+" · "+new Date(r.time).toLocaleString())+'"')).join("") ||
    '<div class="hint">'+(state.private?"Saving disabled":"No chats yet")+'</div>';
  $("model").innerHTML="<span>"+esc(state.model||"Select model")+"</span>"+icon("down");
  $("model").title=state.provider+" / "+(state.model||"Choose a model");
  $("shellToggle").hidden=state.sandbox!=="docker";
  if (!shellActive) $("scope").textContent=(state.sandbox==="docker"?"Docker · "+state.image:"Host permissions")+" · Temporary copy per command";
  setMode(mode);
  messages();
  if (tab==="changes") changes();
  if (tab==="usage") usage();
  if (tab==="files" && !dirty) tree();
  if (tab==="agents") agents();
}
function setMode(next) {
  mode=next;
  $("mode").innerHTML=icon(mode==="parallel"?"layers":mode==="review"?"search":mode)+modes[mode][0]+icon("down");
  $("menu").hidden=true;
  $("notice").textContent=(state.providers[state.provider]?"Project context goes to "+state.provider+". ":"")+
    (["auto","parallel"].includes(mode)?"Runs in the background. Track progress in Agents.":state.messages.length && !state.private && !state.saved?"Chat not saved.":"");
}
function messages() {
  $("chat").classList.toggle("empty",!state.messages.length&&!pending&&!state.edits.length);
  const author='<div class="row author"><img src="/mark.svg" alt="">Cogbot</div>';
  $("messages").innerHTML=state.messages.map(m=>{
    const user=m.role==="user";
    const content=esc(m.content).replace(/\x60\x60\x60[^\n]*\n([\s\S]*?)\x60\x60\x60/g,"<pre>$1</pre>");
    return '<div class="message '+(user?"user":"assistant")+'">'+(user?"":author)+content+"</div>";
  }).join("")+(pending?'<div class="message user">'+esc(pending)+'</div>'+author+
    '<div class="message wait" id="stream">Working…</div>':"")+
    (state.edits.length?button("reviewDiff",icon("diff")+"Review changes · "+state.edits.length+(state.edits.length===1?" file":" files")):"");
  $("messages").scrollTop=$("messages").scrollHeight;
}
function modal(title,content,buttons) {
  $("dialog").onkeydown=null;
  $("dialog").innerHTML='<div class="row"><h2>'+esc(title)+'</h2><span class="grow"></span>'+
    button("close",icon("close"),"",'aria-label="Close"')+'</div>'+content+
    '<div id="error" role="alert"></div><div class="actions">'+buttons+'</div>';
  if (!$("dialog").open) $("dialog").showModal();
}
function settings() {
  modal("Settings",'<p>Cogbot '+esc(state.version)+' · '+esc(state.runtime)+(state.agent?" · Agent "+esc(state.agent):"")+" · "+(state.private?"Memory only":"Local chat history")+'</p>'+
    '<label for="provider">Provider</label><select id="provider">'+Object.keys(state.providers).map(p=>
    '<option '+(p===state.provider?"selected":"")+'>'+esc(p)+'</option>').join("")+'</select>'+
    '<div id="local"><label for="port">Local port</label><input id="port" type="number" min="1" max="65535"></div>'+
    '<div id="hosted"><label for="secret">API key · optional, in memory for this launch</label>'+
    '<input type="password" id="secret" autocomplete="off" placeholder="Use configured key">'+
    '<p>Selected project text and prompts go to this provider. Charges may apply.</p></div>'+
    '<label for="modelId">Model ID</label><div class="row"><input id="modelId" autocomplete="off" placeholder="Enter a model ID" list="models">'+
    '<datalist id="models"></datalist>'+button("list","Discover")+'</div><p>Changing models starts a new chat.</p>',
    button("ping","Test current")+button("save","Save model","primary"));
  if (desktop) {
    $("error").insertAdjacentHTML("beforebegin",'<div class="row zoom"><span>Zoom</span><span class="grow"></span>'+
      button("smaller","−","outline")+button("resetZoom",zoomPercent+"%","outline",'id="zoomLevel"')+
      button("larger","+","outline")+'</div><label class="row"><input type="checkbox" id="pointer"> Use pointer cursors</label>');
    const pointer=$("pointer");
    desktop.preferences().then(prefs=>{
      if (!pointer.isConnected) return;
      const switches=[["background","Monitor active tasks after closing the window"],["notify","Desktop notifications"]];
      if(prefs.packaged) switches.push(["automatic","Automatically install stable updates on restart"]);
      for(const [name,title] of switches) {
        $("error").insertAdjacentHTML("beforebegin",'<label class="row"><input type="checkbox" id="opt-'+name+'">'+title+'</label>');
        const field=$("opt-"+name);
        field.checked=prefs[name];
        field.onchange=async()=>{
          await desktop.preferences(name,field.checked);
          if (name==="automatic" && field.checked) {
            toast("Checking for stable updates…");
            toast(await desktop.checkUpdate());
          }
        };
      }
      if(prefs.updateStatus) $("error").insertAdjacentHTML("beforebegin","<p>"+esc(prefs.updateStatus)+"</p>");
    }).catch(error);
    $("pointer").checked=document.body.classList.contains("pointer");
    $("pointer").onchange=()=>{
      document.body.classList.toggle("pointer",$("pointer").checked);
      desktop.pointer($("pointer").checked).catch(error);
    };
  }
  $("provider").onchange=()=>{
    const provider=$("provider").value, same=provider===state.provider;
    $("hosted").hidden=!state.providers[provider];
    $("local").hidden=state.providers[provider];
    $("port").value=same?state.port||"":"";
    $("port").placeholder=provider==="ollama"?"11434":"1234";
    $("modelId").value=same?state.model||"":"";
    $("secret").value="";
    $("models").innerHTML="";
  };
  $("provider").onchange();
}
function connection() {
  return {provider:$("provider").value,port:$("port").value?Number($("port").value):null,
    key:$("secret").value,text:$("modelId").value.trim()};
}
let uploads=[],uploading=false;
async function attachFiles(files) {
  if (uploading || busy) return toast("Wait for the current operation to finish.");
  const all=Array.from(files);
  if (!all.length) return;
  if (uploads.length+all.length>6 || [...uploads,...all].reduce((total,f)=>total+f.size,0)>2600000)
    return toast("Attach up to six files totaling 2.6 MB.");
  uploading=true;
  try {
    const next=[];
    for (const f of all) {
      const image=["image/jpeg","image/png","image/webp"].includes(f.type);
      if (!f.size || (!image && f.size>96000) || /^(\.env|credentials\.json|id_rsa)|\.(pem|key|pfx)$/i.test(f.name))
        throw Error("Use PNG, JPEG, WebP or a non-sensitive text file up to 96 KB.");
      const data=await new Promise((resolve,reject)=>{
        const reader=new FileReader();
        reader.onload=()=>resolve(reader.result.split(",")[1]);
        reader.onerror=()=>reject(Error("Could not read file."));
        reader.readAsDataURL(f);
      });
      next.push({name:f.name,type:image?f.type:"text/plain",size:f.size,data});
    }
    uploads.push(...next);attachments();
    $("prompt").focus();
  } finally {uploading=false;}
}
$("upload").onchange=e=>{attachFiles(e.target.files).catch(error);e.target.value="";};
document.addEventListener("dragover",e=>{
  if (e.dataTransfer.types.includes("Files")) {e.preventDefault();$("composer").classList.add("drop");}
});
document.addEventListener("dragleave",e=>{if(!e.relatedTarget)$("composer").classList.remove("drop");});
document.addEventListener("drop",e=>{
  e.preventDefault();$("composer").classList.remove("drop");
  if (!$("dialog").open&&!$("approval").open) attachFiles(e.dataTransfer.files).catch(error);
});
$("prompt").addEventListener("paste",e=>{
  if (e.clipboardData.files.length) {e.preventDefault();attachFiles(e.clipboardData.files).catch(error);}
});
let timeline=[],lastTimeline="";
function renderTimeline() {
  if (!$("timeline")) return;
  const expanded=new Set([...$("timeline").querySelectorAll("details[open]")].map(el=>el.dataset.row));
  $("timeline").innerHTML=timeline.slice().reverse().map(t=>
    '<details data-row="'+t.id+'" '+(expanded.has(String(t.id))?"open":"")+'><summary>'+
    '<small>'+new Date(t.start*1000).toLocaleTimeString()+'</small> '+esc(t.name)+' · '+
    '<b class="'+(t.status==="failed"?"danger":"pass")+'">'+esc(t.status)+'</b> '+(t.elapsed===undefined?"":t.elapsed+"s")+
    '</summary><pre>'+esc(t.args)+(t.detail?"\n\n"+esc(t.detail):"")+'</pre></details>').join("")||
    '<p>Tool calls will appear here during a chat.</p>';
}
function attachments() {
  $("attachments").innerHTML=selected.map((p,i)=>button("detach",'<span class="truncate">'+esc(p)+'</span>'+icon("close"),"",'data-id="'+i+'"')).join("");
  if (uploads.length) $("attachments").innerHTML+=uploads.map((u,i)=>button("removeUpload",
    (u.type.startsWith("image/")?'<img alt="" src="data:'+u.type+';base64,'+u.data+'">':icon("files"))+
    '<span class="truncate">'+esc(u.name)+'</span>'+icon("close"),"",'data-id="'+i+'"')).join("")+
    '<small>Sent to '+esc(state.provider)+' for this turn. Check for private data first.</small>';
}
function pick(open=false) {
  modal(open?"Open file":"Reference a project file",'<input id="filter" placeholder="Find a file" aria-label="Find a file"><div id="pick"></div>',"");
  $("filter").oninput=()=>{
    const query=$("filter").value.toLowerCase();
    $("pick").innerHTML=state.files.filter(p=>p.toLowerCase().includes(query)).slice(0,100).map(p=>
      button(open?"openFile":"selectFile",esc(p),"",'data-id="'+esc(p)+'"')).join("") || '<p>No matching files</p>';
  };
  $("filter").onkeydown=e=>{
    if (e.key==="Enter" && !e.isComposing) {
      e.preventDefault();
      $("pick").querySelector("button")?.click();
    }
  };
  $("filter").oninput();
  $("filter").focus();
}
async function send() {
  if (busy||dirty) return toast("Finish the current action or stage your edits.");
  if (uploading) return toast("Wait for attachments to finish loading.");
  const input=$("prompt").value.trim();
  if (!input) return $("prompt").focus();
  if (!state.model) return settings();
  if (["auto","parallel"].includes(mode) && (state.sandbox!=="docker"||state.private))
    return toast("Background tasks need Docker mode and local session storage.");
  const text=input+(selected.length?"\nReferenced files\n"+selected.join("\n"):"");
  const background=["auto","parallel"].includes(mode);
  if (background && uploads.length) return toast("Remove attachments or choose Code, Plan or Review.");
  pending=text;
  messages();
  $("prompt").readOnly=true;
  if ($("editor")) $("editor").readOnly=true;
  try {
    await run(background?"start":"ask",{mode,text,parallel:mode==="parallel",attachments:uploads});
    if (background && desktop) {
      const active=(await api("live")).tasks.filter(t=>!t.finished);
      await desktop.taskState(active.length,false);
    }
    $("prompt").value="";
    uploads=[];selected=[];
    attachments();
    if (background) openTab("agents");
    else if (state.edits.length) openTab("changes");
  } finally {
    $("prompt").readOnly=false;
    if ($("editor")) $("editor").readOnly=false;
  }
}
function openTab(name) {
  if (dirty && name!==tab) return toast("Stage or revert your editor changes first.");
  if (mobile.matches) collapse(true);
  if (tab===name && name==="files") return;
  if (busy && name==="files") return toast("Wait for the current action to finish.");
  if (tab==="preview") {
    previewActive=false;
    sizeWatcher.disconnect();
    desktop.stopPreview().catch(error);
  }
  navigate(name);
  tab=name;
  $("pane").hidden=!tab;
  document.querySelectorAll("[data-tab]").forEach(b=>b.classList.toggle("active",b.dataset.tab===tab));
  if (!tab) return $("prompt").focus();
  $("title").textContent=({preview:"Browser preview",files:"Project files",agents:"Agents",changes:"Review changes",github:"GitHub",usage:"Usage"})[tab];
  $("content").innerHTML="";
  ({files,agents,changes,github,usage,preview})[tab]();
}
function files() {
  $("content").innerHTML='<div class="row"><input id="find" placeholder="Search files" aria-label="Search files">'+
    button("create",icon("plus"),"",'title="New file"')+button("refresh",icon("refresh"),"",'title="Refresh snapshot"')+
    '</div><div id="tree"></div><span class="hint" id="total"></span><div id="file"></div>';
  $("find").oninput=tree;
  tree();
  if (current && state.files.includes(current)) read(current).catch(error);
}
function tree() {
  const open=new Set(Array.from($("tree").querySelectorAll("details[open]"),d=>d.dataset.path));
  const search=$("find").value.toLowerCase();
  const paths=state.files.filter(p=>p.toLowerCase().includes(search));
  $("total").textContent=paths.length+" files · "+state.skipped+" excluded";
  function folder(items,prefix) {
    const dirs=new Map(), leaves=[];
    for (const p of items) {
      const end=p.indexOf("/",prefix.length);
      if (end===-1) leaves.push(p);
      else {
        const dir=p.slice(0,end+1);
        if (!dirs.has(dir)) dirs.set(dir,[]);
        dirs.get(dir).push(p);
      }
    }
    return Array.from(dirs,([dir,children])=>'<details data-path="'+esc(dir)+'" '+(search||open.has(dir)||current.startsWith(dir)?"open":"")+
      '><summary>'+esc(dir.slice(prefix.length,-1))+'</summary><div>'+folder(children,dir)+'</div></details>').join("")+
      leaves.map(p=>button("read",esc(p.slice(prefix.length)),(current===p?"active ":"")+(state.edits.includes(p)?"changed":""),
        'data-id="'+esc(p)+'" title="'+esc(p)+'"')).join("");
  }
  $("tree").innerHTML=folder(paths,"");
}
async function read(path,create=false) {
  if (dirty) return toast("Stage or revert your current edits.");
  const ticket=++requestNumber;
  // Retire the previous editor synchronously, even if both files have identical text.
  const panel=$("file");
  panel.textContent="Opening "+path+"…";
  let source;
  try {
    source=create?{text:"",original:null}:await api("read",{path});
  } catch (e) {
    if (ticket===requestNumber && panel.isConnected) panel.textContent=e.message;
    return;
  }
  if (ticket!==requestNumber||!panel.isConnected||dirty) return;
  originalDigest=source.original;
  current=path;
  tree();
  panel.innerHTML='<div class="row"><b class="truncate" id="editorPath">'+esc(path)+'</b>'+
    (state.edits.includes(path)?'<small class="pass">Staged</small>':'')+'<span class="grow"></span>'+
    (create?"":button("moveFile","Move")+button("removeFile","Delete","danger"))+button("revert","Revert","")+button("stage","Stage edit","primary")+'</div>'+
    '<div class="editor"><pre id="lines" aria-hidden="true"></pre><textarea id="editor" aria-label="Code editor" autocomplete="off" spellcheck="false" wrap="off"></textarea></div>'+
    '<div class="hint">Ctrl S stages edits for review. Files change only after you apply.</div>';
  const el=$("editor");
  el.value=source.text;
  const original=el.value;
  el.oninput=()=>{
    dirty=el.value!==original;
    document.querySelector('[data-act="stage"]')?.toggleAttribute("disabled",!dirty);
    $("lines").textContent=el.value.split("\n").map((_,i)=>i+1).join("\n");
  };
  el.oninput();
  el.onscroll=()=>$("lines").scrollTop=el.scrollTop;
  el.onkeydown=e=>{
    if (e.key==="Tab") {
      e.preventDefault();
      el.setRangeText("    ",el.selectionStart,el.selectionEnd,"end");
      el.oninput();
    }
  };
  if (create) el.focus();
}
async function stage() {
  if (!dirty || busy) return;
  const el=$("editor");
  el.readOnly=true;
  try {
    await run("edit",{path:current,text:el.value,original:originalDigest});
    dirty=false;
    tree();
    await read(current);
  } finally { el.readOnly=false; }
}
let shellActive=false,vt=null,offset=0,shellID="",writes=Promise.resolve();
function shellState(shell) {
  if (shell) {
    if (window.Terminal) {
      if (shell.id!==shellID || !vt) {
        vt?.dispose();
        shellID=shell.id;
        offset=0;
        $("vt").hidden=false;
        $("log").hidden=$("command").parentElement.hidden=true;
        vt=new window.Terminal({cols:80,rows:24,fontSize:13,scrollback:3000,theme:{background:"#151516"}});
        vt.open($("vt"));
        const session=shellID;
        vt.onData(text=>{
          writes=writes.then(async()=>{
            if (session!==shellID) return;
            await api("shellInput",{text,raw:true,shell:session});
            pollSoon();
          }).catch(error);
        });
        vt.attachCustomKeyEventHandler(e=>!(e.ctrlKey&&e.code==="Backquote"));
        vt.focus();
      }
      const n=shell.position-offset;
      if (n>0) {
        if (n>shell.raw.length) vt.reset();
        vt.write(shell.raw.slice(-n));
        offset=shell.position;
      }
    } else if ($("log").textContent!==shell.output) {
      $("log").textContent=shell.output;
      $("log").scrollTop=$("log").scrollHeight;
    }
    $("scope").textContent=shell.running?"Isolated shell · snapshot at start":"Shell stopped";
    $("shellToggle").textContent="End shell";
  } else if (shellActive) {
    vt?.dispose();vt=null;shellID="";
    $("vt").hidden=true;
    $("log").hidden=$("command").parentElement.hidden=false;
    $("log").textContent="";
    $("scope").textContent="Temporary copy per command";
    $("shellToggle").textContent="Start shell";
  }
  shellActive=!!shell;
}
function testOptions() {
  const cfg=state.options;
  const number=(key,label,min,max)=>'<label for="'+key+'">'+label+'</label><input type="number" min="'+min+'" max="'+max+'" id="'+key+'" value="'+cfg[key]+'">';
  modal("Project tests",'<p>Use an installed Docker image with sh and tar. Each verification runs on the combined proposal in a fresh, offline container.</p>'+
    '<label for="testImage">Linux image</label><input id="testImage" value="'+esc(state.image)+'">'+
    '<label for="testCommand">Test command</label><input id="testCommand" placeholder="python -m unittest discover" value="'+esc(state.test)+'">'+
    (state.detected.length?'<label for="detected">Detected suites</label><select id="detected"><option value="">Choose a command…</option>'+state.detected.map(c=>'<option>'+esc(c)+'</option>').join("")+'</select>':'')+
    '<p>'+esc([...state.architecture,...state.frameworks].join(" · "))+'</p><details><summary>Autonomous task settings</summary>'+
    number("test_timeout","Seconds per command",1,3600)+number("task_minutes","Task budget in minutes",1,1440)+
    number("rounds","Verification rounds",1,12)+number("context_chars","Project evidence in characters",400,32000)+
    '<label for="extraChecks">Additional checks · one command per line</label>'+
    '<textarea id="extraChecks" rows="3" placeholder="python -m compileall -q src">'+esc((cfg.check||[]).join("\n"))+'</textarea>'+
    '<label for="reviewModel">Reviewer on current provider</label><input id="reviewModel" placeholder="Same model" value="'+esc(cfg.review_model)+'"></details>'+
    '<p>Blank clears the command. Reuse the same settings to resume a task.</p>',
    button("saveTests","Save tests","primary"));
  if ($("detected")) $("detected").onchange=()=>{if ($("detected").value) $("testCommand").value=$("detected").value;};
}
function testActions() {
  if (state.sandbox!=="docker") return "";
  const result=state.verification;
  return '<div class="row wrap tests">'+button("tests",state.test?"Test settings":"Configure tests")+
    (state.test?button("verify","Run tests")+button("repair","Repair and retest"):"")+'</div>'+
    (result?'<details class="box" '+(result.passed?"":"open")+'><summary class="'+(result.passed?"pass":"danger")+'">'+
      (result.passed?"Passed on this snapshot":"Checks need attention")+'</summary><pre>'+esc(result.output)+'</pre></details>':"");
}
function reviewLine(id) {
  const [f,i]=id.split(":").map(Number), file=state.diff[f];
  const note=state.comments.find(n=>n.path===file.path&&n.line===i);
  modal("Review "+file.path,'<pre>'+esc(file.lines[i])+'</pre><label for="feedback">Comment</label>'+
    '<textarea id="feedback" maxlength="1500" rows="4" placeholder="What should change?">'+esc(note?.text)+'</textarea>'+
    '<p>Notes stay in this window until you send them or change the file. Clear a note to remove it.</p>',
    button("saveNote","Save comment","primary",'data-id="'+id+'"'));
  $("feedback").focus();
}
let previewURL="http://localhost:3000", previewActive=false;
function previewRect() {
  const frame=$("previewFrame");
  if (!frame||$("dialog").open||$("approval").open||mobile.matches&&!document.body.classList.contains("collapsed")) return null;
  const {x,y,width,height}=frame.getBoundingClientRect();
  return [x,y,width,height];
}
function layoutPreview() {
  if (previewActive) desktop.bounds(previewRect()).catch(error);
}
const sizeWatcher=new ResizeObserver(layoutPreview);
for (const el of [$("dialog"),$("approval"),document.body])
  new MutationObserver(layoutPreview).observe(el,{attributes:true,attributeFilter:["open","class"]});
function preview() {
  $("content").innerHTML='<div class="row"><input id="address" aria-label="Local preview URL" value="'+esc(previewURL)+'">'+
    button("loadPreview","Open preview","primary")+'</div><div id="previewStatus" class="hint">Start your local dev server, then enter its HTTP address.</div><div id="previewFrame"></div>';
  $("address").onkeydown=e=>{if (e.key==="Enter") action("loadPreview").catch(error);};
  sizeWatcher.observe($("previewFrame"));
}
function previewMetrics(info) {
  if ($("previewStatus")&&info)
    $("previewStatus").textContent="HTTP "+info.status+" · "+info.errors+" console errors · "+info.failed+" failed requests";
}
let watchTimer, watched=null;
function stopWatching() {
  clearTimeout(watchTimer);
  watched=null;
  if ($("watch")) $("watch").textContent="Watch CI";
}
function watchChecks() {
  clearTimeout(watchTimer);
  watchTimer=setTimeout(async()=>{
    if (!watched) return;
    if (Date.now()>watched.until || state.branch!==watched.branch || state.remote!==watched.remote) {
      stopWatching();
      return toast("CI watch ended.");
    }
    if (busy||dirty||$("dialog").open||$("approval").open) return watchChecks();
    try {
      const pr=await run("checks");
      if (!watched) return;
      if (pr.sha!==watched.sha||pr.number!==watched.number) {
        stopWatching();
        return toast("PR changed. Review checks again.");
      }
      if (pr.checks.some(failedCheck)) {
        stopWatching();
        if (state.test && !state.edits && state.model) return await action("fixCi");
        return toast("CI failed. Review the PR and configure local tests to repair.");
      }
      if (pr.checks.length && pr.checks.every(c=>["SUCCESS","NEUTRAL","SKIPPED"].includes(c.status))) {
        stopWatching();
        return toast("Checks passed on PR #"+pr.number);
      }
      watchChecks();
    } catch(e) {stopWatching();error(e);}
  },45000);
}
function failedCheck(c) {
  return ["FAILURE","TIMED_OUT","ERROR","STARTUP_FAILURE"].includes(c.status);
}
function prPanel(){
  if (!state.remote) return "";
  return '<div class="box"><h3>Pull requests</h3><p>Uses GitHub CLI on the published branch. Push your reviewed commit first.</p>'+
    '<div class="row wrap">'+button("checks","Refresh checks")+button("watch",watched?"Stop watching":"Watch CI","outline",'id="watch"')+button("draft","Create draft")+'</div><div id="ci"></div></div>';
}

let splitView = false;
function codeLine(text,path) {
  if (!/\.(py|pyi|[jt]sx?|go|rs|java|c|cpp|h|json|css)$/.test(path) || text.length>3000) return esc(text);
  const tokens=/(#[^\n]*|\/\/[^\n]*|"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*')|\b(def|class|import|export|from|if|else|elif|for|in|return|function|const|let|var|async|await|new|try|except|catch|throw|raise|true|false|null|True|False|None|fn|pub|func|type|interface|struct|switch|case|match|while|break|continue|yield|with|as)\b|\b\d+(?:\.\d+)?\b/g;
  let out="",pos=0;
  for (const m of text.matchAll(tokens)) {
    const kind=m[2]?"keyword":!m[1]?"number":/^(#|\/)/.test(m[0])?"comment":"string";
    out+=esc(text.slice(pos,m.index))+'<em class="'+kind+'">'+esc(m[0])+'</em>';
    pos=m.index+m[0].length;
  }
  return out+esc(text.slice(pos));
}
function hunkRows(file,f,h,end) {
  let old=h.old, next=h.new, out="";
  const lines=file.lines;
  const cell=(i,a,b)=>{
    if (i===null) return '<div class="blank"></div>';
    const line=lines[i], kind=line[0]==="+"?"plus":line[0]==="-"?"minus":"context";
    const attr=kind==="context"?"":' data-act="note" data-id="'+f+':'+i+'" title="Comment on this line" role="button" tabindex="0"';
    const note=state.comments.find(n=>n.path===file.path&&n.line===i);
    const num=n=>'<small aria-hidden="true">'+(n||"")+'</small>';
    return '<div class="codeLine '+kind+'"'+attr+'>'+num(a)+(splitView?"":num(b))+
      '<code>'+esc(line[0])+codeLine(line.slice(1).replace(/\r?\n$/,""),file.path)+'</code>'+
      (note?'<span class="reviewNote">'+esc(note.text)+'</span>':"")+'</div>';
  };
  for (let i=h.line+(lines[h.line].startsWith("@@")?1:0);i<end;) {
    if (!splitView) {
      out+=cell(i,lines[i][0]==="+"?null:old++,lines[i][0]==="-"?null:next++);
      i++;
    } else if (lines[i][0]===" ") {
      out+=cell(i,old++)+cell(i,next++);
      i++;
    } else {
      let minus=i;
      while (i<end && lines[i][0]==="-") i++;
      let plus=i,mid=i;
      while (i<end && lines[i][0]==="+") i++;
      if (i===minus) {i++;continue;}
      while (minus<mid || plus<i) {
        out+=(minus<mid?cell(minus++,old++):cell(null))+(plus<i?cell(plus++,next++):cell(null));
      }
    }
  }
  return out;
}
function markedHunks() {
  return Array.from(document.querySelectorAll(".pickHunk:checked"),el=>Number(el.value));
}
function selectionBar() {
  const n=markedHunks().length, total=document.querySelectorAll(".pickHunk").length;
  $("batchActions").innerHTML=n?
    '<small>'+n+' selected</small>'+button("clearPicks","Clear","")+
    button("reject","Reject selected","danger")+(n<total?button("keep","Keep only selected","primary"):""):
    button("discard","Discard","danger")+button("apply","Apply all","primary");
}
function changes() {
  const undo=button("reviewUndo","Undo selection","outline",state.review.undo?"":"disabled");
  const redo=button("reviewRedo","Redo selection","outline",state.review.redo?"":"disabled");
  if (!state.edits.length) {
    $("content").innerHTML='<h3>No proposed changes</h3><p>Stage an edit in Files or ask Cogbot to change your project.</p>'+
      (state.review.undo?undo:"")+button("files","Browse files")+(state.interrupted?button("recover","Recover interrupted apply","primary"):button("undo","Undo last apply",""))+testActions();
    return;
  }
  let html="", add=0, del=0;
  for (const [f,file] of state.diff.entries()) {
    html+='<details class="fileDiff" open><summary>'+esc(file.path)+(file.removed?' · Deleted':file.created?' · Added':'')+'</summary>';
    for (const [j,h] of file.hunks.entries()) {
      const caption=file.lines[h.line].startsWith("@@")?file.lines[h.line].trim():"Empty file";
      html+='<section class="chunk"><label class="hunk"><input class="pickHunk" type="checkbox" value="'+h.id+
        '" aria-label="Select hunk '+h.id+' in '+esc(file.path)+'"><b>#'+h.id+'</b> '+esc(caption)+'</label>'+
        (splitView?'<div class="compare"><small>Original</small><small>Proposed</small></div>':"")+
        '<div class="codeRows'+(splitView?" compare":"")+'">'+hunkRows(file,f,h,file.hunks[j+1]?.line??file.lines.length)+'</div></section>';
    }
    for (const line of file.lines) {
      if (line[0]==="+") add++;
      if (line[0]==="-") del++;
    }
    html+="</details>";
  }
  $("content").innerHTML='<div class="reviewBar"><div class="row wrap"><b>'+state.edits.length+(state.edits.length===1?" file":" files")+'</b><span class="pass">+'+add+
    '</span><span class="danger">−'+del+'</span><div class="grow"></div><div id="batchActions" class="row wrap"></div></div>'+
    '<div class="row wrap">'+button("splitView",icon("split")+(splitView?"Unified":"Split view"))+undo+redo+'</div></div>'+testActions()+
    '<p>Select hunks to revise the proposal or click a changed line to comment.</p>'+html+(state.comments.length?button("revise","Send review notes ("+state.comments.length+")","primary"):"");
  selectionBar();
  $("content").querySelectorAll(".pickHunk").forEach(el=>el.onchange=selectionBar);
  $("content").querySelectorAll("[data-act=note]").forEach(line=>{
    line.onclick=()=>reviewLine(line.dataset.id);
    line.onkeydown=e=>{if (e.key==="Enter"||e.key===" ") {e.preventDefault();line.click();}};
  });
}
function agents() {
  const open=new Set(Array.from($("content").querySelectorAll("details[open]"),el=>el.dataset.id));
  $("content").innerHTML='<div class="row wrap">'+button("auto",icon("auto")+"Auto task")+button("parallel",icon("layers")+"Parallel task")+'</div>'+testActions()+
    '<p>'+(state.private?"Restart without --no-save to run background tasks.":"Tasks run independently of this chat. Collect a finished proposal to review it.")+'</p>'+
    '<div class="box"><h3>Execution timeline</h3><div id="timeline"></div></div>'+
    (tasks.map(t=>{
      const id='data-id="'+esc(t.id)+'"';
      return '<article class="box" data-job="'+esc(t.id)+'"><div class="row"><i></i><b>'+esc(t.status)+'</b><small>'+esc(t.parallel?"Parallel":"Auto")+
        ' · '+esc(t.step)+' / '+esc(t.total)+' steps · '+esc(t.files)+' files</small></div><p>'+esc(t.goal)+'</p>'+
        t.workers.map((w,i)=>'<div class="worker"><b>Editor '+(i+1)+' · '+esc(w.status)+'</b><br>'+esc(w.action)+
          '<br><small>'+esc(w.files.join(", "))+'</small></div>').join("")+
        '<details '+id+(open.has(t.id)?" open":"")+'><summary>Plan and evidence</summary><pre>'+esc(t.detail)+"\n"+esc(t.usage)+'</pre></details>'+
        (t.finished?(t.files?button("collect","Collect changes","primary",id):"")+
          (["paused","cancelled","needs-review"].includes(t.status)?button("continue","Continue","outline",id):""):
          button("cancel","Cancel task","danger",id)+button("continue","Recover stopped worker","",id))+'</article>';
    }).join("")||'<div class="box">No tasks in this project yet.</div>');
  renderTimeline();
}
function usage() {
  $("content").innerHTML='<p>Model activity in this window. Background usage is tracked separately under Agents.</p>'+
    '<div class="box"><h3>'+esc(state.provider)+' · '+esc(state.model||"No model")+'</h3><p>'+esc(state.usage.split("\n")[0])+'</p>'+
    button("settings","Model settings")+'</div>'+state.stats.map(r=>'<div class="box"><h3>'+esc(r.model)+'</h3><p>'+r.calls+
    ' calls · '+(r.estimated?"~":"")+r.input.toLocaleString()+' input · '+r.output.toLocaleString()+' output tokens</p>'+
    (r.calls>r.unknown?"$"+r.cost.toFixed(5):"")+(r.unknown?" "+r.unknown+" unpriced calls":"")+'</div>').join("");
}
async function github() {
  $("content").innerHTML='<div class="row wrap">'+button("issue",icon("issue")+"Import public issue")+
    (state.remote?'<a href="'+esc(state.remote)+'" target="_blank" rel="noopener noreferrer">Open repository ↗</a>':"")+
    '</div><p>Preview a public GitHub issue before sending it to your model. Draft PRs require approval.</p><div id="git"></div>';
  if (!state.git) { $("git").textContent="This folder has no local Git repository."; return; }
  if (busy || dirty) { $("git").innerHTML=button("github","Refresh Git status"); return; }
  try {
    const info=await run("git");
    if (!$("git")) return;
    const compare=state.remote && state.branch ? '<a href="'+esc(state.remote)+'/compare/'+encodeURIComponent(state.branch)+'?expand=1" target="_blank" rel="noopener noreferrer">Compare on GitHub ↗</a>' : "";
    $("git").innerHTML=compare+prPanel()+'<div class="box"><h3>Working tree</h3><pre>'+esc(info.status)+'</pre></div>'+
      '<label for="branches">Local branches</label><div class="row"><select id="branches">'+
      info.branches.map(b=>'<option '+(state.branch===b?"selected":"")+'>'+esc(b)+'</option>').join("")+'</select>'+
      button("switch","Switch")+'</div><div class="row box"><input id="branchName" aria-label="New branch name" placeholder="New branch">'+button("branch","Create")+
      '</div><div class="box"><h3>Last applied batch</h3><p>Commit only files from the last apply or restore them.</p>'+
      '<input id="commitMsg" placeholder="Commit message" aria-label="Commit message"><div class="actions">'+button("undo","Undo apply")+button("commit","Commit","primary")+'</div></div>';
  } catch(e) { error(e); }
}
function issue() {
  modal("Import a GitHub issue",'<p>Cogbot fetches the public report without credentials. Review it before sharing project context with your model.</p>'+
    '<input id="issue" aria-label="Public issue" placeholder="owner/repository#123">',button("import","Preview issue","primary"));
  $("issue").focus();
}
async function command() {
  if (shellActive) {
    const text=$("command").value;
    await api("shellInput",{text});
    $("command").value="";
    pollSoon();
    return;
  }
  const text=$("command").value.trim();
  if (!text||busy) return;
  const log=$("log");
  $("command").value="";
  log.textContent+="❯ "+text+"\n";
  try {
    const result=await run("terminal",{text});
    commandHistory.push(text);
    if (commandHistory.length>100) commandHistory.shift();
    historyIndex=commandHistory.length;
    log.textContent+=result.output+"\n[exit "+result.code+"]\n";
  } catch(e) { log.textContent+=e.message+"\n"; }
  log.textContent=log.textContent.slice(-80000);
  log.scrollTop=log.scrollHeight;
  $("command").focus();
}
async function action(name,id) {
  if (name==="toggle") {
    collapse(!document.body.classList.contains("collapsed"));
    return;
  }
  if (desktop) {
    if (name==="larger"||name==="smaller"||name==="resetZoom") return zoom(({larger:1,smaller:-1,resetZoom:0})[name]);
    if (name==="folder") { $("dialog").close(); return desktop.openFolder(); }
    if (name==="reopen") { $("dialog").close(); return desktop.reopen(id); }
  }
  if (name==="allow"||name==="deny") return answer(name==="allow");
  if (name==="close") return $("dialog").close();
  if (!state) return;
  if (busy && ["read","create","stage","revert","apply","discard","choose"].includes(name))
    return toast("Wait for the current action to finish.");
  switch(name) {
    case "agent":
    case "workflow": {
      if (dirty||busy||state.edits.length) return toast("Resolve current edits first.");
      const value=$("prompt").value.trim();
      if (name==="workflow"&&!value) return toast("Enter a task in the composer first.");
      $("dialog").close();
      await run(name,{text:name==="agent"?id:id+" "+value});
      return;
    }
    case "custom": {
      if (dirty||busy) return toast("Finish your current action or stage your edits.");
      const {mode:next,prompt}=state.commands[id];
      const value=$("prompt").value;
      $("prompt").value=prompt.includes("{{input}}")?prompt.replaceAll("{{input}}",()=>value):prompt+" "+value;
      setMode(next);
      return openTab("");
    }
    case "tests": return testOptions();
    case "saveTests":
      await run("configure",{image:$("testImage").value,text:$("testCommand").value,options:{
        test_timeout:+$("test_timeout").value,task_minutes:+$("task_minutes").value,rounds:+$("rounds").value,
        check:$("extraChecks").value.split("\n").map(v=>v.trim()).filter(Boolean),
        context_chars:+$("context_chars").value,review_model:$("reviewModel").value.trim()}});
      $("dialog").close();
      toast("Test configuration updated");
      return;
    case "verify": case "repair":
      if (name==="repair"&&!state.model) return settings();
      await run(name);
      if (state.edits.length) openTab("changes");
      return toast(state.verification.passed?"Checks passed":"Review the test report");
    case "note": return reviewLine(id);
    case "saveNote": {
      const [f,i]=id.split(":").map(Number);
      await run("comment",{path:state.diff[f].path,line:i,text:$("feedback").value});
      return $("dialog").close();
    }
    case "revise":
      if (!state.model) return settings();
      await run("revise");
      return toast("Review the updated proposal");
    case "shellToggle":
      await run(shellActive?"shellEnd":"shellStart");
      shellState((await api("live")).shell);
      return vt?vt.focus():$("command").focus();
    case "loadPreview":
      if (!$("address")) return;
      await desktop.stopPreview();
      previewURL=$("address").value.trim();
      previewActive=true;
      $("previewStatus").textContent="Connecting…";
      try {
        previewMetrics(await desktop.preview(previewURL,previewRect()));
        layoutPreview();
      } catch (e) {
        if ($("previewStatus")) $("previewStatus").textContent=e.message;
        throw e;
      }
      return;
    case "watch": {
      if (watched) return stopWatching();
      const pr=await run("checks");
      watched={number:pr.number,sha:pr.sha,branch:state.branch,remote:state.remote,until:Date.now()+3600000};
      if ($("watch")) $("watch").textContent="Stop watching";
      toast("Watching PR #"+pr.number+" for one hour. Repairs need your approval.");
      return watchChecks();
    }
    case "checks": {
      const pr=await run("checks");
      if ($("ci")) $("ci").innerHTML='<p>PR #'+pr.number+' · '+esc(pr.sha.slice(0,8))+'</p>'+
        (pr.checks.map(c=>'<p>'+esc(c.name)+' · '+esc(c.status)+'</p>').join("")||"<p>No checks reported.</p>")+
        (pr.checks.some(failedCheck)?
          button("fixCi","Repair failing checks","primary"):"");
      return;
    }
    case "fixCi":
      stopWatching();
      if (!state.test) return testOptions();
      await run("fixCi");
      return openTab("agents");
    case "draft":
      return modal("Draft pull request",'<label for="prTitle">Title</label><input id="prTitle"><label for="prBase">Base branch</label>'+
        '<input id="prBase" value="main"><p>GitHub will receive this title and your existing branch after confirmation.</p>',button("publishDraft","Review draft","primary"));
    case "publishDraft": {
      const text=$("prTitle").value,base=$("prBase").value;
      $("dialog").close();
      return toast("Created draft PR #"+await run("draft",{text,base}));
    }
    case "prev": return move(-1);
    case "next": return move(1);
    case "history": return historySearch();
    case "findHistory": return findHistory();
    case "fork": {
      if (busy||dirty) return toast("Finish the current action or stage your edits.");
      if (state.comments.length) return toast("Send or remove review notes before branching.");
      const key=await run("fork");
      return toast("Forked thread · "+key);
    }
    case "search": return palette();
    case "commands": return palette(true);
    case "projects": return projects();
    case "permissions": return accessDetails();
    case "openMenu":
      return modal("Open",'<div class="choices">'+button("quickOpen",icon("files")+"Find a file","")+
        button("files",icon("folder")+"Project files","")+
        (desktop?button("folder",icon("addFolder")+"Open folder…",""):"")+button("github",icon("github")+"GitHub","")+'</div>',"");
    case "chat": return openTab("");
    case "files": case "github": return openTab(name);
    case "reviewDiff": return openTab("changes");
    case "new": case "resume":
      if (busy||dirty) return toast("Finish your current action or stage your edits.");
      await run(name,{id});
      uploads=[];selected=[]; current=""; attachments();
      $("prompt").value="";
      setMode(state.mode);
      return openTab("");
    case "settings": return settings();
    case "list": {
      const models=await run("catalogue",connection());
      if ($("models")) {
        $("models").innerHTML=models.map(m=>'<option value="'+esc(m.id)+'" label="'+
          esc([m.tools===true?"Tools":m.tools===false?"No tools":"",m.context?m.context+" context":""].filter(Boolean).join(" · "))+'"></option>').join("");
        $("error").textContent=models.length+" available · select or type an ID";
        $("modelId").focus();
        $("modelId").showPicker?.();
      }
      return;
    }
    case "save":
      await run("model",connection());
      $("dialog").close();
      return toast("Model settings saved");
    case "ping": {
      const result=await run("ping");
      if ($("error")) $("error").textContent=result;
      return;
    }
    case "modes":
      $("menu").innerHTML=Object.entries(modes).map(([key,[title,desc]])=>
        button("choose","<span>"+title+"<small>"+desc+"</small></span>",mode===key?"active":"",'data-id="'+key+'"')).join("");
      $("menu").hidden=!$("menu").hidden;
      return;
    case "choose": setMode(id); return $("prompt").focus();
    case "threads":
      $("recent").hidden=!$("recent").hidden;
      $("repoToggle").setAttribute("aria-expanded",String(!$("recent").hidden));
      return;
    case "monitor": {
      openTab("agents");
      const target=Array.from($("content").querySelectorAll("[data-job]")).find(el=>el.dataset.job===id);
      if (target) {
        target.querySelector("details").open=true;
        target.scrollIntoView({block:"nearest"});
      }
      return;
    }
    case "quickOpen":
      if (dirty||busy) return toast("Finish your current action or stage your edits.");
      return pick(true);
    case "openFile":
      if (dirty||busy) return toast("Finish your current action or stage your edits.");
      $("dialog").close();
      current="";
      openTab("files");
      return read(id);
    case "attach": return pick();
    case "selectFile":
      if (!selected.includes(id)) selected.push(id);
      $("dialog").close();
      attachments(); return $("prompt").focus();
    case "upload": return $("upload").click();
    case "removeUpload": uploads.splice(Number(id),1);return attachments();
    case "detach": selected.splice(Number(id),1); return attachments();
    case "send": return send();
    case "auto": case "parallel":
      setMode(name); return openTab("");
    case "review": case "explore":
      if (dirty||busy) return toast("Finish your current action or stage your edits.");
      openTab("");
      setMode(name==="review"?"review":"plan");
      $("prompt").value=name==="review"?"Review this project's code for correctness and missing tests.":"Explain this codebase, its entry points, and how the main modules fit together.";
      return $("prompt").focus();
    case "terminal":
      $("term").hidden=!$("term").hidden;
      if (!$("term").hidden) vt?vt.focus():$("command").focus();
      return;
    case "clear": vt?.clear(); $("log").textContent=""; commandHistory.length=historyIndex=0; return;
    case "read": return read(id);
    case "create":
      if (dirty) return toast("Stage or revert your current edits.");
      modal("New file",'<label for="path">Project-relative path</label><input id="path" placeholder="src/example.py">',button("createFile","Open editor","primary"));
      return $("path").focus();
    case "createFile": {
      const path=$("path").value.trim();
      if (!path || state.files.includes(path)) throw new Error("Use a new project path.");
      $("dialog").close();
      return read(path,true);
    }
    case "revert": dirty=false; return read(current,!state.files.includes(current));
    case "moveFile": case "removeFile": {
      if (dirty) return toast("Stage the current edit first.");
      const del=name==="removeFile";
      return modal(del?"Stage deletion?":"Move or rename",'<p>'+esc(current)+'</p>'+
        (del?'<p>This removal will appear in Review changes.</p>':'<label for="toPath">New project-relative path</label><input id="toPath" value="'+esc(current)+'"><p>Review detected import updates before applying.</p>'),
        button("close","Cancel")+button("changePath",del?"Stage deletion":"Stage move",del?"danger":"primary",'data-id="'+(del?"delete":"move")+'"'));
    }
    case "changePath": {
      const text=id==="delete"?"":$("toPath").value.trim();
      $("dialog").close();
      await run("move",{path:current,original:originalDigest,text,confirm:id});
      current="";
      return openTab("changes");
    }
    case "stage": return stage();
    case "refresh":
      await run("refresh");
      if (current && state.files.includes(current)) return read(current);
      $("file").innerHTML="";return;
    case "splitView": {
      const picks=markedHunks();
      splitView=!splitView;
      changes();
      document.querySelectorAll(".pickHunk").forEach(el=>el.checked=picks.includes(Number(el.value)));
      return selectionBar();
    }
    case "clearPicks":
      document.querySelectorAll(".pickHunk").forEach(el=>el.checked=false);
      return selectionBar();
    case "keep": case "reject": case "reviewUndo": case "reviewRedo": {
      const decision=({reviewUndo:"undo",reviewRedo:"redo"})[name]||name;
      await run("selectHunks",{decision,ids:markedHunks()});
      current="";
      return toast("Proposal updated. No files written.");
    }
    case "discard": case "apply":
      return modal(name==="apply"?"Apply all changes?":"Discard all changes?",
        "<p>"+(name==="apply"?"Write the reviewed proposal to disk.":"Remove the pending edits from this session.")+"</p><pre>"+
        esc(state.edits.join("\n"))+"</pre>",button("close","Cancel")+button("confirm",name==="apply"?"Apply changes":"Discard",name==="apply"?"primary":"danger",'data-id="'+name+'"'));
    case "confirm": {
      $("dialog").close();
      const result=await run(id,{confirm:id});
      return toast(result || "Proposal discarded");
    }
    case "cancel": case "continue": case "collect":
      await run(name,{id});
      if (state.edits.length) openTab("changes");
      else toast(name==="cancel"?"Cancellation requested":"Task updated");
      return;
    case "issue": return issue();
    case "import": {
      if (!state.model) return settings();
      const text=$("issue").value;
      $("dialog").close();
      await run("issue",{text});
      return openTab(state.edits.length?"changes":"");
    }
    case "switch": case "branch": case "commit": case "undo": case "recover": {
      const field={switch:"branches",branch:"branchName",commit:"commitMsg"}[name];
      await run(name,{text:field?$(field).value:""});
      current="";
      toast("Workspace updated");
      return openTab("github");
    }
  }
}
document.addEventListener("click",e=>{
  const b=e.target.closest("button");
  if (!e.target.closest("#menu,#mode")) $("menu").hidden=true;
  if (b?.closest(".choices")) $("dialog").close();
  if (b?.dataset.tab && state) openTab(b.dataset.tab===tab?"" : b.dataset.tab);
  if (b?.dataset.act) action(b.dataset.act,b.dataset.id).catch(error);
});
document.addEventListener("keydown",e=>{
  if (e.isComposing||e.defaultPrevented) return;
  if (e.target.closest("#vt") && !(e.ctrlKey&&e.code==="Backquote")) return;
  if (desktop && (e.ctrlKey||e.metaKey) && ["+","=","-","0"].includes(e.key)) {
    e.preventDefault();
    return zoom(e.key==="0"?0:e.key==="-"?-1:1).catch(error);
  }
  if (desktop && e.key==="F11") {e.preventDefault();return desktop.fullscreen();}
  if ($("dialog").open||$("approval").open) return;
  if (e.key==="Escape") {
    if (!$("menu").hidden) $("menu").hidden=true;
    else if (!$("term").hidden) $("term").hidden=true;
    else if (tab) openTab("");
    return;
  }
  if (e.target===$("prompt") && !e.ctrlKey && !e.metaKey && !e.isComposing &&
      ((e.key==="/"&&!e.target.value)||(e.key==="@"&&/(^|\s)$/.test(e.target.value.slice(0,e.target.selectionStart))))) {
    e.preventDefault();
    return action(e.key==="@"?"attach":"commands").catch(error);
  }
  if (e.ctrlKey||e.metaKey) {
    const key=e.key.toLowerCase();
    if (tab==="changes" && !e.target.closest("input:not(.pickHunk),textarea,[contenteditable]") && (key==="z"||key==="y")) {
      const redo=key==="y"||e.shiftKey;
      if (redo?state.review.redo:state.review.undo) {
        e.preventDefault();
        return action(redo?"reviewRedo":"reviewUndo").catch(error);
      }
    }
    if (key==="c" && shellActive && e.target===$("command") && e.target.selectionStart===e.target.selectionEnd) {
      e.preventDefault();
      return api("shellInput",{text:"\x03"}).catch(error);
    }
    if (key==="w" && desktop) {e.preventDefault();return desktop.close();}
    if (e.target===$("command") && ["k","l"].includes(key)) {e.preventDefault();return action("clear");}
    const act=e.shiftKey ? {o:"new",g:"reviewDiff",s:"toggle",f:"history"}[key] :
      {k:"search",n:"new",p:"quickOpen",s:"stage",o:desktop?"folder":"projects",b:"toggle",j:"terminal",
       ",":"settings","[":"prev","]":"next",Backquote:"terminal"}[e.code==="Backquote"?"Backquote":key];
    if (act) {e.preventDefault();action(act).catch(error);return;}
  }
  if (e.target===$("command") && ["ArrowUp","ArrowDown"].includes(e.key)) {
    e.preventDefault();
    historyIndex=Math.max(0,Math.min(commandHistory.length,historyIndex+(e.key==="ArrowUp"?-1:1)));
    $("command").value=commandHistory[historyIndex]||"";
  }
  if (e.key==="Enter"&&!e.shiftKey) {
    if (e.target===$("prompt")) {e.preventDefault();action("send").catch(error);}
    if (e.target===$("command")) command().catch(error);
  }
});
window.addEventListener("beforeunload",e=>{
  if (dirty||busy||state?.edits.length&&!state.saved) {e.preventDefault();e.returnValue=true;}
});
api("state").then(data=>{
  state=data; mode=data.mode;
  $("project").insertAdjacentHTML("beforeend",icon("down"));
  for (const id of ["localProject","permissions","commitMenu","openMenu"]) $(id).insertAdjacentHTML("beforeend",icon("down"));
  render(); poll(); syncProjects().catch(error);
  $("prompt").focus();
}).catch(e=>{connected(false);$("notice").textContent=e.message;});
