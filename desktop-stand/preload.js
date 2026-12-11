const { contextBridge, ipcRenderer } = require("electron")

contextBridge.exposeInMainWorld("stand", {
  roster: () => ipcRenderer.invoke("roster"),
  start: (payload) => ipcRenderer.invoke("start", payload),
  onLog: (callback) => ipcRenderer.on("log", (_event, line) => callback(line)),
  close: () => ipcRenderer.send("close"),
  minimize: () => ipcRenderer.send("minimize"),
})
