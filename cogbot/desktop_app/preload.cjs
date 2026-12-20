"use strict";
const {contextBridge, ipcRenderer} = require("electron");

// Expose capabilities, never the IPC object, file paths supplied by the renderer or shell commands.
contextBridge.exposeInMainWorld("cogbotDesktop", {
  platform: process.platform,
  openFolder: () => ipcRenderer.invoke("project:choose"),
  recent: () => ipcRenderer.invoke("project:recent"),
  reopen: id => ipcRenderer.invoke("project:reopen", id),
  zoom: step => ipcRenderer.invoke("appearance:zoom", step),
  pointer: enabled => ipcRenderer.invoke("appearance:pointer", enabled),
  fullscreen: () => ipcRenderer.invoke("window:fullscreen"),
  close: () => ipcRenderer.invoke("window:close")
});
