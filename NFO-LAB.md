# v1.8.8 experimental · Series status

This standalone experiment leaves the normal MAL provider, scheduler and updater alone. The version number belongs to the test provider only. No JWT changes. Run on the Windows host running Plex Media Server, using a source installation with a working virtual environment. Plex must offer the Plex NFO Series agent. Local PMS port 32400 and free loopback port 4568 are assumed.

## Start

Place nfo_lab.py from this branch beside app.py, open PowerShell there and run:

```powershell
.\.venv\Scripts\python.exe .\nfo_lab.py
```

The script generates six synthetic 75-second clips in data/status-lab, three per experiment. Keep the window open. The inspector uses GET requests only. It accepts PLEX_TOKEN from the environment or prompts privately for a token. It cannot reuse the running SYSTEM service's encrypted credential from your user session. Never share the token. The script has no cloud API dependency.

## Set up two separate TV libraries

| Exact name | Folder under data/status-lab | Agent |
|---|---|---|
| Status Lab NFO | NFO | Plex NFO Series |
| Status Lab Direct | Direct | A separate custom TV agent using MAL Status Lab as its only metadata provider |

Begin with NFO alone if preferred. Add the Direct arm before swapping if testing both. Never point either library at real media. For Direct, register http://127.0.0.1:4568 as a custom provider in Plex Settings → Metadata Agents, then create a new agent for this test. Do not modify an existing one. Direct sends an experimental top-level status only on shows. It sends no genre or summary status. NFO uses tvshow.nfo plus per-episode files. The summary marker identifies each refresh.

## Run the test

1. Wait until each library shows Alpha, Bravo and Charlie. Inspect the **show** pages in Plex Web, the Advanced Filters list, and Apple TV. Record whether there is a distinct airing indicator. A summary like “Probe NFO Alpha pass A” is only a control.
2. In the console press 1 and Enter for NFO, then 2 and Enter if using Direct. Check that all_markers_seen is true. If false, verify the library names and agents and refresh the test library. Do not interpret absent fields from an incomplete scan.
3. Press 3 once to swap the inputs. In Plex, run Refresh All Metadata on each **test** library only. Wait for the pass B summaries. Inspect the clients again and repeat the console inspections.
4. Check data/status-lab/report-NFO-A.json and report-NFO-B.json, plus the Direct pair when applicable. Repeating an inspection replaces only the matching mode and pass report. Press Q to exit. The pass is retained on restart.

| Show | Pass A | Pass B |
|---|---|---|
| Alpha | Continuing | Ended |
| Bravo | Ended | Continuing |
| Charlie | omitted | omitted |

A candidate field should swap with the input while Charlie stays constant. Reports check selected status-like fields in the list and detail JSON, show-level XML attributes and advertised filter keys. They omit raw response bodies, file paths and authentication headers. Review before sharing. The comparison is evidence of API exposure, not proof of database storage or UI rendering. Missing signals do not rule out private storage, unusual field names or unrelated client-specific behavior. An unavailable filter list is inconclusive. No real media is modified.

## Cleanup

Remove only the temporary Plex libraries, test agent and test provider. Quit the script and remove the generated data/status-lab folder when finished with the reports. Leave the main data directory intact.
