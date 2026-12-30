"""Pure MAL metadata transforms shared by the provider and scheduler."""

import re
from datetime import datetime, timezone, timedelta
from zoneinfo import ZoneInfo

STATES = {
    "currently airing": "Currently Airing",
    "finished airing": "Finished Airing",
    "not yet aired": "Not Yet Aired",
}
DEFAULTS = dict(
    enable_experimental_features=False,
    alternative_background_count=3,
    maximum_alternatives=5,
    include_airing_status=True,
    include_progress=True,
    completed_episode_display="hidden",
    include_broadcast=False,
    broadcast_timezone="Asia/Tokyo",
    include_source=False,
    include_format=False,
    include_season=False,
    include_episode_images=True,
    mark_filler=False,
    mark_recap=False,
    episode_credits=False,
    cast_mode="all",
    min_favorites=0,
    related_shows=False,
    unapproved_fallback=False,
    automatic_updates=False,
    airing_hours=24,
    upcoming_hours=72,
    unknown_hours=168,
    final_check_hours=168,
    plex_port=32400,
    library_id=0,
    backup_before_refresh=True,
    thumbnail_min_width=1280,
    episode_duration_unit="minutes",
)


def state(anime):
    return STATES.get(
        str(anime.get("status")).strip().lower(),
        "Currently Airing" if anime.get("airing") is True else "Unknown",
    )


def runtime(value, unit="minutes"):
    if isinstance(value, (int, float)):
        return (
            int(value * (1000 if unit == "seconds" else 60000)) if value > 0 else None
        )
    total = sum(
        int(n) * {"h": 3600, "m": 60, "s": 1}[u]
        for n, u in re.findall(r"(\d+)\s*([hms])", str(value).lower())
    )
    return total * 1000 or None


def aired_count(rows, now=None):
    now = now or datetime.now(timezone.utc)
    ids = set()
    incomplete = False
    for ep in rows:
        try:
            num = int(ep.get("mal_id") or 0)
            stamp = ep.get("aired") or ""
            date = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
            if not date.tzinfo:
                date = date.replace(tzinfo=ZoneInfo("Asia/Tokyo"))
            if num > 0 and date <= now:
                ids.add(num)
        except (TypeError, ValueError):
            incomplete = True
    if not ids or incomplete or max(ids) != len(ids):
        return None
    return len(ids)


def broadcast(anime, zone):
    b = anime.get("broadcast") or {}
    try:
        day = [
            "monday",
            "tuesday",
            "wednesday",
            "thursday",
            "friday",
            "saturday",
            "sunday",
        ].index(b["day"].lower().rstrip("s"))
        h, m = map(int, b["time"].split(":"))
        now = datetime.now(ZoneInfo(b.get("timezone") or "Asia/Tokyo"))
        slot = now.replace(hour=h, minute=m, second=0, microsecond=0) + timedelta(
            days=(day - now.weekday()) % 7
        )
        if slot < now:
            slot += timedelta(days=7)
        return slot.astimezone(ZoneInfo(zone)).strftime("%A %H:%M %Z")
    except (AttributeError, ValueError, KeyError, TypeError):
        return ""


def progress(anime, settings, rows):
    status = state(anime)
    total = anime.get("episodes")
    total = total if isinstance(total, int) and total > 0 else None
    parts = []
    if settings["include_progress"]:
        if status == "Currently Airing":
            count = aired_count(rows())
            if count:
                parts.append(
                    f"{count}/{total} episodes aired"
                    if total and count <= total
                    else f"{count} episodes aired · Total TBA"
                )
            elif total:
                parts.append(f"{total} episodes planned")
        elif total and status == "Finished Airing":
            if settings.get("completed_episode_display") == "episode_count":
                parts.append(f"{total} episode" + ("s" if total != 1 else ""))
        elif total and status == "Not Yet Aired":
            parts.append(f"{total} episodes planned")
    if settings["include_broadcast"] and status == "Currently Airing":
        parts.append(broadcast(anime, settings["broadcast_timezone"]))
    return " · ".join(filter(None, parts))


def summary(original, header):
    original = re.sub(r"^\[MAL · [^\n]*\](?:\r?\n){0,2}", "", original or "")
    return (f"[MAL · {header}]\n\n" if header else "") + original


def tags(anime, settings):
    values = []
    for key, field in [("include_format", "type"), ("include_source", "source")]:
        if settings[key] and anime.get(field):
            values.append(anime[field])
    if settings["include_season"] and anime.get("season") and anime.get("year"):
        values.append(f"{anime['season'].title()} {anime['year']}")
    if settings["include_airing_status"] and state(anime) != "Unknown":
        values.append(state(anime))
    return values


def rank(anime, query, year):
    titles = [anime.get(k) for k in ("title", "title_english", "title_japanese")] + (
        anime.get("title_synonyms") or []
    )
    exact = any(str(t).strip().casefold() == query.casefold() for t in titles if t)
    start = (anime.get("aired") or {}).get("from") or ""
    return 3 * exact + 2 * bool(
        year and str(year) in (str(anime.get("year")), start[:4])
    )
