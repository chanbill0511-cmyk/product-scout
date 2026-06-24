const { contextBridge, ipcRenderer } = require('electron');

// 暴露安全的 API 给渲染进程
contextBridge.exposeInMainWorld('electronAPI', {
  // 获取应用信息
  getAppVersion: () => '1.0.0',

  // 监听后端状态
  onStatus: (callback) => ipcRenderer.on('status', (_, msg) => callback(msg)),

  // 平台信息
  platform: process.platform,
});