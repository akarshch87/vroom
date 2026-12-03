# vroom

A Windows app for recording and replaying drives in Forza Horizon 6. Your data stays on your computer.

## Run

Open `vroom.exe` in the app folder, or run `python desktop.py`. The executable is a launcher and needs Python 3.10 or later on PATH; keep the app files together.

In Forza Horizon 6, open Settings, then HUD and Gameplay. Turn Data Out on and set the IP address to `127.0.0.1` and the port to `5301`. vroom and the game must run on the same PC.

vroom starts recording when driving data arrives. An automatic recording ends after 45 seconds without telemetry. Closing the window keeps the app running in the system tray when available, or minimized on the taskbar otherwise. Use Quit to stop it. Select Start with Windows if you want vroom to launch in the background when you sign in. If the port is in use, close the other telemetry app first. Reopening vroom while it is already running does not create another recording process.

Select a saved drive to replay its route, jump to its fastest recorded moment, add a note, or mark it as a favorite. Lifetime stats summarize the drives captured by vroom, including estimated distance, time and top speed. They do not include gameplay from before vroom was recording.

Drive details shows the telemetry sample nearest the replay position, including lap and race fields when the game supplies them. New recordings retain the complete packet at the sampling interval, so additional telemetry can be used later. Older recordings retain their existing route data but do not have full packets. The game does not send a race name or a result after the finish.

## Music

vroom attempts to read current Windows media session metadata while a drive is recording. It stores track title, artist, source and approximate observation time, not audio. Some players do not expose media sessions, and Windows can deny access. If access is unavailable, the app shows Music unavailable and continues recording the drive.

## Data

Recordings are saved locally in `drivebook.sqlite3` inside the app folder. The route uses game coordinates rather than a geographic map. Distance is an estimate and skips large jumps and long gaps. This prototype supports Horizon 6 only. It does not record video or sync Steam.

## Display

vroom requests per monitor DPI awareness before opening its window. Display scaling behavior can vary with the installed version of Tk.

## Checks

Run `python -m unittest -v`. Tests use generated telemetry; compatibility with a real driving session and media player must still be checked.

[Forza Horizon 6 telemetry documentation](https://support.forza.net/hc/en-us/articles/51744149102611-Forza-Horizon-6-Data-Out-Documentation)

To build the launcher on Windows, run `build.ps1`. This does not bundle Python.

