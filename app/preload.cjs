const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('vroom', Object.freeze({
  call: (method, ...params) => ipcRenderer.invoke('vroom:call', method, params),
  login: enabled => ipcRenderer.invoke('vroom:login', enabled),
  phoneLink: action => ipcRenderer.invoke('vroom:phoneLink', action),
  recordingFolder: useLocal => ipcRenderer.invoke('vroom:recordingFolder', useLocal),
  importMap: bounds => ipcRenderer.invoke('vroom:mapImport', bounds),
  exportRace: (title, attempt, reference) => ipcRenderer.invoke('vroom:export', title, attempt, reference)
}));
