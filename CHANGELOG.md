# Release notes

## 1.8.7

### Changes since 1.7.4

- Manage settings, test connections and queue maintenance from a local Windows control panel.
- Add airing status, episode counts and optional broadcast information. Scheduled checks use saved history to skip completed titles.
- Search matched series and update airing fields independently from Plex metadata refreshes.
- Generate landscape artwork from the first available episode. Resume interrupted bulk passes and inspect skipped titles.
- Update compatible Windows source installations in place with program-file backups and startup health checks.

### New in this patch

- Keep the preview area stable while loading a frame. Revisit up to ten previews per series in the browser session.
- Preview 3–5 candidates, replace individual frames, specify timestamps and upload only the selected alternatives.
- Limit tracked alternatives per series. The default is five. The selected image is excluded from the count.
- Estimate culling candidates for one series or a library. Reports are read-only. Uploads stop at the cap.

### Upgrade notes

Keep `settings.json`, `config.json` and the entire `data` directory. Existing provider IDs are unchanged. No rematch is required. Scheduled maintenance and experimental frame controls are disabled by default on fresh installs. See the [installation guide](README.md#start-here).
