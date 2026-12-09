const { app, BrowserWindow, clipboard, dialog, ipcMain, Menu, nativeImage, protocol, shell, Tray } = require('electron');
const { isIPv4 } = require('node:net');
const { spawn } = require('node:child_process');
const { readFileSync, writeFileSync } = require('node:fs');
const { open, realpath } = require('node:fs/promises');
const { basename, dirname, join, resolve } = require('node:path');
const { createInterface } = require('node:readline');
const { Readable } = require('node:stream');

protocol.registerSchemesAsPrivileged([
  { scheme: 'vroom-media', privileges: { standard: true, secure: true, stream: true } }
]);
app.commandLine.appendSwitch('autoplay-policy', 'no-user-gesture-required');
const backend = app.isPackaged ? join(process.resourcesPath, 'backend') : join(__dirname, '..');
const fileArg = process.argv.find(value => value.startsWith('--data-dir='));
const data = resolve(fileArg?.slice(11) || process.env.VROOM_DATA_DIR || (app.isPackaged ? app.getPath('userData') : backend));
const idPattern = /^[0-9a-f]{32}$/;
const allowed = new Set([
  'state', 'sessions', 'drive', 'drivePacked', 'driveWindow', 'record', 'video', 'races', 'compare', 'memory', 'sync',
  'garage', 'carName', 'raceCatalog', 'raceCandidates', 'raceLapReferences', 'raceReferences', 'raceName', 'phone', 'forward', 'map', 'mapClear',
  'historicalTimes', 'saveHistoricalTime', 'raceEngineer', 'raceOverview', 'raceEngineerAsk', 'engineerAi', 'engineerAiSet',
  'spotify', 'spotifyControl', 'recordingStorage', 'configureRecordingStorage', 'archiveRecordings',
  'deleteDrive'
]);
const pending = new Map();
let child, ready, window, tray;
let serial = 0;
let quitting = false;
let retryAfter = 0;

// Closing the window quits vroom unless the person opted to keep it recording in the tray.
const prefsFile = () => join(app.getPath('userData'), 'window.json');
function keepInTray(enabled) {
  let prefs = {};
  try { prefs = JSON.parse(readFileSync(prefsFile(), 'utf8')) || {}; } catch {}
  if (typeof enabled === 'boolean') { prefs.background = enabled; writeFileSync(prefsFile(), JSON.stringify(prefs)); }
  return prefs.background === true;
}

function startWorker() {
  return new Promise((resolveReady, rejectReady) => {
    const env = { ...process.env };
    const pathKey = Object.keys(env).find(key => key.toLowerCase() === 'path') || 'PATH';
    env[pathKey] = [join(data, 'tools'), env[pathKey]].join(process.platform === 'win32' ? ';' : ':');
    child = spawn(process.env.VROOM_PYTHON || (process.platform === 'win32' ? 'python.exe' : 'python3'), [
      '-u', join(backend, 'desktop_service.py'), '--data-dir', data, '--port', process.env.VROOM_PORT || '5301'
    ], { windowsHide: true, env, stdio: ['pipe', 'pipe', 'pipe'] });
    child.stdin.on('error', () => {});
    child.stderr.resume();
    // Generous: the first start after an update may copy the drive library to its own folder.
    const startup = setTimeout(() => rejectReady(new Error('vroom could not start its recorder.')), 120000);
    const stop = error => {
      retryAfter = Date.now() + 4000;
      clearTimeout(startup);
      rejectReady(error);
      for (const request of pending.values()) request.reject(error);
      pending.clear();
    };
    createInterface({ input: child.stdout }).on('line', line => {
      let message;
      try { message = JSON.parse(line); } catch { return; }
      if (message.ready) {
        clearTimeout(startup);
        resolveReady();
      }
      if (message.fatal) stop(new Error(message.fatal));
      const request = pending.get(message.id);
      if (!request) return;
      pending.delete(message.id);
      if (message.error) request.reject(new Error(message.error));
      else request.resolve(message.result);
    });
    child.on('error', () => stop(new Error('Python 3.10 or later is required to run the recorder. Add Python to PATH, then reopen vroom.')));
    child.on('exit', () => stop(new Error('The recorder has stopped. Reopen vroom to reconnect.')));
  });
}

async function call(method, params = []) {
  if (!quitting && (!child?.pid || child.exitCode !== null) && Date.now() >= retryAfter) {
    retryAfter = Date.now() + 4000;
    ready = startWorker();
  }
  await ready;
  if (child.exitCode !== null || !child.stdin.writable) throw new Error('The recorder is closed.');
  return new Promise((resolve, reject) => {
    const id = ++serial;
    pending.set(id, { resolve, reject });
    child.stdin.write(JSON.stringify({ id, method, params }) + '\n', error => {
      if (!error) return;
      pending.delete(id);
      reject(new Error('Connection to the recorder was lost.'));
    });
  });
}

function verifySender(event) {
  if (!window || event.sender !== window.webContents || event.senderFrame !== event.sender.mainFrame) {
    throw new Error('This command requires the vroom window.');
  }
}

async function videoResponse(request) {
  const url = new URL(request.url);
  const filename = url.pathname.slice(1);
  if (url.hostname !== 'clip' || !filename.endsWith('.mp4') || !idPattern.test(filename.slice(0, -4))) {
    return new Response(null, { status: 404 });
  }
  let clip;
  try {
    const directory = await call('clipDirectory', [filename.slice(0, -4)]);
    if (!directory) return new Response(null, { status: 404 });
    const root = await realpath(directory);
    const file = await realpath(join(root, filename));
    if (dirname(file) !== root || basename(file) !== filename) return new Response(null, { status: 404 });
    clip = await open(file, 'r');
    const fileInfo = await clip.stat();
    if (!fileInfo.isFile() || !fileInfo.size) return new Response(null, { status: 404 });
    const { size } = fileInfo;
    const range = request.headers.get('range');
    const match = range?.match(/^bytes=(\d*)-(\d*)$/);
    let start = 0, end = size - 1;
    if (range) {
      if (!match || (!match[1] && !match[2])) {
        return new Response(null, { status: 416, headers: { 'Content-Range': 'bytes */' + size } });
      }
      start = match[1] ? Number(match[1]) : Math.max(0, size - Number(match[2]));
      if (match[1] && match[2]) end = Math.min(end, Number(match[2]));
      if (start > end) return new Response(null, { status: 416, headers: { 'Content-Range': 'bytes */' + size } });
    }
    const headers = { 'Content-Type': 'video/mp4', 'Accept-Ranges': 'bytes', 'Content-Length': String(end + 1 - start) };
    if (range) headers['Content-Range'] = `bytes ${start}-${end}/${size}`;
    const status = range ? 206 : 200;
    if (request.method === 'HEAD') return new Response(null, { headers, status });
    const body = Readable.toWeb(clip.createReadStream({ start, end }));
    clip = null; // The stream closes its file handle when reading finishes.
    return new Response(body, { headers, status });
  } catch {
    return new Response(null, { status: 404 });
  } finally {
    await clip?.close().catch(() => {});
  }
}

function login(enabled) {
  if (process.platform !== 'win32') return false;
  if (process.env.VROOM_ROOT_LAUNCHER === '1') return call('startup', [enabled ?? null]);
  const args = app.isPackaged ? ['--background', '--data-dir=' + data] : [__dirname, '--background', '--data-dir=' + data];
  if (typeof enabled === 'boolean') app.setLoginItemSettings({ openAtLogin: enabled, args });
  return app.getLoginItemSettings({ args }).openAtLogin;
}

function openWindow() {
  if (window && !window.isDestroyed()) {
    window.show();
    window.focus();
    return;
  }
  window = new BrowserWindow({
    width: 1440, height: 920, minWidth: 870, minHeight: 630, show: false,
    backgroundColor: '#f4f1ea', title: 'vroom',
    icon: join(backend, 'vroom_icon.png'),
    titleBarStyle: 'hidden', titleBarOverlay: { color: '#f4f1ea', symbolColor: '#16140f', height: 50 },
    webPreferences: { preload: join(__dirname, 'preload.cjs'), contextIsolation: true, sandbox: true, nodeIntegration: false }
  });
  window.webContents.setWindowOpenHandler(() => ({ action: 'deny' }));
  window.webContents.on('will-navigate', event => event.preventDefault());
  window.once('ready-to-show', () => window.show());
  window.on('close', event => {
    if (quitting || !tray || !(keepInTray() || process.argv.includes('--background'))) return;
    event.preventDefault();
    window.hide();
  });
  window.on('closed', () => { window = null; });
  window.loadFile(join(__dirname, 'dist', 'index.html'));
}

if (!app.requestSingleInstanceLock()) app.quit();
else {
  app.on('second-instance', () => openWindow());
  app.on('activate', () => openWindow());
  app.on('window-all-closed', () => { if (!tray || !(keepInTray() || process.argv.includes('--background'))) app.quit(); });
  app.whenReady().then(() => {
    Menu.setApplicationMenu(null);
    ready = startWorker();
    ready.catch(() => {});
    protocol.handle('vroom-media', videoResponse);
    ipcMain.handle('vroom:call', async (event, method, params) => {
      verifySender(event);
      if (!allowed.has(method) || !Array.isArray(params)) throw new Error('Unknown vroom command.');
      return call(method, params);
    });
    ipcMain.handle('vroom:login', (event, enabled) => { verifySender(event); return login(enabled); });
    ipcMain.handle('vroom:keepInTray', (event, enabled) => { verifySender(event); return keepInTray(enabled); });
    ipcMain.handle('vroom:phoneLink', async (event, action) => {
      verifySender(event);
      if (action !== 'open' && action !== 'copy') throw new Error('Choose Open or Copy.');
      const address = await call('phoneUrl');
      if (!address) throw new Error('Turn on Phone view first.');
      const url = new URL(address);
      if (url.protocol !== 'http:' || !isIPv4(url.hostname) || !url.port || url.pathname !== '/' ||
          url.username || url.password || !url.searchParams.get('token')) throw new Error('Invalid phone link.');
      if (action === 'open') await shell.openExternal(url.href);
      else clipboard.writeText(url.href);
    });
    ipcMain.handle('vroom:recordingFolder', async (event, useLocal) => {
      verifySender(event);
      if (useLocal === true) return call('recordingStorageSet', [null]);
      const { folder, reachable, mount } = await call('recordingStorage');
      const selection = await dialog.showOpenDialog(window, {
        title: 'Choose a recordings folder inside Google Drive', defaultPath: reachable ? folder : mount || undefined,
        properties: ['openDirectory', 'createDirectory']
      });
      return selection.canceled ? null : call('recordingStorageSet', [selection.filePaths[0]]);
    });
    ipcMain.handle('vroom:mapImport', async (event, bounds) => {
      verifySender(event);
      const selection = await dialog.showOpenDialog(window, { title: 'Import calibrated route map', properties: ['openFile'],
        filters: [{ name: 'PNG image', extensions: ['png'] }] });
      return selection.canceled ? null : call('mapImport', [selection.filePaths[0], bounds]);
    });
    ipcMain.handle('vroom:export', async (event, title, attempt, reference) => {
      verifySender(event);
      const selection = await dialog.showSaveDialog(window, { title: 'Export a 9:16 ghost replay',
        defaultPath: 'vroom-ghost.mp4', filters: [{ name: 'MP4 video', extensions: ['mp4'] }] });
      if (!selection.canceled && selection.filePath) await call('raceExport', [selection.filePath, title, attempt, reference]);
    });
    const icon = nativeImage.createFromPath(join(backend, 'vroom_icon.png'));
    if (!icon.isEmpty()) {
      tray = new Tray(icon.resize({ width: 20, height: 20 }));
      tray.setToolTip('vroom');
      tray.setContextMenu(Menu.buildFromTemplate([
        { label: 'Open vroom', click: openWindow }, { label: 'Quit vroom', click: () => app.quit() }
      ]));
      tray.on('double-click', openWindow);
    }
    if (!tray || !process.argv.includes('--background')) openWindow();
  });
  app.on('before-quit', event => {
    quitting = true;
    if (!child || child.exitCode !== null || !child.stdin.writable) return;
    event.preventDefault();
    child.stdin.end(JSON.stringify({ method: 'quit' }) + '\n');
    const timeout = setTimeout(() => child.kill(), 22000);
    child.once('exit', () => { clearTimeout(timeout); app.quit(); });
  });
}
