# vroom

A Windows app for recording and replaying drives in Forza Horizon 6. Your data stays on your computer.

## Run

Download and extract the `vroom-studio-windows` artifact from the Windows checks workflow, then open `vroom.exe` inside it. The recorder needs Python 3.10 or later on PATH. If you built the app in this repository, open the root `vroom.exe` to use the existing drive library.

The desktop shell uses Electron, React, and TypeScript. The original Tkinter UI remains available through `python desktop.py` and can read the same drive library when the studio is closed.

In Forza Horizon 6, open Settings, then HUD and Gameplay. Turn Data Out on and set the IP address to `127.0.0.1` and the port to `5301`. vroom and the game must run on the same PC. Open Forza setup in vroom for a reminder of these values.

For telemetry relay integrations, `recorder.listen` accepts an optional `forward_to=('127.0.0.1', PORT)` destination and forwards the original UDP datagrams after receiving them. The recorder also exposes `run_demo(recorder, stop_event)` for generating a synthetic moving drive without Forza; it is intended for previews and development, not as an app command-line mode.

vroom starts recording when driving data arrives. An automatic recording ends after 45 seconds without telemetry. Closing the window keeps the app running in the system tray when available, or minimized on the taskbar otherwise. Use Quit to stop it. Select Start with Windows if you want vroom to launch in the background when you sign in. If the port is in use, close the other telemetry app first. Reopening vroom while it is already running does not create another recording process.

Pick a saved drive and choose Play replay. Gameplay and the map follow the same timeline. Click the route, timeline, or a song to seek. Open the cockpit to see gauges and choose channels for the telemetry traces. Use Drive details to edit the name, notes, and video start offset.

## Races

Races groups runs passively from saved event telemetry and compares attempts over the same distance. vroom suggests names using a public catalog of measured FH6 course fingerprints. Rename a course if the suggested match is wrong or record a custom course using Add saved drive. The catalog identifies courses from their start and extent. The lines and ghosts are drawn from your recorded telemetry.

Pick an attempt and reference to compare pace, three distance sectors, and detected corners. Compare elapsed time, apex and exit speeds, braking, and individual tire readings at the corner. Map can color the line by speed or time delta. Play ghosts to compare both attempts on one clock. Export 9:16 renders a vertical MP4 using FFmpeg. Live shows a tachometer, shift lights, a G-force trail, and pace against a matching same-car timed lap when available.

Forza broadcasts lap timing and race position. Some runs end before a finish signal is observed. vroom labels those finishes as unconfirmed. Sector and corner comparisons are based on telemetry rather than the game's official sector boundaries.

Drive details shows the telemetry sample nearest the replay position, including lap and race fields when the game supplies them. New recordings retain the complete packet at the sampling interval, so additional telemetry can be used later. Older recordings retain their existing route data but do not have full packets. The game does not send a race name or a result after the finish.

Garage groups saved drives by car. Garage, Lifetime stats, Drive details, Lap history, and Compare drives open in the main replay window. The included car catalog is partial. A custom garage name applies to that car for future sessions. Lap history shows Forza's running best lap.

The route loads the FH6 Japan map from MapGenie and places the replay marker using the game's world coordinates. If tiles are unavailable, you can still see the route trace. Settings → Route map can retry the online map or import a north-up Forza PNG. Match two landmarks on the selected drive or enter the four map bounds. The imported image and alignment are saved in your local database.

Record video captures the Windows desktop without audio and uses FFmpeg from PATH, `tools/ffmpeg.exe`, or `python -m pip install imageio-ffmpeg`. Borderless windowed mode works best for capture. A saved clip opens beside its drive route. New clips record where video capture started on the drive clock. vroom estimates that offset for older clips. Use Drive options → Adjust video sync to correct it by entering the drive time that matches the first video frame.

Forward telemetry under Settings can send incoming datagrams to a different port on the same computer for other telemetry tools. Forwarding is off by default and resets when vroom exits. Phone view is an optional live speed and gear display on your local network. Open its private link on your phone using the same Wi-Fi; close the window to stop sharing. It uses unencrypted HTTP, so only use it on a network you trust and do not share the link.

## Music

vroom attempts to read current Windows media session metadata while a drive is recording. It stores track title, artist, source and approximate observation time, not audio. Some players do not expose media sessions, and Windows can deny access. If access is unavailable, the app shows Music unavailable and continues recording the drive.

For Spotify, create a Spotify developer application, register `http://127.0.0.1:8765/callback` as its redirect URI, then choose Settings, Spotify, Connect Spotify and enter its client ID. Sign in and grant the requested playback permissions in the browser. vroom keeps tokens only in memory, so sign in again after restarting. Spotify developer restrictions and account settings apply. Playback controls require an active Spotify player. This connection has not yet been validated against a live Spotify account.

## Data

The standalone studio stores `drivebook.sqlite3` and the `videos` folder under `%APPDATA%\vroom`. The root launcher uses the repository folder, so it can open drives recorded with earlier versions. You can point the studio at an existing library with `--data-dir=<folder>` while the earlier vroom is closed. The online basemap requests tiles for the visible area. Distance is an estimate that skips large jumps and long gaps.

## Checks

Run `python -m unittest -v`. Tests use generated telemetry; compatibility with a real driving session and media player must still be checked.

[Forza Horizon 6 telemetry documentation](https://support.forza.net/hc/en-us/articles/51744149102611-Forza-Horizon-6-Data-Out-Documentation)

From `app`, run `npm ci` and `npm run package` with Node.js 24 and x64 Windows. The standalone package is generated at `app/release/vroom-win32-x64`. Run `build.ps1` in the repository root to compile the launcher and the legacy replay player.
