const { contextBridge, ipcRenderer } = require('electron')

contextBridge.exposeInMainWorld('eidolonCtl', {
  send: (channel) => {
    if (channel === 'win:min' || channel === 'win:max' || channel === 'win:close') {
      ipcRenderer.send(channel)
    }
  },
})
