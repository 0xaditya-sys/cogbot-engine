"use strict";
const {app, BrowserWindow, Menu, dialog, ipcMain, shell} = require("electron");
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
let prefs = {zoom:1, pointer:false, folders:[]};
let prefsFile;
let pending = 0;

function preferences() {
  prefsFile = path.join(app.getPath("userData"), "workspace.json");
  try {
    const saved = JSON.parse(fs.readFileSync(prefsFile,"utf8"));
    if (scales.includes(saved.zoom)) prefs.zoom=saved.zoom;
    prefs.pointer=saved.pointer===true;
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
    windows.set(id,{win,folder,origin});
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

app.setName("Cogbot");
if (win32) app.setAppUserModelId("com.cogbot.desktop");
app.on("window-all-closed",()=>{if (!pending) app.quit();});
app.whenReady().then(async()=>{
  Menu.setApplicationMenu(null);
  preferences();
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
}).catch(e=>{
  // Never put a URL bearing a credential in a native error dialog.
  dialog.showErrorBox("Could not open Cogbot",String(e.message).replace(/http:\S+/g,"the local workspace"));
  app.exit(1);
});
