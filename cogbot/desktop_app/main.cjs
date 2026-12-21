"use strict";
const {app, BrowserWindow, WebContentsView, Menu, Tray, Notification, dialog, ipcMain, shell} = require("electron");
const {spawn} = require("node:child_process");
const {createInterface} = require("node:readline");
const {once} = require("node:events");
const fs = require("node:fs");
const path = require("node:path");
const crypto = require("node:crypto");

const win32 = process.platform === "win32";
const windows = new Map();
const scales = [0.67, 0.75, 0.8, 0.9, 1, 1.1, 1.25, 1.5, 1.75, 2];
const projects = new Map();
let prefs = {zoom:1, pointer:false, folders:[], background:true, notify:true, automatic:false};
let prefsFile;
let pending = 0;

function preferences() {
  prefsFile = path.join(app.getPath("userData"), "workspace.json");
  try {
    const saved = JSON.parse(fs.readFileSync(prefsFile,"utf8"));
    if (scales.includes(saved.zoom)) prefs.zoom=saved.zoom;
    prefs.pointer=saved.pointer===true;
    prefs.background=saved.background!==false;
    prefs.notify=saved.notify!==false;
    prefs.automatic=saved.automatic===true;
    if(typeof saved.next==="string") prefs.next=saved.next;
    if (Array.isArray(saved.folders)) prefs.folders=saved.folders.filter(p=>typeof p==="string" && path.isAbsolute(p)).slice(0,8);
  } catch { /* first launch or interrupted write */ }
  for (const folder of prefs.folders) projects.set(crypto.randomUUID(),folder);
}
function remember() {
  try {
    fs.writeFileSync(prefsFile+".tmp",JSON.stringify(prefs),{mode:0o600});
    fs.renameSync(prefsFile+".tmp",prefsFile);
  } catch { /* Preferences are optional on read-only profiles. */ }
}

function endpoint(line) {
  if (!/^http:\/\/127\.0\.0\.1:\d{1,5}\/#[-_a-zA-Z0-9]{43}$/.test(line)) throw Error("Invalid local workspace endpoint.");
  return line;
}
async function startEngine(folder) {
  const bin = app.isPackaged
    ? path.join(process.resourcesPath,"engine",win32?"CogbotEngine.exe":"CogbotEngine")
    : (process.env.COGBOT_PYTHON || (win32?"python":"python3"));
  const prefix = app.isPackaged?[]:["-I",path.resolve(__dirname,"../start.py")];
  const child=spawn(bin,[...prefix,"web","--lite","--no-open","--repo",folder],{
    cwd:app.getPath("userData"),windowsHide:true,stdio:["pipe","pipe","pipe"],
    env:{...process.env,PYTHONUTF8:"1",COGBOT_DESKTOP_CHILD:"1"}
  });
  const lines=createInterface({input:child.stdout});
  child.stderr.resume();
  let timeout;
  try {
    const url=await new Promise((resolve,reject)=>{
      timeout=setTimeout(()=>reject(Error("Project startup timed out.")),90000);
      child.once("error",()=>reject(Error("Could not launch the packaged Cogbot engine.")));
      child.once("exit",()=>reject(Error("Engine closed. Check the folder and Git installation.")));
      lines.on("line",line=>{
        if (line.startsWith("http://127.0.0.1:")) {
          try { resolve(endpoint(line)); } catch(e) { reject(e); }
        }
      });
    });
    return {child,url};
  } catch(e) {
    child.kill();
    throw e;
  } finally {
    clearTimeout(timeout);
    lines.close();
    child.stdout.resume();
  }
}

function dispose(child) {
  if (!child || child.exitCode!==null) return;
  child.stdin.end();
  const alarm=setTimeout(()=>child.kill(),3000);
  alarm.unref();
  child.once("exit",()=>clearTimeout(alarm));
}

async function open(folder, attachedURL) {
  if (folder) {
    folder=fs.realpathSync(folder);
    if (!fs.statSync(folder).isDirectory()) throw Error("Choose a project folder.");
    for (const current of windows.values()) {
      if (current.folder===folder) {
        current.hiddenForTasks=false;
        current.win.show();
        current.win.restore();
        current.win.focus();
        return;
      }
    }
  }
  pending++;
  let win, child;
  try {
    const engine=attachedURL?{url:endpoint(attachedURL)}:await startEngine(folder);
    child=engine.child;
    win=new BrowserWindow({
      title:"Cogbot",backgroundColor:"#181818",width:1340,height:860,minWidth:780,minHeight:520,
      show:false,autoHideMenuBar:true,
      ...(win32?{titleBarStyle:"hidden",titleBarOverlay:{color:"#181818",symbolColor:"#d1d1d1",height:40}}:{}),
      webPreferences:{
        preload:path.join(__dirname,"preload.cjs"),contextIsolation:true,sandbox:true,nodeIntegration:false,
        partition:"workspace-"+crypto.randomUUID(),spellcheck:false,webSecurity:true
      }
    });
    const wc=win.webContents;
    const id=wc.id;
    const origin=new URL(engine.url).origin;
    windows.set(id,{win,folder,origin,active:0,hiddenForTasks:false});
    win.on("close",event=>hideUntilDone(event,windows.get(id)));
    win.on("closed",()=>closePreview(windows.get(id)));
    win.on("closed",()=>{windows.delete(id);dispose(child);});
    child?.once("exit",()=>{
      if (!win.isDestroyed()) {
        dialog.showErrorBox("Cogbot","The local engine stopped. Reopen the project to continue.");
        win.destroy();
      }
    });
    wc.session.setPermissionRequestHandler((_wc,_permission,cb)=>cb(false));
    wc.session.setPermissionCheckHandler(()=>false);
    wc.session.on("will-download",event=>event.preventDefault());
    wc.on("will-navigate",e=>e.preventDefault());
    wc.on("will-attach-webview",e=>e.preventDefault());
    wc.setWindowOpenHandler(({url})=>{
      if (/^https:\/\/github\.com\/[a-z0-9_.-]+\/[a-z0-9_.-]+(?:\/compare\/[^\s]*)?$/i.test(url)) {
        shell.openExternal(url).catch(()=>{});
      }
      return {action:"deny"};
    });
    wc.on("will-prevent-unload",e=>{
      const answer=dialog.showMessageBoxSync(win,{
        type:"warning",buttons:["Keep working","Close"],defaultId:0,cancelId:0,
        message:"Close this project?",detail:"A task is running or unsaved changes may be lost."
      });
      if (answer===1) e.preventDefault();
    });
    await win.loadURL(engine.url);
    wc.setZoomFactor(prefs.zoom);
    if (folder) {
      prefs.folders=[folder,...prefs.folders.filter(p=>p!==folder)].slice(0,8);
      if (![...projects.values()].includes(folder)) projects.set(crypto.randomUUID(),folder);
      remember();
    }
    win.show();
  } catch (e) {
    if (win && !win.isDestroyed()) win.destroy();
    else dispose(child);
    throw e;
  } finally { pending--; }
}

function handle(name,fn) {
  ipcMain.handle(name,async(e,...args)=>{
    const ctx=windows.get(e.sender.id);
    if (!ctx || !e.senderFrame || e.senderFrame!==e.sender.mainFrame ||
        new URL(e.senderFrame.url).origin!==ctx.origin) throw Error("Unknown workspace.");
    return fn(ctx,...args);
  });
}
async function choose(parent) {
  const options={title:"Open project in Cogbot",properties:["openDirectory"]};
  const result=parent?await dialog.showOpenDialog(parent,options):await dialog.showOpenDialog(options);
  if (!result.canceled) await open(result.filePaths[0]);
}
handle("project:choose",({win})=>choose(win));
handle("project:recent",({folder})=>({
  pointer:prefs.pointer,zoom:prefs.zoom,
  items:[...projects].filter(([,d])=>d!==folder && prefs.folders.includes(d))
    .map(([id,d])=>({id,name:path.basename(d),folder:d}))
}));
handle("project:reopen",(_,id)=>{
  const folder=projects.get(id);
  if (!folder || !prefs.folders.includes(folder)) throw Error("Unknown project.");
  return open(folder);
});
handle("appearance:zoom",({win},step)=>{
  if (![-1,0,1].includes(step)) return prefs.zoom;
  const wc=win.webContents;
  const zoom=scales.reduce((a,b)=>Math.abs(a-wc.getZoomFactor())<Math.abs(b-wc.getZoomFactor())?a:b);
  prefs.zoom=step===0?1:scales[Math.max(0,Math.min(scales.length-1,scales.indexOf(zoom)+step))];
  wc.setZoomFactor(prefs.zoom);
  remember();
  return prefs.zoom;
});
handle("appearance:pointer",(_,enabled)=>{prefs.pointer=enabled===true;remember();});
handle("window:fullscreen",({win})=>win.setFullScreen(!win.isFullScreen()));
handle("window:close",({win})=>win.close());

// A dev server gets its own sandbox, cookie jar and page with no preload.
function closePreview(ctx) {
  const view=ctx.preview;
  if (!view) return;
  ctx.preview=null;
  if (!ctx.win.isDestroyed()) ctx.win.contentView.removeChildView(view);
  if (!view.webContents.isDestroyed()) view.webContents.close({waitForBeforeUnload:false});
}
function positionPreview(ctx,rect) {
  const view=ctx.preview;
  if (!view) return;
  if (!rect) return view.setVisible(false);
  const factor=ctx.win.webContents.getZoomFactor();
  const [width,height]=ctx.win.getContentSize();
  const [x,y,w,h]=rect.map(v=>Math.round(v*factor));
  if (![x,y,w,h].every(Number.isFinite)||y<60||x<0||h<1||w<1||x>=width||y>=height)
    return view.setVisible(false);
  view.setBounds({x,y,width:Math.min(w,width-x),height:Math.min(h,height-y)});
  view.setVisible(true);
}
handle("preview:bounds",positionPreview);
handle("preview:close",closePreview);
handle("preview:status",ctx=>ctx.metrics);
handle("preview:open",async(ctx,address,rect)=>{
  const url=new URL(address);
  if (url.protocol!=="http:" || !["localhost","127.0.0.1","[::1]"].includes(url.hostname)
      || url.username || url.password || Number(url.port)<1024 ||
      [...windows.values()].some(w=>new URL(w.origin).port===url.port))
    throw Error("Enter a local HTTP dev server address with a port above 1023.");
  closePreview(ctx);
  const view=new WebContentsView({webPreferences:{
    partition:"preview-"+crypto.randomUUID(),sandbox:true,contextIsolation:true,nodeIntegration:false,
    webSecurity:true,webviewTag:false,disableDialogs:true
  }});
  ctx.preview=view;
  ctx.metrics={errors:0,failed:0,status:0};
  const metrics=ctx.metrics, wc=view.webContents;
  wc.setWindowOpenHandler(()=>({action:"deny"}));
  wc.session.setPermissionRequestHandler((_w,_p,cb)=>cb(false));
  wc.session.setPermissionCheckHandler(()=>false);
  wc.session.on("will-download",event=>event.preventDefault());
  wc.session.webRequest.onBeforeRequest((details,callback)=>{
    const target=new URL(details.url);
    const local=target.origin===url.origin || (target.protocol==="ws:"&&target.host===url.host);
    callback({cancel:!local});
  });
  wc.session.webRequest.onCompleted(d=>{
    if (d.resourceType==="mainFrame") metrics.status=d.statusCode;
    if (d.statusCode>=400) metrics.failed++;
  });
  wc.session.webRequest.onErrorOccurred(()=>metrics.failed++);
  wc.on("console-message",(event,level)=>{
    if (event.level==="error"||level===3||level==="error") metrics.errors++;
  });
  ctx.win.contentView.addChildView(view);
  positionPreview(ctx,rect);
  try {
    await wc.loadURL(url.href);
    return metrics;
  } catch {
    if (ctx.preview===view) closePreview(ctx);
    throw Error("Preview unavailable. Check that your local server is running.");
  }
});

let tray, quitting=false, checking=null, updateStatus="";
const updates=require("./updates.cjs");
const updateRoot=()=>path.join(app.getPath("userData"),"desktop-versions");
function notify(ctx, title, body) {
  if (!prefs.notify || !Notification.isSupported()) return;
  const notification=new Notification({title,body,silent:true});
  notification.on("click",()=>{if(!ctx.win.isDestroyed()){ctx.win.show();ctx.win.focus();}});
  notification.show();
}
function monitor(ctx, count, completed) {
  if(!Number.isInteger(count)||count<0||count>30) throw Error("Invalid task count.");
  ctx.active=count;
  if(completed) notify(ctx,"Cogbot task finished","Open Agents to review the result.");
  if(!count && ctx.hiddenForTasks) {
    ctx.hiddenForTasks=false;
    ctx.win.showInactive();
  }
}
function hideUntilDone(event,ctx) {
  if(quitting||!prefs.background||!ctx.active) return;
  event.preventDefault();
  closePreview(ctx);
  ctx.hiddenForTasks=true;
  ctx.win.hide();
  app.getFileIcon(process.execPath).then(image=>{
    if(quitting||tray||image.isEmpty()) return;
    tray=new Tray(image);
    const restore=()=>{for(const c of windows.values()){c.hiddenForTasks=false;c.win.show();}};
    tray.setToolTip("Cogbot");
    tray.setContextMenu(Menu.buildFromTemplate([{label:"Show Cogbot",click:restore},{label:"Quit",click:()=>app.quit()}]));
    tray.on("click",restore);
  }).catch(()=>{});
}
function checkUpdate(ctx){
  if(!app.isPackaged || process.env.COGBOT_NO_UPDATE_CHECK) return Promise.resolve("Updates disabled for this launch.");
  if(checking) return checking;
  updateStatus="Checking GitHub…";
  checking=updates.check(updateRoot(),app.getVersion()).then(version=>{
    if(version){
      prefs.next=version;
      remember();
      notify(ctx,"Cogbot update ready","Restart to open the new version.");
    }
    return updateStatus=version?"Version "+version+" is ready. Restart Cogbot.":"Up to date.";
  }).catch(()=>updateStatus="Update unavailable. Your current installation is unchanged.")
    .finally(()=>{checking=null;});
  return checking;
}
handle("tasks:state",(ctx,count,done)=>monitor(ctx,count,done===true));
handle("desktop:settings",(_,key,value)=>{
  if(["notify","background","automatic"].includes(key)&&typeof value==="boolean"){
    prefs[key]=value;
    remember();
  }
  return {notify:prefs.notify,background:prefs.background,automatic:prefs.automatic,packaged:app.isPackaged,updateStatus};
});
handle("desktop:check",ctx=>checkUpdate(ctx));
app.on("before-quit",()=>{quitting=true;});
app.on("activate",()=>{for(const c of windows.values()) c.win.show();});

app.setName("Cogbot");
if (win32) app.setAppUserModelId("com.cogbot.desktop");
app.on("window-all-closed",()=>{if (!pending) app.quit();});
app.whenReady().then(async()=>{
  Menu.setApplicationMenu(null);
  preferences();
  const standalone=app.isPackaged && !process.argv.includes("--attached-workspace") && !process.env.COGBOT_NO_UPDATE_CHECK;
  if(standalone && prefs.automatic && prefs.next) {
    const exe=updates.installed(updateRoot(),prefs.next,app.getVersion());
    if(exe) {
      const child=spawn(exe,process.argv.filter(a=>a.startsWith("--project=")),{detached:true,stdio:"ignore"});
      const started=await new Promise(resolve=>{
        child.once("spawn",()=>resolve(true));
        child.once("error",()=>resolve(false));
      });
      if(started){child.unref();return app.quit();}
    }
  }
  if (process.argv.includes("--attached-workspace")) {
    const input=createInterface({input:process.stdin});
    const [line]=await once(input,"line");
    input.close();
    await open(null,line);
  } else {
    const arg=process.argv.find(x=>x.startsWith("--project="));
    const recent=prefs.folders.find(d=>fs.existsSync(d));
    if (arg) await open(arg.slice("--project=".length));
    else if (recent) await open(recent);
    else await choose();
  }
  if (!windows.size) app.quit();
  else if(standalone && prefs.automatic) checkUpdate(windows.values().next().value);
}).catch(e=>{
  // Never put a URL bearing a credential in a native error dialog.
  dialog.showErrorBox("Could not open Cogbot",String(e.message).replace(/http:\S+/g,"the local workspace"));
  app.exit(1);
});
