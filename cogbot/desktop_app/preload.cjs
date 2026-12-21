"use strict";
const {contextBridge, ipcRenderer} = require("electron");

// Expose capabilities, never the IPC object, file paths supplied by the renderer or shell commands.
contextBridge.exposeInMainWorld("cogbotDesktop", {
  platform: process.platform,
  preview: (address,rect) => ipcRenderer.invoke("preview:open",address,rect),
  bounds: rect => ipcRenderer.invoke("preview:bounds",rect),
  metrics: () => ipcRenderer.invoke("preview:status"),
  stopPreview: () => ipcRenderer.invoke("preview:close"),
  openFolder: () => ipcRenderer.invoke("project:choose"),
  taskState: (count,done) => ipcRenderer.invoke("tasks:state",count,done),
  preferences: (key,value) => ipcRenderer.invoke("desktop:settings",key,value),
  checkUpdate: () => ipcRenderer.invoke("desktop:check"),
  recent: () => ipcRenderer.invoke("project:recent"),
  reopen: id => ipcRenderer.invoke("project:reopen", id),
  zoom: step => ipcRenderer.invoke("appearance:zoom", step),
  pointer: enabled => ipcRenderer.invoke("appearance:pointer", enabled),
  fullscreen: () => ipcRenderer.invoke("window:fullscreen"),
  close: () => ipcRenderer.invoke("window:close")
});
