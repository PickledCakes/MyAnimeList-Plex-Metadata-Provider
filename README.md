# MyAnimeList Plex Metadata Provider

Match anime in Plex by title or MyAnimeList ID, import episode and cast metadata from Tenrai, and keep airing information current without refreshing every poster.

**Version 1.8.7** · [Windows releases](https://github.com/PickledCakes/MyAnimeList-Plex-Metadata-Provider/releases) · [Release notes](CHANGELOG.md) · [Plex setup](#installation-and-upgrades) · [Troubleshooting](#troubleshooting)

## Quick start

1. Download **MAL-Plex-Provider-Windows.zip** from [GitHub Releases](https://github.com/PickledCakes/MyAnimeList-Plex-Metadata-Provider/releases/latest). Extract it to a permanent folder that only trusted administrators and SYSTEM can modify.
2. Run `INSTALL_AND_START.bat` as administrator on the Plex server. Check [provider health](http://127.0.0.1:4567/health).
3. Register `http://127.0.0.1:4567/tv` in Plex. Expand **Adding the provider to Plex** below for instructions.
4. Run `OPEN_CONTROL_PANEL.bat` for the key to the [local control panel](http://127.0.0.1:4567/admin). Start with one series before using library-wide tools.

**Already installed?** For a source installation with the updater, run `UPDATE_PROVIDER.bat` as administrator while maintenance is idle. For an executable or an older version, follow the manual upgrade guide below.

## Installation and upgrades

<details>
<summary><strong>Quick installation</strong></summary>

1. Download the latest Windows release ZIP.
2. Extract the ZIP to a permanent folder, for example:

```text
C:\MAL-Plex-Provider-Windows
```

3. Right-click `INSTALL_AND_START.bat`.
4. Select **Run as administrator**.
5. Wait for the health check to complete.
6. Add the provider to Plex using the instructions below.

The installer registers the provider as a Windows Scheduled Task so it starts automatically whenever the server starts.

The scheduled task is named:

```text
MAL Plex Metadata Provider
```

The provider runs under the Windows `SYSTEM` account and does not require a user to sign in after restarting the server.

</details>

<details>
<summary><strong>Adding the provider to Plex</strong></summary>

1. Open **Plex Web**.

2. Go to:

   **Settings → Metadata Agents**

3. Under **Custom Metadata Providers**, select **Add Provider**.

4. Enter the provider URL:

   ```text
   http://127.0.0.1:4567/tv
   ```

5. Save the provider.

6. On the same **Metadata Agents** page, scroll down to the metadata agent configurations.

7. Create a new metadata agent.

8. Give it a name, for example:

   ```text
   MAL Agent
   ```

9. Set **Primary Agent** to:

   ```text
   MyAnimeList Plex Metadata Provider
   ```

10. Add **Plex Local Media** as a secondary provider beneath the MyAnimeList provider.

    This is required for Plex to detect local show extras stored in supported folders such as:

    ```text
    Behind The Scenes
    Deleted Scenes
    Featurettes
    Interviews
    Scenes
    Shorts
    Trailers
    Other
    ```

11. Save the metadata agent.

12. Go to:

    **Settings → Manage → Libraries**

13. Create or edit a **TV Shows** library.

14. Select the metadata agent you created, for example:

    ```text
    MAL Agent
    ```

15. Save the library.

> [!NOTE]
> Existing shows previously matched with another metadata agent may need to be manually rematched or have their metadata refreshed before they use the MyAnimeList provider.

</details>

<details>
<summary><strong>Manual upgrade and first-time configuration</strong></summary>

The provider still registers at `http://127.0.0.1:4567/tv`. Existing show, season and episode IDs are unchanged. No library-wide rematch is required.

For a fresh install, start at step 2 after extracting the package. For a manual upgrade, follow all steps.

1. Stop the previous scheduled task and back up your existing folder. Extract into a new permanent folder writable only by trusted administrators and SYSTEM. Copy your existing `settings.json` and `config.json`. Keep the entire `data` folder across future upgrades. Do not copy an old executable over the new version.
2. Run `INSTALL_AND_START.bat` as administrator. A source installation requires 64-bit Python 3.12 and the Windows Python launcher. Allow extra time on first launch for the packaged runtime. Check `/health` for version 1.8.7.
3. Run `OPEN_CONTROL_PANEL.bat` on the server and enter its displayed key at `http://127.0.0.1:4567/admin`. The root path still serves discovery. The control panel accepts loopback connections only. Keep the provider on a trusted network and do not reverse proxy the administration routes.
4. For optional maintenance, enter a Plex owner token in Settings, save, then use **Find libraries** to choose a TV library and save again. Plex must be running on this PC. Its default port is 32400. Use **Test connections** and check Logs. Never post credentials, logs or the data folder publicly.
5. Start with **Tools → Load series**. Test **Update airing info** on one series. To replace an existing low-resolution background, choose **Regenerate background** on that series. Verify the result across clients before enabling automatic tasks.

The panel key is a local secret in `data/panel.key`. Windows encrypts saved API credentials with DPAPI under the running account, normally SYSTEM. Restarting under another account can require re-entry. Environment variables `PLEX_TOKEN` and `TENRAI_KEY` take precedence and are required for authenticated features on non-Windows systems. JSON export excludes credentials. Imported schedules start disabled. Panel saves take effect immediately. Hand-edited JSON requires a restart.

</details>

<details>
<summary><strong>In-place updates for Windows source installs</strong></summary>

Use **Overview → Check GitHub** to compare versions. With maintenance idle, right-click **UPDATE_PROVIDER.bat** and run as administrator. Confirm with Y. No Git installation or manual extraction is needed. The provider must be running from the registered installation folder on port 4567.

The updater trusts this repository's public `provider-updates` branch. Only advance that branch to reviewed builds with higher numeric versions. The updater resolves one commit, stages the listed runtime files, README and updater, checks Python syntax and refuses changed requirements or executable installs. It backs up replaced files under `backup-<version>-*`, restarts the task and attempts rollback if the new version fails its health check. It leaves settings, credentials, history, media and the virtual environment alone. If Windows cannot restart the task, restore the backup files and run INSTALL_AND_START.bat. Protect this folder from untrusted writes because the task runs as SYSTEM.

**Tools** can filter loaded series by title or ID. **Overview** and **Logs** show progress and a stop button. Cancellation waits for the current operation. Scheduled checks keep their next hourly run across restarts. Five consecutive item errors stop the current job.

</details>

<details>
<summary><strong>Force matching with a MyAnimeList ID</strong></summary>

If Plex finds the wrong series, or a normal title search does not return the correct result, you can force the provider to match a specific MyAnimeList entry.

Open the series in Plex, choose **Fix Match** or **Match**, and enter the MAL ID using this format:

```text
[mal-52991]
```

Replace `52991` with the series ID from its MyAnimeList URL.

For example, this MyAnimeList URL:

```text
https://myanimelist.net/anime/52991/
```

uses:

```text
[mal-52991]
```

The provider also recognises these formats:

```text
mal-show-52991
```

```text
myanimelist://52991
```

A bare number such as `52991` is not treated as a force-match request.

You can also include the tag permanently in the series folder name:

```text
Sousou no Frieren [mal-52991]
```

This can help Plex identify the correct entry during future scans or rematches.

</details>

## Using the provider

<details>
<summary><strong>Features</strong></summary>

- MyAnimeList anime search and matching
- Default, English, or Japanese series titles
- Series synopsis
- MAL score
- Release date and year
- Content rating
- Episode titles
- Configurable default, English, Japanese, or romanji episode titles
- Episode synopses when available
- Episode scores converted from MAL’s 5-point scale to Plex’s 10-point scale
- Episode air dates
- Genres
- Themes
- Demographics
- Japanese voice actors preferred by default
- Fallback voice actors when Japanese cast data is unavailable
- Character or voice-actor profile images
- Default MAL poster
- Additional MAL posters in the Plex artwork picker
- MAL poster assigned as Plex Square Art
- User-editable settings
- One-click Windows installation
- Automatic startup using Windows Task Scheduler
- Provider health checks and logging
- Client-side Tenrai API rate limiting

</details>

<details>
<summary><strong>Choosing a maintenance task</strong></summary>

| Goal | Control panel action |
|---|---|
| Update one series without touching its poster | Tools → Load series → select a match → Update airing info |
| Add Finished Airing to older titles | Tools → Update all airing tags |
| Check ongoing titles | Tools → Check active series |
| Fill gaps in landscape artwork | Tools → Generate missing backgrounds |
| Choose a frame or preview alternatives | Expand **Backgrounds, previews and protection** below |

> [!WARNING]
> **Refresh all MAL series** requests a full Plex metadata refresh and can replace posters. **Regenerate all backgrounds** can replace unlocked custom backgrounds. Test on one show before starting a library-wide job.

> [!IMPORTANT]
> Plex Custom Metadata Providers are still evolving. Some metadata fields may display differently between Plex Web, Plex Desktop, iOS, Android, Apple TV, Android TV, and other Plex clients.

</details>

<details>
<summary><strong>Series picker</strong></summary>

Under Tools, click Load series and type directly in the dropdown. Results narrow immediately by title, MAL ID or Plex ID. Click a result or use the arrow keys and Enter. A sole match is highlighted for Enter. Editing the text clears the selection so actions cannot accidentally target the previous series.

</details>

<details>
<summary><strong>Maintenance queue</strong></summary>

Start one action and select the next while the first is running. Tools, Overview and Logs show the current task and the waiting list. Confirmed jobs run one at a time in submission order, including after a failed job. Up to 50 jobs can wait. Duplicate actions for the same target are rejected. Scheduled checks wait until the worker is idle.

**Remove** drops a waiting task. **Stop current** requests cancellation and advances to the next task. **Stop all** also clears the waiting list. Wait until idle to save settings or update the provider. The queue survives closing the browser but is cleared by a provider restart. The two bulk actions keep their existing resume checkpoints on disk.

</details>

<details>
<summary><strong>Library maintenance</strong></summary>

After upgrading, reload the panel. Under **Settings → Airing updates**, Completed episode display defaults to **Hidden**. Choose **Episode count** with Include progress enabled for a header like `[MAL · 11 episodes]`. Both modes retain the Finished Airing genre when Include airing status is enabled.

1. Run **Tools → Update all airing tags** to update status genres and managed summary headers across matched series. Hidden mode reuses completed history when no final check is pending. Locked fields are skipped. No poster or background is uploaded.
2. After that finishes, **Regenerate all backgrounds** replaces unlocked series backgrounds, including custom ones, using the first available episode. Leave Backup before refresh enabled to save existing artwork first. Allow disk space for artwork backups and cached frames. Locked backgrounds and shows with no usable image are skipped.
3. Monitor progress under **Logs**. To resume either interrupted job, run the same action with the same settings. Each successful or skipped series is recorded in the library history database until the pass finishes. Failed series remain eligible for retry. A new run after full success starts from the beginning.

**Refresh all MAL series** is a separate full Plex refresh that can replace posters. Neither of the two operations above requires it.

</details>

<details>
<summary><strong>Airing status and scheduled checks</strong></summary>

- `include_airing_status` adds a genre tag and `include_progress` adds a managed summary header. Counts use contiguous dated episodes through today. Missing dates or gaps suppress an uncertain count. Unknown totals display as TBA. Aired counts are independent of files owned and viewing history.
- `include_broadcast` converts the regular weekly schedule to `broadcast_timezone`, for example `Asia/Bangkok`. This is not a prediction of individual delays.
- Optional tags include `include_format`, `include_source` and `include_season`. Enable `mark_filler` or `mark_recap` to prefix episode titles. `include_episode_images` supplies episode snapshots. Numeric episode runtimes default to minutes. Switch `episode_duration_unit` to seconds if your upstream uses seconds.
- `cast_mode` accepts `all`, `main` and `main_first`. `min_favorites` filters by character popularity. Episode credits are optional and can cost one request per episode. Related shows use experimental Plex Similar mappings for MAL relations and recommendations. Plex clients may ignore them.
- Automatic matching considers exact names and release year. `unapproved_fallback` searches pending entries only when the normal query is empty. Lookups cache up to 512 successful responses for ten minutes. Single episodes can reuse a cached page. Optional Tenrai Server Keys enable the restricted bulk lookup on the official API only.

### Scheduled updates and manual tools

Automatic tasks start disabled. They require a Plex token and one TV library. Only shows carrying this provider's GUID qualify. The first check inventories existing titles, including finished series, using batches of up to 25. It records already completed titles without writing to Plex. Use Update airing info on an individual completed show to populate its tags. The hourly scheduler subsequently checks due titles against persistent SQLite history. Airing titles are due every 24 hours, upcoming every 72 and unknown every 168. A newly completed title receives one last check after 168 hours. Completed titles then leave the queue. Intervals are adjustable and apply when the next due time is calculated.

Airing jobs edit the summary header and status genre directly. They skip locked fields and preserve other genres. They never request a full metadata refresh or write artwork. Turning a setting off stops future scheduled edits to that field. A normal Plex metadata refresh may be needed to remove already imported data. Plex's own maintenance runs independently.

**Check active series** checks active and untracked entries early. **Update airing info** also works on a selected retired title. **Refresh recent episodes** requests the last three added episodes for one show. Full refreshes use Plex's agent and can affect existing artwork. A full library action is restricted to matched MAL shows. Run one maintenance job at a time. Logs show the current session.

</details>

<details>
<summary><strong>Backgrounds, previews and protection</strong></summary>

Enable experimental features in Settings → Advanced. Set the preview batch size to 3–5 and Maximum alternatives to 1–100 (default 5). The cap applies to alternatives the provider tracks in Plex, excluding the current selection. Lowering it does not remove existing images.

The single preview retains the last ten frames per series during the browser session. Use Previous frame and Next frame to revisit a choice. The server verifies the frame against the first episode before applying it. Expired or changed frames require another preview.

**Generate new previews** builds an alternative set without uploading. Use Reroll or enter a timestamp and choose Use time on any candidate. Tick the desired previews and click Apply selected alternatives. **Fill missing alternatives** is the direct upload shortcut up to the batch size. The provider stops at the cap. A failed batch may leave partial uploads.

**Cull series backgrounds** and **Cull library backgrounds** provide read-only estimates. Zero keeps the selection only, higher values also retain the newest tracked alternatives. Untracked artwork is excluded. Individual upload deletion could not be verified, so deletion and automatic replacement are disabled.

Manual previews display warnings for dark, bright, narrow or low-contrast frames. Random generation still filters them.

Under **Settings → Advanced**, enable experimental features and save. Existing maintenance functions remain available with cautions where live verification is pending. New preview and Plex alternatives controls are off by default. The alternative count defaults to three and supports three to five.

In **Tools → Load series**, select one show. With maintenance idle, use **Try another frame** or enter MM:SS or HH:MM:SS and press **Preview timestamp**. This uses the first episode returned by Plex and requires local video access. Only **Apply background** uploads the preview, replacing the current background. Reset preference clears the saved timestamp and cached frame without deleting Plex art.

Timestamps are stored under data by server, library, Plex and MAL IDs. A unique previous match by MAL ID can supply the time after a series is re-added. The provider retries the saved time on the first available episode during regeneration. If unavailable, reset or choose another timestamp. Newly generated video frames also record their times. Images created before v1.8.5 and Plex thumbnail fallbacks have no recorded time. Native Plex refreshes are independent. Use Regenerate background to reapply a saved frame.

**Fill missing alternatives in Plex** is a separate per-series job. Start with a background already selected. For locked backgrounds, confirm the one-time batch. The provider never requests an unlock. Check the selection and lock afterward. The direct shortcut attempts to add visually distinct frames across the middle of the episode, counts known existing alternatives and attempts to restore the initial selection. Plex may temporarily select uploads. Check **Edit → Background** afterward. A failure can leave partial uploads. Bulk regeneration skips existing backgrounds for shows with recorded alternatives to protect selections. A Plex-side choice does not overwrite the provider's timestamp preference.

Completed tasks hide the progress bar. Expand **Skipped series** for reasons on new bulk passes. The current report lasts until the next task. Skip messages are also written to the provider log. Previous runs cannot be reconstructed.

Enable `include_background` to fill missing backgrounds automatically, or use **Generate missing backgrounds** once. This operation is independent of the airing schedule and can process old titles. Plex's first available episode in server order provides the frame. FFmpeg samples up to five frames in the middle 60%, rejecting dark or flat images and downscaling to fit 3840×2160. Soft subtitles are omitted. Burned-in subtitles cannot be removed. The task account needs read access to media files. Mapped network drives may be unavailable to SYSTEM.

If extraction fails, a wide first-episode thumbnail of at least `thumbnail_min_width` (1280 by default) can be used. Otherwise the provider leaves background art unset and lets Plex choose its own fallback. Set Apple TV details to artwork colours if supported. An actual gradient depends on client behaviour. Portrait posters are never assigned as landscape art. Generated JPEGs persist under `data`. Existing and locked backgrounds are skipped unless you explicitly regenerate.

The backup tool saves current show and season posters, backgrounds, square art and logos when available. `backup_before_refresh` is enabled for show and library refreshes and replacement of existing backgrounds. Restore is manual because Plex refreshes run asynchronously. **Restore artwork** uploads the most recent saved set and can overwrite later choices. Backups stay on disk until manually removed. They cannot protect against unrelated Plex activity or edits made elsewhere.

</details>

## Configuration and reference

<details>
<summary><strong>Configuration</strong></summary>

Open **Settings** in the local control panel and save while maintenance is idle. Changes apply immediately. To edit the file directly, run `EDIT_SETTINGS.bat`, save `settings.json` and restart the provider. Use the targeted actions above to update existing library items.

</details>

<details>
<summary><strong>Settings reference</strong></summary>

### Maintenance and background settings

| Setting | Default | Purpose |
|---|---|---|
| `automatic_updates` | `false` | Enable scheduled airing checks after configuring Plex. |
| `include_airing_status` | `true` | Add a status genre. |
| `include_progress` | `true` | Add episode progress to the summary. |
| `completed_episode_display` | `hidden` | Use `episode_count` to retain the final count. |
| `enable_experimental_features` | `false` | Enable frame previews, alternative uploads and read-only culling reports. |
| `alternative_background_count` | `3` | Generate 3–5 candidates per batch. |
| `maximum_alternatives` | `5` | Limit tracked alternatives to 1–100 per series, excluding the selection. |
| `backup_before_refresh` | `true` | Back up existing artwork before supported replacement operations. |

### Title and cast settings

| Setting | Default | Accepted values | Description |
|---|---:|---|---|
| `title_language` | `"default"` | `"default"`, `"english"`, `"japanese"` | Selects which MyAnimeList title is used as the main Plex series title. `default` normally uses the primary romanised MAL title. |
| `episode_title_language` | `"default"` | `"default"`, `"english"`, `"japanese"`, `"romanji"` | Selects which Tenrai/MAL episode title is used in Plex. Falls back to another available title when the preferred language is unavailable. |
| `voice_actor_language` | `"Japanese"` | `"Japanese"`, `"English"`, `"French"`, `"German"`, `"Spanish"`, `"Italian"`, `"Portuguese"`, `"Korean"`, `"Mandarin"` | Selects the preferred voice-actor language. Japanese is used by default. |
| `voice_actor_fallback` | `true` | `true`, `false` | When enabled, the first available voice actor is used when no actor exists in the preferred language. |
| `cast_image` | `"character"` | `"character"`, `"voice actor"` | Selects whether Plex cast thumbnails display the anime character image or the voice actor’s profile image. |
| `include_cast` | `true` | `true`, `false` | Enables character and voice-actor metadata. |

### Staff settings

| Setting | Default | Accepted values | Description |
|---|---:|---|---|
| `include_directors` | `true` | `true`, `false` | Adds staff members whose MAL position is recognised as a director role. |
| `include_writers` | `true` | `true`, `false` | Adds staff members whose MAL position is recognised as a writing, script, composition, or screenplay role. |
| `include_producers` | `true` | `true`, `false` | Adds staff members whose MAL position is recognised as a producer role. |

MAL staff positions are not always standardised. Some people may not be imported when their role does not clearly map to a Plex credit type.

### Classification settings

| Setting | Default | Accepted values | Description |
|---|---:|---|---|
| `include_genres` | `true` | `true`, `false` | Imports standard MAL genres such as Comedy, Romance, Drama, or Action. |
| `include_themes` | `true` | `true`, `false` | Imports MAL themes such as School, Music, or Historical as Plex genres. |
| `include_demographics` | `true` | `true`, `false` | Imports demographics such as Shounen, Shoujo, Seinen, or Josei as Plex genres. |
| `include_studios` | `true` | `true`, `false` | Imports the anime studio into the Plex Studio field. |

### Episode settings

| Setting | Default | Accepted values | Description |
|---|---:|---|---|
| `include_episode_synopses` | `true` | `true`, `false` | Imports episode synopsis text from Tenrai when available. |
| `episode_synopsis_fallback_requests` | `false` | `true`, `false` | When enabled, requests each individual episode if the paginated episode record has no synopsis. This is disabled by default because Tenrai normally includes synopsis text in the episode list. |
| `include_episode_scores` | `true` | `true`, `false` | Imports MAL episode scores. MAL’s 5-point value is doubled before being sent to Plex’s 10-point rating field. |

### Tenrai API rate-limit settings

| Setting | Default | Accepted values | Description |
|---|---:|---|---|
| `tenrai_requests_per_second` | `3` | `1`–`4` | Maximum Tenrai requests started per second across all provider threads. |
| `tenrai_requests_per_minute` | `90` | `1`–`120` | Rolling one-minute request limit. The conservative default leaves room below Tenrai’s public limit. |
| `tenrai_retry_attempts` | `3` | `0`–`10` | Number of retries after HTTP 429 responses or temporary connection failures. |
| `tenrai_retry_default_seconds` | `30` | `1`–`300` | Wait time used when Tenrai returns HTTP 429 without a valid `Retry-After` header. |
| `tenrai_retry_temporary_403` | `true` | `true`, `false` | Treats likely temporary HTTP 403 responses as an IP cooldown or edge-rate-limit response and retries them. |
| `tenrai_retry_forbidden_seconds` | `60` | `1`–`600` | Default wait for a temporary HTTP 403 when no valid `Retry-After` header is supplied. |

The limiter is global and thread-safe, so simultaneous Plex refresh requests share the same request budget. When Tenrai returns HTTP `429`, the provider honors `Retry-After` when supplied and pauses before retrying. Likely temporary HTTP `403` responses are also logged with a compact response-body preview and retried using a longer cooldown.

### Artwork settings

| Setting | Default | Accepted values | Description |
|---|---:|---|---|
| `include_additional_posters` | `true` | `true`, `false` | Adds additional MAL images to the Plex Poster artwork picker. |
| `poster_as_square_art` | `true` | `true`, `false` | Makes the default MAL poster available as Plex Square Art. This is particularly useful for current Plex mobile applications. |
| `include_background` | `false` | `true`, `false` | Enable scheduled generation of missing landscape backgrounds. Requires Plex setup. |

The default artwork mapping is:

| Plex artwork type | Source |
|---|---|
| Poster | Default MyAnimeList poster |
| Square Art | Default MyAnimeList poster |
| Background | Not supplied by default |
| Additional Posters | Additional images from MyAnimeList |

The MAL poster is vertical rather than square. Plex controls how the image is cropped when displaying it as Square Art.

### Rating settings

| Setting | Default | Accepted values | Description |
|---|---:|---|---|
| `rating_source` | `"tmdb"` | `"tmdb"`, `"imdb"` | Selects one audience-rating icon for both series and episode MAL scores. The numeric rating still comes from MyAnimeList. |

For example:

```json
"rating_source": "tmdb"
```

This causes Plex to display both series and episode MAL scores using Plex’s TMDB-style audience-rating badge.

The score itself still comes from MyAnimeList.

</details>

<details>
<summary><strong>Example settings file (legacy options, merged with new defaults)</strong></summary>

```json
{
  "title_language": "default",
  "episode_title_language": "default",
  "voice_actor_language": "Japanese",
  "voice_actor_fallback": true,
  "cast_image": "character",
  "include_cast": true,
  "include_directors": true,
  "include_writers": true,
  "include_producers": true,
  "include_genres": true,
  "include_themes": true,
  "include_demographics": true,
  "include_studios": true,
  "include_episode_synopses": true,
  "episode_synopsis_fallback_requests": false,
  "include_episode_scores": true,
  "include_additional_posters": true,
  "poster_as_square_art": true,
  "include_background": false,
  "rating_source": "tmdb",
  "tenrai_requests_per_second": 3,
  "tenrai_requests_per_minute": 90,
  "tenrai_retry_attempts": 3,
  "tenrai_retry_default_seconds": 30,
  "tenrai_retry_temporary_403": true,
  "tenrai_retry_forbidden_seconds": 60
}
```

</details>

<details>
<summary><strong>Episode metadata</strong></summary>

Episode titles can be selected independently from the main series title using:

```json
"episode_title_language": "default"
```

Accepted values are:

```text
default
english
japanese
romanji
```

The provider imports episode synopsis text directly from Tenrai’s paginated episode response when available.

Individual episode fallback requests are disabled by default:

```json
"episode_synopsis_fallback_requests": false
```

This avoids one additional API request for every episode without a synopsis. Enable it only when testing incomplete episode records.

MAL episode ratings use a five-point scale. The provider converts them to Plex’s ten-point scale:

```text
MAL 4.6 / 5 → Plex 9.2 / 10
```

</details>

<details>
<summary><strong>Voice-actor selection</strong></summary>

For each character, the provider uses the following process:

1. Find voice actors listed for the character.
2. Look for an actor matching `voice_actor_language`.
3. Use that actor when available.
4. When no preferred-language actor exists and `voice_actor_fallback` is enabled, use the first available actor.
5. When fallback is disabled, omit that cast entry if no preferred-language actor exists.

Default behaviour:

```json
"voice_actor_language": "Japanese",
"voice_actor_fallback": true
```

This means Japanese actors are preferred, while characters without Japanese cast data can still appear using another available voice actor.

</details>

<details>
<summary><strong>Included files</strong></summary>

### End-user files

| File | Purpose |
|---|---|
| `MALPlexProvider.exe` | Standalone provider application. |
| `settings.json` | User configuration file. |
| `INSTALL_AND_START.bat` | Registers startup, starts the provider, and performs a health check. |
| `OPEN_CONTROL_PANEL.bat` | Opens local administration and displays the panel key. |
| `UPDATE_PROVIDER.bat` | Updates Windows source installations only. |
| `EDIT_SETTINGS.bat` | Opens `settings.json` in Notepad. |
| `REGISTER_STARTUP.bat` | Registers the Windows Scheduled Task. |
| `UNREGISTER_STARTUP.bat` | Removes the Windows Scheduled Task. |
| `START_PROVIDER_TASK.bat` | Starts the registered provider task. |
| `STOP_PROVIDER_TASK.bat` | Stops the registered provider task. |
| `TEST_PROVIDER.bat` | Performs a basic provider connection test. |
| `VIEW_LOG.bat` | Opens the provider log. |

### Development files

| File | Purpose |
|---|---|
| `app.py` | Main Python provider application. |
| `requirements.txt` | Python dependencies. |
| `setup.bat` | Creates the Python virtual environment and installs dependencies. |
| `START_PROVIDER.bat` | Runs the provider from Python source. |
| `BUILD_EXE.bat` | Builds the standalone Windows executable using PyInstaller. |
| `.github/workflows/build-windows.yml` | GitHub Actions workflow for Windows release builds. |

</details>

<details>
<summary><strong>Provider URLs</strong></summary>

Provider registration URL:

```text
http://127.0.0.1:4567/tv
```

Health check:

```text
http://127.0.0.1:4567/health
```

Default port:

```text
4567
```

</details>

<details>
<summary><strong>Starting and stopping the provider</strong></summary>

Start the registered provider task:

```text
START_PROVIDER_TASK.bat
```

Stop it:

```text
STOP_PROVIDER_TASK.bat
```

Register or repair automatic startup:

```text
REGISTER_STARTUP.bat
```

Remove automatic startup:

```text
UNREGISTER_STARTUP.bat
```

Administrative permission may be required when modifying the Scheduled Task.

</details>

<details>
<summary><strong>Logs</strong></summary>

Provider logs are stored in:

```text
logs\provider.log
```

Run:

```text
VIEW_LOG.bat
```

to open the log.

The log includes:

- Provider startup
- Loaded settings
- Plex metadata requests
- Tenrai API requests
- HTTP status codes
- Metadata errors
- Artwork requests
- Health-check requests

> [!WARNING]
> Do not publicly post logs without checking them for private paths, filenames, server details, or Plex authentication tokens.

</details>

<details>
<summary><strong>Testing the provider</strong></summary>

Run:

```text
TEST_PROVIDER.bat
```

This checks whether the local provider is reachable.

You may also open the health endpoint in a browser:

```text
http://127.0.0.1:4567/health
```

A successful response confirms that the provider process is running.

It does not necessarily confirm that Plex has registered the provider correctly or that every external metadata request is working.

</details>

<details>
<summary><strong>Building and testing from source</strong></summary>

### Requirements

- Windows 10 or Windows 11
- 64-bit Python 3.12 and the Windows Python launcher
- Internet access during dependency installation
- Plex Media Server with Custom Metadata Provider support

Run:

```text
setup.bat
```

Then start the provider:

```text
START_PROVIDER.bat
```

To build a standalone executable:

```text
BUILD_EXE.bat
```

The executable is created at:

```text
dist\MALPlexProvider.exe
```

Run `python -m unittest discover -v` after installing requirements. The tests use simulated Tenrai and Plex responses and a short locally generated video. Test a small Plex library before a production rollout, particularly GUID discovery, artwork locks, episode duration units, completed-series transitions, and tvOS rendering. Windows builds bundle the imageio-ffmpeg executable and timezone data. Review distribution licences before publishing binaries.

</details>

<details>
<summary><strong>Known limitations</strong></summary>

- Plex Custom Metadata Provider support is still evolving, and behaviour can differ between Plex clients.
- Ratings from custom providers can display correctly but may remain unavailable for library sorting.
- Local TV extras require **Plex Local Media** to be enabled as a secondary provider in the metadata-agent configuration.
- Extras placed in supported folders such as `Shorts`, `Other`, `Trailers`, `Interviews`, or `Featurettes` are treated as local extras rather than normal episodes.
- Files inside local-extra folders do not need `S00E##` names; descriptive or original filenames are acceptable.
- The provider’s `/extras` endpoint intentionally returns an empty container. Remote YouTube trailers and other provider-supplied extras are not currently supported.
- MyAnimeList usually treats each sequel or season as a separate anime entry, while Plex normally groups seasons under one show. This provider follows the MyAnimeList model.
- Openings, endings, creditless videos, interviews, and disc bonuses usually have no corresponding MyAnimeList episode record.
- Plex may generate unrelated recommendations under Related Shows.
- MyAnimeList does not provide purpose-built Plex Square Art, so the default poster is reused.
- Staff-role names do not always map cleanly to Plex’s Director, Writer, and Producer fields.

---

</details>

## Troubleshooting

<details>
<summary><strong>Tenrai returns HTTP 403</strong></summary>

A Tenrai `403` can indicate a temporary IP-level block or edge-rate-limit response rather than a normal application error.

The provider now:

- logs a compact response-body preview;
- records useful headers such as `Server`, `Content-Type`, and `Retry-After`;
- retries likely temporary `403` responses;
- waits 60 seconds by default between retries;
- returns HTTP `503` to Plex for temporary upstream failures instead of a generic `500`.

When the log says the IP is temporarily refused, stop refreshing and allow the cooldown to expire.

</details>

<details>
<summary><strong>Tenrai reports that the rate limit was exceeded</strong></summary>

The provider automatically limits outgoing Tenrai requests and retries HTTP `429` responses. Check the log for entries such as:

```text
Tenrai client rate limiter waiting
Tenrai returned HTTP 429; waiting
```

Avoid raising the configured limits above Tenrai’s published maximums. The defaults of `3` requests per second and `90` requests per minute are intentionally conservative.

</details>

<details>
<summary><strong>Plex requests the extras endpoint</strong></summary>

Plex may probe `/extras` during a metadata refresh even though this provider does not supply remote trailers or other provider-hosted extras. The provider returns a valid empty metadata container with HTTP `200`; this is normal.

Local files are handled separately by Plex Local Media.

To enable local show extras:

1. Open **Settings → Metadata Agents**.
2. Edit the metadata-agent configuration that uses this MyAnimeList provider.
3. Keep **MyAnimeList Plex Metadata Provider** as the primary provider.
4. Add **Plex Local Media** as a secondary provider beneath it.
5. Save the configuration.
6. Scan the library and refresh the affected show.

Supported show-level folders include:

```text
Behind The Scenes
Deleted Scenes
Featurettes
Interviews
Scenes
Shorts
Trailers
Other
```

Place these folders directly inside the series folder:

```text
Show Name/
├── Season 01/
├── Shorts/
│   ├── Creditless Opening.mkv
│   └── [Release Group] Show Name - NCED (BD 1080p).mkv
└── Other/
    └── Disc Bonus.mkv
```

The filenames inside these folders do not need Plex episode numbering. Original anime release filenames and simple descriptive filenames both work.

The `Specials` folder is different. Files placed there are scanned as normal Season 0 episodes and should use Plex episode naming:

```text
Specials/
└── Show Name - S00E01 - OVA.mkv
```

</details>

<details>
<summary><strong>Plex cannot connect to the provider</strong></summary>

Check:

```text
http://127.0.0.1:4567/health
```

Then run:

```text
TEST_PROVIDER.bat
```

If the provider is unavailable, check:

```text
logs\provider.log
```

Also verify that another application is not already using port `4567`.

</details>

<details>
<summary><strong>Metadata or artwork does not update after changing settings</strong></summary>

Direct edits to settings.json require a restart, and Plex may continue using cached metadata or artwork even after the provider has changed what it returns.

After editing `settings.json`:

1. Save the file.
2. Stop the provider.
3. Start the provider again.
4. Refresh the series metadata in Plex.
5. Fully close and reopen Plex Web or the Plex app when testing cached artwork.

If the old metadata or artwork is still present, Plex may not fully replace previously selected images during a normal metadata refresh.

For a background change, first try **Tools → Regenerate background**. Culling reports only estimate which alternatives could be removed. The provider cannot safely delete individual Plex uploads. Unmatching a series can discard custom choices and is unnecessary for a routine update.

For Square Art, also confirm that this setting is enabled:

```json
"poster_as_square_art": true
```

</details>

<details>
<summary><strong>Episode synopsis or score does not appear</strong></summary>

Confirm these settings are enabled:

```json
"include_episode_synopses": true,
"include_episode_scores": true
```

Then restart the provider and refresh the series metadata in Plex. Existing cached episode metadata may require unmatching and matching the series again.

</details>

<details>
<summary><strong>The provider does not start after a server restart</strong></summary>

Run `REGISTER_STARTUP.bat` as administrator.

Open Windows Task Scheduler and confirm that this task exists:

```text
MAL Plex Metadata Provider
```

If the Last Run Result is:

```text
0x41301
```

the task is currently running.

</details>

<details>
<summary><strong>Plex displays unrelated shows under Related Shows</strong></summary>

Plex may generate its own Related Shows row using shared library metadata such as genres, cast, studio, or year.

The provider does not currently control all of Plex’s recommendation behaviour.

A show appearing in that row does not necessarily mean that MyAnimeList identifies it as a sequel, prequel, spin-off, or adaptation.

</details>

<details>
<summary><strong>Ratings appear on the series page but not on library cards</strong></summary>

Plex handles custom-provider ratings differently from ratings supplied by Plex’s built-in metadata agents.

The MAL rating may still appear on series and episode detail pages, but Plex may not index custom-provider ratings for library sorting.

Changing `rating_source` between TMDB and IMDb changes the displayed audience-rating icon only; it does not fix sorting.

</details>

<details>
<summary><strong>Some cast or staff members are missing</strong></summary>

Possible causes include:

- No Japanese voice actor is listed
- Voice-actor fallback is disabled
- MAL does not provide a compatible staff role
- The Tenrai endpoint did not return that person
- Plex ignored or cached part of the refreshed metadata

Check `logs\provider.log` while refreshing the series.

</details>

## Project information

<details>
<summary><strong>Credits</strong></summary>

This project was inspired by the original:

### [Fribb/MyAnimeList.bundle](https://github.com/Fribb/MyAnimeList.bundle)

The original plugin provided MyAnimeList metadata through Plex’s older plugin and metadata-agent framework.

This project aims to provide similar metadata coverage using Plex’s newer HTTP-based Custom Metadata Provider system.

The implementation in this repository is designed for the modern provider API and does not require the legacy Plex plugin framework.

</details>

<details>
<summary><strong>Data sources and trademarks</strong></summary>

Anime metadata is based on MyAnimeList-compatible data supplied through the Tenrai API.

This project is an independent community project and is not affiliated with, sponsored by, or endorsed by:

- MyAnimeList
- Plex
- Plex Media Server
- Tenrai
- Fribb

MyAnimeList, Plex, and other product names are trademarks of their respective owners.

Metadata, artwork, character images, and profile images remain the property of their respective owners and sources.

</details>

<details>
<summary><strong>Licence</strong></summary>

This project is distributed under the MIT License.

See the [`LICENSE`](LICENSE) file for the complete licence text.

---

Copyright © 2026 PickledCakes

</details>
