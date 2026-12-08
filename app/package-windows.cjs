const { copyFileSync, cpSync, existsSync, mkdirSync, readFileSync, rmSync, writeFileSync } = require('node:fs');
const { dirname, join } = require('node:path');

if (process.platform !== 'win32' || process.arch !== 'x64') {
  throw new Error('Build the vroom Windows package on x64 Windows.');
}
const appDir = __dirname;
const root = dirname(appDir);
const runtime = dirname(require('electron'));
const release = join(appDir, 'release', 'vroom-win32-x64');
const resources = join(release, 'resources');
const shell = join(resources, 'app');
const backend = join(resources, 'backend');
if (!existsSync(join(appDir, 'dist', 'index.html'))) throw new Error('Build the renderer before packaging.');

for (const directory of [shell, backend]) mkdirSync(directory, { recursive: true });
const packagedVersion = join(release, 'version');
if (!existsSync(join(release, 'vroom.exe')) || !existsSync(packagedVersion) ||
    readFileSync(packagedVersion, 'utf8') !== readFileSync(join(runtime, 'version'), 'utf8')) {
  cpSync(runtime, release, { recursive: true, filter: source => !source.endsWith('electron.exe') });
  copyFileSync(join(runtime, 'electron.exe'), join(release, 'vroom.exe'));
}
writeFileSync(join(shell, 'package.json'), JSON.stringify({ name: 'vroom', version: '0.2.0', main: 'main.cjs' }));
for (const file of ['main.cjs', 'preload.cjs']) copyFileSync(join(appDir, file), join(shell, file));
// Replace the screen files outright so old builds don't pile up.
rmSync(join(shell, 'dist'), { recursive: true, force: true });
cpSync(join(appDir, 'dist'), join(shell, 'dist'), { recursive: true });
for (const file of [
  'analysis_tools.py', 'car_catalog.json', 'clip_capture.py', 'desktop_service.py', 'fh6_tracks.json', 'garage.py', 'instance.py', 'library.py',
  'memories.py', 'music.py', 'phone_view.py', 'phone_dashboard.html', 'race_export.py', 'race_history.py', 'race_geometry.py', 'race_performance.py', 'race_engineer.py', 'engineer_ai.py', 'race_models.py', 'recorder.py',
  'recording_storage.py', 'replay_map.py', 'spotify_link.py', 'startup.py', 'telemetry.py', 'video_library.py', 'vroom_icon.png'
]) copyFileSync(join(root, file), join(backend, file));
for (const file of ['README.md', 'THIRD_PARTY_NOTICES.md']) copyFileSync(join(root, file), join(release, file));
console.log('Packaged vroom at ' + join(release, 'vroom.exe'));
