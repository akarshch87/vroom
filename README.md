# vroom

A Windows app for recording and replaying drives in Forza Horizon 6. Drives are stored locally by default.

## Run

Download and extract the `vroom-studio-windows` artifact from the Windows checks workflow, then open `vroom.exe` inside it. The recorder needs Python 3.10 or later on PATH. If you built the app in this repository, open the root `vroom.exe` to use the existing drive library.

The desktop shell uses Electron, React, and TypeScript. The original Tkinter UI remains available through `python desktop.py` and can read the same drive library when the studio is closed.

In Forza Horizon 6, open Settings, then HUD and Gameplay. Turn Data Out on and set the IP address to `127.0.0.1` and the port to `5301`. vroom and the game must run on the same PC. Open Forza setup in vroom for a reminder of these values.

For telemetry relay integrations, `recorder.listen` accepts an optional `forward_to=('127.0.0.1', PORT)` destination and forwards the original UDP datagrams after receiving them. The recorder also exposes `run_demo(recorder, stop_event)` for generating a synthetic moving drive without Forza; it is intended for previews and development, not as an app command-line mode.

vroom starts recording when driving data arrives. An automatic recording ends after 45 seconds without telemetry. Closing the window keeps the app running in the system tray when available, or minimized on the taskbar otherwise. Use Quit to stop it. Select Start with Windows if you want vroom to launch in the background when you sign in. If the port is in use, close the other telemetry app first. Reopening vroom while it is already running does not create another recording process.

Pick a saved drive and choose Play replay. Gameplay, telemetry, and the route share a drive clock. Click a marker, a song, or a point on the route to seek. Nearby moments share a numbered marker and remain individually selectable. Scroll over the map to zoom around the pointer. **Center on car** keeps the current zoom, and **Fit entire route** shows the whole drive. Use Drive details to edit the name, notes, and video start offset.

Gameplay can go fullscreen and zoom up to 4×. Drag a zoomed video to pan. Use **Layout** to pin the HUD, traces, map, or drive moments on the right or place them over gameplay. Drag an overlay by its title and resize it using the corner handle. **Next gameplay** jumps to the first driving sample after the next gap. Active driving time in the library and Lifetime stats switches from minutes to hours at 60 minutes.

The HUD shows per-wheel combined slip along with driver inputs, power, boost, and G-forces. Select **Slip** in the traces to choose a wheel and magnification. The dashed guide stays at 1.0. **Follow** centers the trace playhead while playing, and the route map can keep the car centered at the current zoom. Drag to scrub or enable **Pan** to move the trace window.

## Races

Race Log groups recognized race attempts by course. Use **Race** and **Attempt** to pick a dated run, including restarts. The recording opens at the start of the attempt with its telemetry and route. **Open full drive** keeps the same timestamp. vroom detects events from telemetry and matches courses against a catalog of measured FH6 routes. Recorded courses with a start and plausible finish transition can also appear in Race Log. A second matching finish is required before an unknown course is eligible for comparisons. You can assign an unmatched event to a known course in **Drive details**.

Choose **Race**, **Attempt**, **Compare with**, and **Reference car** in Race Log. Compare the selected finish with the best other finish, the latest earlier finish, the slowest finish, or a specific attempt among matching routes. The default filter prefers the same car and recorded Performance Index. Corner comparison ranks time gained and lost, shows apex and exit speeds, and estimates where braking and throttle pickup changed when the samples support it. Select a corner to jump to its entry in the replay.

The map shows a pink dot for your car and a blue diamond for the reference ghost. **Race clock** plays both attempts in real time relative to their starts. **Match position** lines them up at the same progress along the course. Set **Layout → Route map → On gameplay** to put the ghost map over your video. **Export ghost** renders a vertical MP4 using FFmpeg. Live shows a tachometer, shift lights, a G-force trail, and pace against a matching same-car timed lap when available.

Use **Historical times** in Race Log to enter older results from a Forza results screen or Rivals leaderboard. Vroom labels these as Rivals laps or race finishes and lists them by course. Data Out supplies live telemetry, so corner and ghost comparisons use Vroom recordings.

Forza broadcasts lap timing and race position. Some runs end before a finish signal is observed. vroom labels those finishes as unconfirmed. Sector and corner comparisons are based on telemetry rather than the game's official sector boundaries.

Drive details shows the telemetry sample nearest the replay position, including lap and race fields when the game supplies them. The desktop recorder saves every valid driving packet it receives and batches disk writes. For long drives, replay loads full-resolution telemetry around the playhead and uses a lighter overview for the rest of the session. Older recordings play at their saved sample density. The game does not send a race name or a result after the finish.

Garage groups saved drives by car. Garage, Lifetime stats, Drive details, Lap history, and Compare drives open in the main replay window. The included car catalog is partial. A custom garage name applies to that car for future sessions. Lap history shows Forza's running best lap.

The route loads the FH6 Japan map from MapGenie and places the replay marker using the game's world coordinates. If tiles are unavailable, you can still see the route trace. Settings → Route map can retry the online map or import a north-up Forza PNG. Match two landmarks on the selected drive or enter the four map bounds. The imported image and alignment are saved in your local database.

Record video captures the Windows desktop without audio and uses FFmpeg from PATH, `tools/ffmpeg.exe`, or `python -m pip install imageio-ffmpeg`. NVIDIA hardware encoding targets 60 fps, with a 30 fps software fallback. Capture can start during an active drive or wait for the next drive. Borderless windowed mode works best for capture. A saved clip opens beside its drive route. New clips record where video capture started on the drive clock. vroom estimates that offset for older clips. In **Drive details**, adjust **Video starts at** by entering the drive time that matches the first video frame.

Forward telemetry under Settings can send incoming datagrams to a different port on the same computer for other telemetry tools. Forwarding is off by default and resets when vroom exits. Turn on **Phone view** in Settings, then click the private link to preview it in your desktop browser or select **Copy link** to open it on your phone. Both devices should be connected to the same network. The dashboard streams live Forza telemetry up to 30 times per second. Choose your instruments and speed units in **Customize**. One instrument fills the dashboard, and **Everything** fits all 12 on a single screen. The browser remembers your choices for that computer's address. Turn off Phone view to stop sharing. Use the private HTTP link on a network you trust.

## Race Engineer

Race Log includes six views covering the race overview, numbered corners, spatial comparison, theoretical best, debrief, and driver profile. Use a course marker or telemetry trace to seek the replay position. **Open in replay** brings the corresponding footage into view when a clip exists.

The vehicle panel pairs the car name with its recorded class and Performance Index, such as **S1 800**. It compares drivetrain, cylinder count, engine max and idle RPM, and peak observed speed, RPM, power, torque, and boost. Forza supplies those fields through Data Out. The observed peaks depend on the footage captured during that attempt. The feed does not supply the garage rating bars, curb weight, or installed part names. [Forza Data Out reference](https://support.forza.net/hc/en-us/articles/51744149102611-Forza-Horizon-6-Data-Out-Documentation)

- `race_geometry.py` derives a versioned centerline from the oldest credible finish. It resamples the driving line by distance, smooths nearby points, and finds signed curvature regions. A directed segment grid matches subsequent packets by horizontal distance, elevation, heading, and plausible forward progress. Repeated visits retain distinct course positions. Start and finish confidence and coverage determine when a finish comparison is usable.
- `race_performance.py` interpolates crossings at shared corner and straight boundaries. Adjacent sectors share a boundary, so their signed changes sum to the finish gap when all splits have usable telemetry. The UI reports unresolved timing when alignment gaps make a split unreliable. Peak input, tire, suspension and motion measurements use recorded packets. The collision indicator reflects the game's smashable-object signal. Differences in input, speed and line are evidence for review, with uncertainty about the cause.
- The raw theoretical best sums the quickest eligible sector observations. The compatible ghost runs a minimum-time search across those observations with vehicle, PI, speed and engine-RPM continuity checks at handoffs. It may use a single recorded attempt when that is the quickest compatible sequence. A feasible-looking result remains an estimate. The synthetic ghost appears as a gold trace on the map, with the recorded attempt and timestamp behind each sector.
- `race_engineer.py` runs analysis on a dedicated worker with a read-only connection to the existing drive database. Versioned geometry, aligned splits, feature rows and model results are cached in `race-engineer.sqlite3` next to the drive library. Historical recordings are analyzed as matching races are opened. The race overview uses deterministic evidence and works offline.

### Asking the Race Engineer

The Race engineer tab is a conversation with a language model that can only see your race through six read-only tools in `engineer_ai.py` (race overview, splits ranked by time lost or gained, one corner's measurements, theoretical best, driver history and the local corner model). Python computes every value; the model chooses which tools to call and explains the results. Before an answer is shown, every number in it is checked against the tool results, allowing only the reader's rounding. An answer with an unmeasured number is sent back once for correction and otherwise replaced with the built-in answer. Follow-up questions keep the conversation's earlier turns.

- **Free, on this PC (default):** install [Ollama](https://ollama.com/download), then run `ollama pull qwen3:8b`. vroom finds any installed model that supports tool calling. The model unloads from GPU memory three minutes after the last question. Asking while Forza is running shares the GPU with the game.
- **Free, in the cloud:** Settings → Race engineer AI → Google Gemini, then paste a free key from [Google AI Studio](https://aistudio.google.com/apikey). vroom uses Gemini's OpenAI-compatible endpoint and defaults to `gemini-3.5-flash-lite`, the model with the largest free daily quota. A question takes 2 to 5 requests. When the quota runs out, vroom falls back to built-in answers until it resets at midnight Pacific. Google may use free-tier prompts and responses to improve its products, and human reviewers may read them. [Gemini API terms](https://ai.google.dev/gemini-api/terms)
- **Cloud, your own key:** Settings → Race engineer AI → choose an OpenAI-compatible API (OpenAI, OpenRouter, Groq, LM Studio and similar) or the Anthropic API, then paste a key. The key is saved in `engineer-ai.json` in the vroom data folder, which git ignores, and is sent only over https or to this PC. Only your question and computed race measurements are sent, never video or raw telemetry.
- **No model:** vroom answers with the built-in deterministic engineer.

Language model calls run on their own worker thread, separate from analysis and from UDP ingestion. [Ollama tool calling](https://docs.ollama.com/capabilities/tool-calling)
- `race_models.py` extracts corner observations with the original recording and timestamp. Local ridge regression uses only geometry, car class, PI and entry speed for prediction. Chronological whole-session holdouts compare MAE and RMSE against the historical same-corner setup median. A prediction model activates only after beating that baseline on both metrics. Behavior clustering requires measured silhouette quality and robust deviation checks flag unusual measurements against the history of the same corner and recorded setup. The dashboard reports sample counts, model status, and measured holdout errors. New model training is deferred during active recording.

Road geometry is inferred from recorded driving lines. Surface, weather, tire compound, and individual installed upgrades are unavailable from the decoder, and different tunes can share the same PI. A preceding-lap sample may affect the inferred start or finish where the feed lacks an official marker. Sparse sessions and noisy alignments reduce the available evidence. Course maps cover the complete recorded attempt, including all observed laps.

## Music

vroom attempts to read current Windows media session metadata while a drive is recording. It stores track title, artist, source and approximate observation time, not audio. Some players do not expose media sessions, and Windows can deny access. If access is unavailable, the app shows Music unavailable and continues recording the drive.

For Spotify, create a Spotify developer application, register `http://127.0.0.1:8765/callback` as its redirect URI, then choose Settings, Spotify, Connect Spotify and enter its client ID. Sign in and grant the requested playback permissions in the browser. vroom keeps tokens only in memory, so sign in again after restarting. Spotify developer restrictions and account settings apply. Playback controls require an active Spotify player. This connection has not yet been validated against a live Spotify account.

## Data

The standalone studio stores `drivebook.sqlite3` and the `videos` folder under `%APPDATA%\vroom`. When the root launcher starts vroom from the code folder, the drive library lives in its own folder instead, `%USERPROFILE%\vroom library` (or `VROOM_LIBRARY_DIR`), so git and code updates can't touch it. The first start after updating copies the library there, checks the copy and leaves the old files in place. vroom also saves a copy of the library databases once a day in `vroom library\backups`, keeping the newest seven. You can point the studio at an existing library with `--data-dir=<folder>` while the earlier vroom is closed. The online basemap requests tiles for the visible area. Distance is an estimate that skips large jumps and long gaps.

To sync gameplay recordings, sign in to Drive for desktop, choose **Stream files**, and select a folder under Google Drive in **Settings → Recording storage**. Install [rclone](https://rclone.org/install/) on PATH or add `rclone.exe` to the vroom `tools` folder. Run `rclone config` to create a Google Drive remote with read-only access, then enter the path for the same Drive folder in **Google Drive verification path**, such as `drive:Vroom`. [rclone Google Drive setup](https://rclone.org/drive/) · [Google Drive streaming settings](https://support.google.com/drive/answer/13470231)

Enable **Sync new recordings automatically** to queue videos after Vroom finishes saving them, or select **Sync existing recordings**. The progress bar shows the local copy, the wait for Google's upload confirmation, and the checksum check. Vroom removes its local original only when Google Drive reports the same size and MD5. Queued videos are retried while vroom is running. Replay reads the streamed copy through Drive for desktop. Allow room for the original recording and Drive's temporary cache.

## Checks

Run `python -m unittest -v`. Race Engineer tests cover synthetic course shapes, overlapping laps, packet loss, split reconciliation, vehicle metadata, compatible ghosts and chronological holdouts. A 108,001-packet synthetic run over a repeated crossover route took 0.35 seconds to build its reference geometry and 1.68 seconds to align on the development Windows machine. This benchmark measures the geometry and matcher, excluding SQLite reads and UI rendering. A three-attempt packaged-service check reconciled the finish delta across all sectors and returned a replayable synthetic ghost. Live-game accuracy and local Ollama quality require validation on a wider set of real races.

[Forza Horizon 6 telemetry documentation](https://support.forza.net/hc/en-us/articles/51744149102611-Forza-Horizon-6-Data-Out-Documentation)

From `app`, run `npm ci` and `npm run package` with Node.js 24 and x64 Windows. The standalone package is generated at `app/release/vroom-win32-x64`. Run `build.ps1` in the repository root to compile the launcher and the legacy replay player.
