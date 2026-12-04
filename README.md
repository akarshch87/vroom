# vroom

A Windows app for recording and replaying drives in Forza Horizon 6. Your data stays on your computer.

## Run

Open `vroom.exe` in the app folder, or run `python desktop.py`. The executable is a launcher and needs Python 3.10 or later on PATH; keep the app files together.

In Forza Horizon 6, open Settings, then HUD and Gameplay. Turn Data Out on and set the IP address to `127.0.0.1` and the port to `5301`. vroom and the game must run on the same PC. Open Forza setup in vroom for a reminder of these values.

For telemetry relay integrations, `recorder.listen` accepts an optional `forward_to=('127.0.0.1', PORT)` destination and forwards the original UDP datagrams after receiving them. The recorder also exposes `run_demo(recorder, stop_event)` for generating a synthetic moving drive without Forza; it is intended for previews and development, not as an app command-line mode.

vroom starts recording when driving data arrives. An automatic recording ends after 45 seconds without telemetry. Closing the window keeps the app running in the system tray when available, or minimized on the taskbar otherwise. Use Quit to stop it. Select Start with Windows if you want vroom to launch in the background when you sign in. If the port is in use, close the other telemetry app first. Reopening vroom while it is already running does not create another recording process.

Select a saved drive and choose Play route, or click the timeline to seek. Favorite a drive to find it under Favorites. Drive options contains the note editor, fastest moment and drive details. Lifetime stats summarize the drives captured by vroom, including estimated distance, time and top speed. They do not include gameplay from before vroom was recording.

Drive details shows the telemetry sample nearest the replay position, including lap and race fields when the game supplies them. New recordings retain the complete packet at the sampling interval, so additional telemetry can be used later. Older recordings retain their existing route data but do not have full packets. The game does not send a race name or a result after the finish.

Garage groups saved drives by car. Drive options includes speed history, drive comparison and lap history. Settings contains the live dashboard and an isolated animated demo. The included car catalog is partial; unknown cars can be named in the garage. A name applies to its ordinal for future sessions. Lap observations show the game's running best lap and do not establish race results or individual lap completion times.

To display routes on a map, open Settings, then Route map. Load a PNG and enter its world coordinate bounds: left X, right X, top Z and bottom Z. No map image is included. Map calibration is temporary for the current run.

Record video captures the Windows desktop without audio while a drive is recording. It requires FFmpeg on PATH and may not capture games in exclusive fullscreen. Select a drive and choose Watch video to open its recording in the default Windows media player. Videos are local and excluded from Git. This feature is opt in and does not capture video from before you press Record video.

Forward telemetry under Settings can send incoming datagrams to a different port on the same computer for other telemetry tools. Forwarding is off by default and resets when vroom exits. Phone view is an optional live speed and gear display on your local network. Open its private link on your phone using the same Wi-Fi; close the window to stop sharing. It uses unencrypted HTTP, so only use it on a network you trust and do not share the link.

## Music

vroom attempts to read current Windows media session metadata while a drive is recording. It stores track title, artist, source and approximate observation time, not audio. Some players do not expose media sessions, and Windows can deny access. If access is unavailable, the app shows Music unavailable and continues recording the drive.

For Spotify, create a Spotify developer application, register `http://127.0.0.1:8765/callback` as its redirect URI, then choose Settings, Spotify, Connect Spotify and enter its client ID. Sign in and grant the requested playback permissions in the browser. vroom keeps tokens only in memory, so sign in again after restarting. Spotify developer restrictions and account settings apply. Playback controls require an active Spotify player. This connection has not yet been validated against a live Spotify account.

## Data

Recordings are saved locally in `drivebook.sqlite3` inside the app folder. Video files are saved in the local `videos` folder. The route uses game coordinates rather than a geographic map unless you load a calibrated image. Distance is an estimate and skips large jumps and long gaps. This prototype supports Horizon 6 only. It does not sync Steam.

## Display

vroom requests per monitor DPI awareness before opening its window. Display scaling behavior can vary with the installed version of Tk.

## Checks

Run `python -m unittest -v`. Tests use generated telemetry; compatibility with a real driving session and media player must still be checked.

[Forza Horizon 6 telemetry documentation](https://support.forza.net/hc/en-us/articles/51744149102611-Forza-Horizon-6-Data-Out-Documentation)

To build the launcher on Windows, run `build.ps1`. This does not bundle Python.
