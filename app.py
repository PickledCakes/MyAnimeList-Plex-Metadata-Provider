from __future__ import annotations

import json
import metadata as mal
from collections import OrderedDict
from werkzeug.exceptions import HTTPException
import logging
import threading
import time
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote_plus

import requests
from flask import Flask, jsonify, request
from waitress import serve

PROVIDER_ID = "tv.plex.agents.custom.pickledcakes.myanimelist.tv"
PROVIDER_TITLE = "MyAnimeList via Tenrai"
VERSION = "1.8.0"
ROOT_PATH = "/tv"


def app_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def load_json_file(name: str, defaults: dict[str, Any]) -> dict[str, Any]:
    path = app_dir() / name
    values = defaults.copy()
    if path.exists():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(loaded, dict):
                raise ValueError("root value must be a JSON object")
            values.update(loaded)
        except Exception as exc:
            print(f"WARNING: Could not read {name}: {exc}")
    return values


def bool_setting(value: Any, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        lowered = value.strip().casefold()
        if lowered in {"true", "yes", "on", "1"}:
            return True
        if lowered in {"false", "no", "off", "0"}:
            return False
    return default


CONFIG = load_json_file(
    "config.json",
    {
        "port": 4567,
        "api_base": "https://api.tenrai.org/v1",
        "request_timeout_seconds": 20,
    },
)
DEFAULTS = {
    **mal.DEFAULTS,
    "title_language": "default",
    "voice_actor_language": "Japanese",
    "voice_actor_fallback": True,
    "cast_image": "character",
    "include_cast": True,
    "include_directors": True,
    "include_writers": True,
    "include_producers": True,
    "include_genres": True,
    "include_themes": True,
    "include_demographics": True,
    "include_studios": True,
    "episode_title_language": "default",
    "include_episode_synopses": True,
    "episode_synopsis_fallback_requests": False,
    "include_episode_scores": True,
    "include_additional_posters": True,
    "poster_as_square_art": True,
    "include_background": False,
    "rating_source": "tmdb",
    "tenrai_requests_per_second": 3,
    "tenrai_requests_per_minute": 90,
    "tenrai_retry_attempts": 3,
    "tenrai_retry_default_seconds": 30,
    "tenrai_retry_forbidden_seconds": 60,
    "tenrai_retry_temporary_403": True,
}
SETTINGS = load_json_file("settings.json", DEFAULTS)

API_BASE = str(CONFIG.get("api_base", "https://api.tenrai.org/v1")).rstrip("/")
TIMEOUT = int(CONFIG.get("request_timeout_seconds", 20))
PORT = int(CONFIG.get("port", 4567))


def int_setting(value: Any, default: int, minimum: int, maximum: int) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return default
    return max(minimum, min(maximum, parsed))


def apply_settings(values):
    global SETTINGS, TENRAI_RETRY_TEMPORARY_403, PREFERRED_TITLE, PREFERRED_VOICE_LANGUAGE, VOICE_ACTOR_FALLBACK, CAST_IMAGE, INCLUDE_CAST, INCLUDE_DIRECTORS, INCLUDE_WRITERS, INCLUDE_PRODUCERS, INCLUDE_GENRES, INCLUDE_THEMES, INCLUDE_DEMOGRAPHICS, INCLUDE_STUDIOS, EPISODE_TITLE_LANGUAGE, INCLUDE_EPISODE_SYNOPSES, EPISODE_SYNOPSIS_FALLBACK_REQUESTS, INCLUDE_EPISODE_SCORES, INCLUDE_ADDITIONAL_PICTURES, POSTER_AS_SQUARE_ART, INCLUDE_BACKGROUND, RATING_SOURCE, TENRAI_REQUESTS_PER_SECOND, TENRAI_REQUESTS_PER_MINUTE, TENRAI_RETRY_ATTEMPTS, TENRAI_RETRY_DEFAULT_SECONDS, TENRAI_RETRY_FORBIDDEN_SECONDS
    SETTINGS = values
    PREFERRED_TITLE = str(SETTINGS.get("title_language", "default"))
    PREFERRED_VOICE_LANGUAGE = str(SETTINGS.get("voice_actor_language", "Japanese"))
    VOICE_ACTOR_FALLBACK = bool_setting(SETTINGS.get("voice_actor_fallback"), True)
    CAST_IMAGE = str(SETTINGS.get("cast_image", "character"))
    INCLUDE_CAST = bool_setting(SETTINGS.get("include_cast"), True)
    INCLUDE_DIRECTORS = bool_setting(SETTINGS.get("include_directors"), True)
    INCLUDE_WRITERS = bool_setting(SETTINGS.get("include_writers"), True)
    INCLUDE_PRODUCERS = bool_setting(SETTINGS.get("include_producers"), True)
    INCLUDE_GENRES = bool_setting(SETTINGS.get("include_genres"), True)
    INCLUDE_THEMES = bool_setting(SETTINGS.get("include_themes"), True)
    INCLUDE_DEMOGRAPHICS = bool_setting(SETTINGS.get("include_demographics"), True)
    INCLUDE_STUDIOS = bool_setting(SETTINGS.get("include_studios"), True)
    EPISODE_TITLE_LANGUAGE = (
        str(SETTINGS.get("episode_title_language", "default")).strip().casefold()
    )
    INCLUDE_EPISODE_SYNOPSES = bool_setting(
        SETTINGS.get("include_episode_synopses"), True
    )
    EPISODE_SYNOPSIS_FALLBACK_REQUESTS = bool_setting(
        SETTINGS.get("episode_synopsis_fallback_requests"), False
    )
    INCLUDE_EPISODE_SCORES = bool_setting(SETTINGS.get("include_episode_scores"), True)
    INCLUDE_ADDITIONAL_PICTURES = bool_setting(
        SETTINGS.get("include_additional_posters"), True
    )
    POSTER_AS_SQUARE_ART = bool_setting(SETTINGS.get("poster_as_square_art"), True)
    INCLUDE_BACKGROUND = bool_setting(SETTINGS.get("include_background"), False)
    RATING_SOURCE = str(SETTINGS.get("rating_source", "tmdb")).strip().casefold()

    TENRAI_REQUESTS_PER_SECOND = int_setting(
        SETTINGS.get("tenrai_requests_per_second"), 3, 1, 4
    )
    TENRAI_REQUESTS_PER_MINUTE = int_setting(
        SETTINGS.get("tenrai_requests_per_minute"), 90, 1, 120
    )
    TENRAI_RETRY_ATTEMPTS = int_setting(SETTINGS.get("tenrai_retry_attempts"), 3, 0, 10)
    TENRAI_RETRY_DEFAULT_SECONDS = int_setting(
        SETTINGS.get("tenrai_retry_default_seconds"), 30, 1, 300
    )
    TENRAI_RETRY_FORBIDDEN_SECONDS = int_setting(
        SETTINGS.get("tenrai_retry_forbidden_seconds"), 60, 1, 600
    )
    TENRAI_RETRY_TEMPORARY_403 = bool_setting(
        SETTINGS.get("tenrai_retry_temporary_403"), True
    )

    if "TENRAI_RATE_LIMITER" in globals():
        TENRAI_RATE_LIMITER.per_second = TENRAI_REQUESTS_PER_SECOND
        TENRAI_RATE_LIMITER.per_minute = TENRAI_REQUESTS_PER_MINUTE


apply_settings(SETTINGS)
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler(app_dir() / "mal-provider.log", encoding="utf-8"),
    ],
)
log = logging.getLogger("mal-provider")
app = Flask(__name__)


class TenraiRateLimiter:
    """Thread-safe rolling-window limiter shared by every provider request."""

    def __init__(self, per_second: int, per_minute: int) -> None:
        self.per_second = per_second
        self.per_minute = per_minute
        self._timestamps: list[float] = []
        self._lock = threading.Lock()

    def wait(self) -> None:
        while True:
            sleep_for = 0.0
            with self._lock:
                now = time.monotonic()
                self._timestamps = [
                    timestamp
                    for timestamp in self._timestamps
                    if now - timestamp < 60.0
                ]

                second_window = [
                    timestamp for timestamp in self._timestamps if now - timestamp < 1.0
                ]

                waits: list[float] = []
                if len(second_window) >= self.per_second:
                    waits.append(1.0 - (now - second_window[0]))
                if len(self._timestamps) >= self.per_minute:
                    waits.append(60.0 - (now - self._timestamps[0]))

                if waits:
                    sleep_for = max(0.01, max(waits))
                else:
                    self._timestamps.append(now)
                    return

            log.debug("Tenrai client rate limiter waiting %.2f second(s)", sleep_for)
            time.sleep(sleep_for)


TENRAI_RATE_LIMITER = TenraiRateLimiter(
    TENRAI_REQUESTS_PER_SECOND,
    TENRAI_REQUESTS_PER_MINUTE,
)

session = requests.Session()
session.headers.update({"User-Agent": f"MAL-Plex-Provider/{VERSION}"})
CACHE = OrderedDict()
CACHE_LOCK = threading.Lock()
FETCH_LOCKS = [threading.Lock() for _ in range(32)]


def api_get(path, params=None):
    key = (path, tuple(sorted((params or {}).items())))
    with FETCH_LOCKS[hash(key) % 32]:
        with CACHE_LOCK:
            hit = CACHE.get(key)
            if hit and time.monotonic() < hit[0]:
                return hit[1]
        payload = fetch(path, params)
        if payload.get("data"):
            with CACHE_LOCK:
                CACHE[key] = (time.monotonic() + 600, payload)
                CACHE.move_to_end(key)
                while len(CACHE) > 512:
                    CACHE.popitem(last=False)
        return payload


class ProviderError(RuntimeError):
    pass


def safe_response_preview(response: requests.Response, limit: int = 500) -> str:
    """Return a compact, log-safe response preview for diagnostics."""
    try:
        body = response.text or ""
    except Exception:
        return "<unreadable response body>"

    body = " ".join(body.split())
    if not body:
        return "<empty response body>"
    if len(body) > limit:
        return body[:limit] + "..."
    return body


def retry_after_seconds(
    response: requests.Response,
    default_seconds: int,
    maximum_seconds: int = 600,
) -> float:
    value = response.headers.get("Retry-After")
    try:
        seconds = float(value) if value else float(default_seconds)
    except (TypeError, ValueError):
        seconds = float(default_seconds)
    return max(1.0, min(seconds, float(maximum_seconds)))


def is_temporary_forbidden(response: requests.Response) -> bool:
    """Identify 403 responses that look like rate limiting or an IP cooldown."""
    if response.status_code != 403:
        return False

    if response.headers.get("Retry-After"):
        return True

    preview = safe_response_preview(response).casefold()
    markers = (
        "rate limit",
        "too many requests",
        "temporarily blocked",
        "temporary block",
        "access temporarily denied",
        "try again later",
        "cooldown",
        "cloudflare",
        "forbidden",
    )
    return any(marker in preview for marker in markers)


def fetch(
    path: str, params: dict[str, Any] | None = None, server_key=None
) -> dict[str, Any]:
    url = f"{API_BASE}{path}"
    last_error: Exception | None = None

    for attempt in range(TENRAI_RETRY_ATTEMPTS + 1):
        TENRAI_RATE_LIMITER.wait()

        try:
            log.info("Tenrai GET %s", url)
            response = session.get(
                url,
                params=params,
                timeout=TIMEOUT,
                headers={"X-Server-Key": server_key} if server_key else {},
                allow_redirects=False,
            )
        except requests.RequestException as exc:
            last_error = exc
            if attempt >= TENRAI_RETRY_ATTEMPTS:
                raise ProviderError(f"Tenrai request failed: {exc}") from exc

            delay = min(2**attempt, 10)
            log.warning(
                "Tenrai connection error; retrying in %s second(s) (%s/%s): %s",
                delay,
                attempt + 1,
                TENRAI_RETRY_ATTEMPTS,
                exc,
            )
            time.sleep(delay)
            continue

        log.info("Tenrai status %s for %s", response.status_code, path)
        panel.api_log.appendleft(
            time.strftime("%H:%M:%S  ") + f"Tenrai {response.status_code} {path}"
        )

        if response.status_code == 429:
            retry_after = retry_after_seconds(
                response,
                TENRAI_RETRY_DEFAULT_SECONDS,
                600,
            )
            preview = safe_response_preview(response)
            log.warning(
                "Tenrai HTTP 429 response: %s | Retry-After=%r",
                preview,
                response.headers.get("Retry-After"),
            )

            if attempt >= TENRAI_RETRY_ATTEMPTS:
                raise ProviderError(
                    f"Tenrai rate limit exceeded after {attempt + 1} attempt(s). "
                    f"Retry after approximately {retry_after:g} second(s)."
                )

            log.warning(
                "Tenrai returned HTTP 429; waiting %.1f second(s) before retry (%s/%s)",
                retry_after,
                attempt + 1,
                TENRAI_RETRY_ATTEMPTS,
            )
            time.sleep(retry_after)
            continue

        if (
            response.status_code == 403
            and TENRAI_RETRY_TEMPORARY_403
            and is_temporary_forbidden(response)
        ):
            retry_after = retry_after_seconds(
                response,
                TENRAI_RETRY_FORBIDDEN_SECONDS,
                600,
            )
            preview = safe_response_preview(response)
            log.warning(
                "Tenrai HTTP 403 may be a temporary IP block or edge-rate-limit response. "
                "Body: %s | Server=%r | Retry-After=%r",
                preview,
                response.headers.get("Server"),
                response.headers.get("Retry-After"),
            )

            if attempt >= TENRAI_RETRY_ATTEMPTS:
                raise ProviderError(
                    "Tenrai temporarily refused this IP with HTTP 403 after "
                    f"{attempt + 1} attempt(s). Stop refreshing and try again later."
                )

            log.warning(
                "Waiting %.1f second(s) before retrying temporary HTTP 403 (%s/%s)",
                retry_after,
                attempt + 1,
                TENRAI_RETRY_ATTEMPTS,
            )
            time.sleep(retry_after)
            continue

        if response.status_code >= 400:
            preview = safe_response_preview(response)
            log.error(
                "Tenrai HTTP %s response body: %s | Content-Type=%r | Server=%r",
                response.status_code,
                preview,
                response.headers.get("Content-Type"),
                response.headers.get("Server"),
            )
            raise ProviderError(
                f"Tenrai returned HTTP {response.status_code} for {response.url}"
            )

        try:
            payload = response.json()
        except ValueError as exc:
            preview = safe_response_preview(response)
            log.error("Tenrai returned invalid JSON: %s", preview)
            raise ProviderError("Tenrai returned invalid JSON") from exc

        if not isinstance(payload, dict):
            raise ProviderError("Tenrai returned an unexpected response")

        return payload

    raise ProviderError(f"Tenrai request failed: {last_error or 'unknown error'}")


def first_data(payload: dict[str, Any]) -> dict[str, Any]:
    data = payload.get("data")
    if not isinstance(data, dict):
        raise ProviderError("Tenrai response did not contain a data object")
    return data


def data_list(payload: dict[str, Any]) -> list[dict[str, Any]]:
    data = payload.get("data", [])
    if not isinstance(data, list):
        return []
    return [x for x in data if isinstance(x, dict)]


def parse_date(value: Any) -> str | None:
    if not value:
        return None
    text = str(value)
    match = re.match(r"(\d{4}-\d{2}-\d{2})", text)
    return match.group(1) if match else None


def title_for(anime: dict[str, Any]) -> str:
    # Match the original bundle's configurable title preference.
    titles = anime.get("titles")
    wanted_order = [PREFERRED_TITLE, "Default", "English", "Japanese"]
    if isinstance(titles, list):
        seen: set[str] = set()
        for wanted in wanted_order:
            wanted_key = str(wanted).casefold()
            if wanted_key in seen:
                continue
            seen.add(wanted_key)
            for item in titles:
                if (
                    isinstance(item, dict)
                    and str(item.get("type") or "").casefold() == wanted_key
                    and item.get("title")
                ):
                    return str(item["title"])
    return str(
        anime.get("title")
        or anime.get("title_english")
        or anime.get("title_japanese")
        or "Unknown"
    )


def original_japanese_title(anime: dict[str, Any]) -> str | None:
    value = anime.get("title_japanese")
    if value:
        return str(value)
    titles = anime.get("titles")
    if isinstance(titles, list):
        for item in titles:
            if (
                isinstance(item, dict)
                and str(item.get("type") or "").casefold() == "japanese"
                and item.get("title")
            ):
                return str(item["title"])
    return None


def episode_title_for(episode: dict[str, Any], number: int) -> str:
    language = EPISODE_TITLE_LANGUAGE
    field_orders = {
        "english": ("title", "title_english", "title_romanji", "title_japanese"),
        "japanese": ("title_japanese", "title", "title_romanji", "title_english"),
        "romanji": ("title_romanji", "title", "title_english", "title_japanese"),
        "romaji": ("title_romanji", "title", "title_english", "title_japanese"),
        "default": ("title", "title_english", "title_romanji", "title_japanese"),
    }
    for field in field_orders.get(language, field_orders["default"]):
        value = episode.get(field)
        if value:
            return str(value)
    return f"Episode {number}"


def rating_image() -> str:
    return (
        "imdb://image.rating"
        if RATING_SOURCE == "imdb"
        else "themoviedb://image.rating"
    )


def aired_date(anime: dict[str, Any]) -> str | None:
    aired = anime.get("aired")
    if isinstance(aired, dict):
        value = parse_date(aired.get("from"))
        if value:
            return value
    year = (
        anime.get("year") or ((aired.get("prop") or {}).get("from") or {}).get("year")
        if isinstance(aired, dict)
        else anime.get("year")
    )
    if isinstance(year, int) and 1 <= year <= 9999:
        return f"{year:04d}-01-01"
    return None


def image_url(anime: dict[str, Any]) -> str | None:
    images = anime.get("images")
    if not isinstance(images, dict):
        return None
    jpg = images.get("jpg")
    if not isinstance(jpg, dict):
        return None
    return jpg.get("large_image_url") or jpg.get("image_url")


def duration_ms(anime: dict[str, Any]) -> int | None:
    return mal.runtime(anime.get("duration"))


def mal_id_from_text(*values: Any) -> int | None:
    for value in values:
        if value is None:
            continue
        text = str(value)
        for pattern in (
            r"\[mal-(\d+)\]",
            r"myanimelist(?:\.tv)?://(?:show/)?(?:mal-show-)?(\d+)",
            r"mal-show-(\d+)",
        ):
            m = re.search(pattern, text, re.I)
            if m:
                return int(m.group(1))
    return None


def show_key(mal_id: int) -> str:
    return f"mal-show-{mal_id}"


def season_key(mal_id: int, season: int = 1) -> str:
    return f"mal-season-{mal_id}-{season}"


def episode_key(mal_id: int, episode: int, season: int = 1) -> str:
    return f"mal-episode-{mal_id}-{season}-{episode}"


def guid_for(key: str) -> str:
    # Plex requires modern provider GUIDs to include the metadata type path,
    # e.g. provider://show/ratingKey, provider://season/ratingKey.
    if key.startswith("mal-show-"):
        kind = "show"
    elif key.startswith("mal-season-"):
        kind = "season"
    elif key.startswith("mal-episode-"):
        kind = "episode"
    else:
        raise ProviderError(f"Cannot determine GUID type for key: {key}")
    return f"{PROVIDER_ID}://{kind}/{key}"


def metadata_container(
    items: list[dict[str, Any]], offset: int = 0, total: int | None = None
):
    return {
        "MediaContainer": {
            "offset": offset,
            "totalSize": len(items) if total is None else total,
            "identifier": PROVIDER_ID,
            "size": len(items),
            "Metadata": items,
        }
    }


def show_metadata(
    anime: dict[str, Any], include_children: bool = False, include_credits: bool = False
) -> dict[str, Any]:
    mal_id = int(anime["mal_id"])
    title = title_for(anime)
    release = aired_date(anime)
    poster = image_url(anime)
    # Plex metadata providers call the square-art image type "backgroundSquare".
    # Reuse MAL's default poster and intentionally omit normal background art.
    square_art = poster if POSTER_AS_SQUARE_ART else None
    item: dict[str, Any] = {
        "ratingKey": show_key(mal_id),
        "key": f"/library/metadata/{show_key(mal_id)}",
        "guid": guid_for(show_key(mal_id)),
        "type": "show",
        "title": title,
        "originalTitle": original_japanese_title(anime),
        "originallyAvailableAt": release,
        "year": int(release[:4]) if release else None,
        "summary": anime.get("synopsis") or "",
        "contentRating": anime.get("rating") or None,
        "studio": (
            (
                ", ".join(
                    x.get("name")
                    for x in anime.get("studios", [])
                    if isinstance(x, dict) and x.get("name")
                )
                or None
            )
            if INCLUDE_STUDIOS
            else None
        ),
        "duration": duration_ms(anime),
        "thumb": poster,
        "Image": (
            ([{"alt": title, "type": "coverPoster", "url": poster}] if poster else [])
            + (
                [{"alt": title, "type": "backgroundSquare", "url": square_art}]
                if square_art
                else []
            )
        ),
        "Genre": [
            {"tag": x["name"]}
            for group, enabled in (
                ("genres", INCLUDE_GENRES),
                ("themes", INCLUDE_THEMES),
                ("demographics", INCLUDE_DEMOGRAPHICS),
            )
            if enabled
            for x in anime.get(group, [])
            if isinstance(x, dict) and x.get("name")
        ],
        "Guid": [{"id": f"myanimelist://{mal_id}"}],
    }
    item["Genre"].extend(
        {"tag": t}
        for t in mal.tags(anime, SETTINGS)
        if t not in {g["tag"] for g in item["Genre"]}
    )
    if include_credits:
        try:
            header = mal.progress(anime, SETTINGS, lambda: get_all_episodes(mal_id))
            item["summary"] = mal.summary(item["summary"], header)
        except ProviderError:
            log.warning("Airing count unavailable for %s", mal_id)
        if SETTINGS["related_shows"]:
            recs = safe_data_list(f"/anime/{mal_id}/recommendations")
            related = [
                r.get("entry", {})
                for r in sorted(recs, key=lambda r: r.get("votes") or 0, reverse=True)
            ]
            rels = safe_data_list(f"/anime/{mal_id}/relations")
            family = [
                e for r in rels for e in r.get("entry", []) if e.get("type") == "anime"
            ]
            item["Similar"] = list(
                {
                    e["mal_id"]: {
                        "guid": guid_for(show_key(e["mal_id"])),
                        "tag": e.get("name") or e.get("title"),
                    }
                    for e in family + related
                    if e.get("mal_id")
                }.values()
            )[:15]
    score = anime.get("score")
    if score is not None:
        try:
            score_value = float(score)
        except (TypeError, ValueError):
            score_value = None

        if score_value is not None:
            rating_image = (
                "imdb://image.rating"
                if RATING_SOURCE == "imdb"
                else "themoviedb://image.rating"
            )
            item["Rating"] = [
                {
                    "type": "audience",
                    "value": score_value,
                    "image": rating_image,
                }
            ]

    if include_credits and (
        INCLUDE_CAST or INCLUDE_DIRECTORS or INCLUDE_WRITERS or INCLUDE_PRODUCERS
    ):
        credits = get_show_credits(mal_id)
        enabled_fields = {
            "Role": INCLUDE_CAST,
            "Director": INCLUDE_DIRECTORS,
            "Writer": INCLUDE_WRITERS,
            "Producer": INCLUDE_PRODUCERS,
        }
        for field, enabled in enabled_fields.items():
            if enabled and credits.get(field):
                item[field] = credits[field]
    if include_children:
        season = season_metadata(anime, 1, include_children=False)
        item["Children"] = {"size": 1, "Metadata": [season]}
    return {k: v for k, v in item.items() if v is not None}


def season_metadata(
    anime: dict[str, Any], season: int = 1, include_children: bool = False
) -> dict[str, Any]:
    mal_id = int(anime["mal_id"])
    title = title_for(anime)
    release = aired_date(anime)
    poster = image_url(anime)
    item: dict[str, Any] = {
        "ratingKey": season_key(mal_id, season),
        "key": f"/library/metadata/{season_key(mal_id, season)}",
        "guid": guid_for(season_key(mal_id, season)),
        "type": "season",
        "title": f"Season {season}",
        "index": season,
        "originallyAvailableAt": release,
        "year": int(release[:4]) if release else None,
        "thumb": poster,
        "parentRatingKey": show_key(mal_id),
        "parentKey": f"/library/metadata/{show_key(mal_id)}",
        "parentGuid": guid_for(show_key(mal_id)),
        "parentType": "show",
        "parentTitle": title,
        "parentThumb": poster,
    }
    if include_children:
        episodes = get_all_episodes(mal_id)
        item["Children"] = {
            "size": len(episodes),
            "Metadata": [
                episode_metadata(anime, ep, fetch_synopsis=True) for ep in episodes
            ],
        }
    return {k: v for k, v in item.items() if v is not None}


def get_episode_detail(mal_id, number):
    params = {"include": "characters,staff"} if SETTINGS["episode_credits"] else None
    return first_data(api_get(f"/anime/{mal_id}/episodes/{number}", params))


def single_episode(mal_id, number):
    if not SETTINGS["episode_credits"]:
        with CACHE_LOCK:
            hit = CACHE.get(
                (f"/anime/{mal_id}/episodes", (("page", (number - 1) // 100 + 1),))
            )
        if hit and time.monotonic() < hit[0]:
            for row in data_list(hit[1]):
                if row.get("mal_id") == number:
                    return row
    try:
        return get_episode_detail(mal_id, number)
    except ProviderError as exc:
        if "HTTP 404" not in str(exc):
            raise
        return {"mal_id": number, "title": f"Episode {number}"}


def episode_metadata(
    anime: dict[str, Any],
    episode: dict[str, Any],
    season: int = 1,
    fetch_synopsis: bool = False,
) -> dict[str, Any]:
    mal_id = int(anime["mal_id"])
    number = int(episode.get("mal_id") or episode.get("episode") or 0)
    show_title = title_for(anime)
    date = parse_date(episode.get("aired")) or aired_date(anime)

    synopsis = episode.get("synopsis") or episode.get("summary") or ""
    if (
        number > 0
        and fetch_synopsis
        and (
            (SETTINGS["episode_credits"] and "staff" not in episode)
            or (
                INCLUDE_EPISODE_SYNOPSES
                and EPISODE_SYNOPSIS_FALLBACK_REQUESTS
                and not synopsis
            )
        )
    ):
        try:
            detail = get_episode_detail(mal_id, number)
            episode = {**episode, **detail}
            synopsis = detail.get("synopsis") or synopsis
            date = parse_date(detail.get("aired")) or date
        except ProviderError:
            log.warning("Optional detail missing for %s/%s", mal_id, number)
    if not INCLUDE_EPISODE_SYNOPSES:
        synopsis = ""
    item = {
        "ratingKey": episode_key(mal_id, number, season),
        "key": f"/library/metadata/{episode_key(mal_id, number, season)}",
        "guid": guid_for(episode_key(mal_id, number, season)),
        "type": "episode",
        "title": episode_title_for(episode, number),
        "originalTitle": episode.get("title_japanese") or None,
        "summary": synopsis,
        "index": number,
        "originallyAvailableAt": date,
        "year": int(date[:4]) if date else None,
        "parentRatingKey": season_key(mal_id, season),
        "parentKey": f"/library/metadata/{season_key(mal_id, season)}",
        "parentGuid": guid_for(season_key(mal_id, season)),
        "parentType": "season",
        "parentTitle": f"Season {season}",
        "grandparentRatingKey": show_key(mal_id),
        "grandparentKey": f"/library/metadata/{show_key(mal_id)}",
        "grandparentGuid": guid_for(show_key(mal_id)),
        "grandparentType": "show",
        "grandparentTitle": show_title,
    }
    item["parentIndex"] = season
    item["duration"] = mal.runtime(
        episode.get("duration"), SETTINGS["episode_duration_unit"]
    )
    flags = [
        k.title()
        for k in ("filler", "recap")
        if SETTINGS["mark_" + k] and episode.get(k)
    ]
    if flags:
        item["title"] = "[" + " / ".join(flags) + "] " + item["title"]
    if SETTINGS["include_episode_images"] and (url := image_url(episode)):
        item["thumb"] = url
        item["Image"] = [{"type": "snapshot", "url": url, "alt": item["title"]}]
    if SETTINGS["episode_credits"]:
        item.update(
            {
                k: v
                for k, v in get_show_credits(mal_id, episode).items()
                if v
                and {
                    "Role": INCLUDE_CAST,
                    "Director": INCLUDE_DIRECTORS,
                    "Writer": INCLUDE_WRITERS,
                    "Producer": INCLUDE_PRODUCERS,
                }[k]
            }
        )
    raw_episode_score = episode.get("score")
    if INCLUDE_EPISODE_SCORES and raw_episode_score is not None:
        try:
            score_value = float(raw_episode_score)
            # MAL episode votes are presented on a five-point scale. Plex
            # audience ratings are sent on a ten-point scale for consistency.
            if 0.0 <= score_value <= 5.0:
                item["Rating"] = [
                    {
                        "image": rating_image(),
                        "type": "audience",
                        "value": round(score_value * 2.0, 1),
                    }
                ]
            else:
                log.warning(
                    "Ignoring unexpected episode score scale for MAL %s episode %s: %s",
                    mal_id,
                    number,
                    raw_episode_score,
                )
        except (TypeError, ValueError):
            log.warning(
                "Ignoring invalid episode score for MAL %s episode %s: %r",
                mal_id,
                number,
                raw_episode_score,
            )

    return {k: v for k, v in item.items() if v is not None}


def get_anime(mal_id: int) -> dict[str, Any]:
    return first_data(api_get(f"/anime/{mal_id}"))


def search_anime(title, year=None):
    params = {"q": title[:300], "limit": 10}
    results = data_list(api_get("/anime", params))
    if not results and SETTINGS["unapproved_fallback"]:
        results = data_list(api_get("/anime", {**params, "unapproved": "only"}))
    return sorted(results, key=lambda a: mal.rank(a, title, year), reverse=True)


def get_all_episodes(mal_id: int, max_pages: int = 200) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for page in range(1, max_pages + 1):
        payload = api_get(f"/anime/{mal_id}/episodes", {"page": page})
        out.extend(data_list(payload))
        pagination = payload.get("pagination") or {}
        if not isinstance(pagination, dict) or not pagination.get("has_next_page"):
            break
    else:
        raise ProviderError("Episode pagination limit reached")
    return out


def safe_data_list(path: str) -> list[dict[str, Any]]:
    try:
        return data_list(api_get(path))
    except ProviderError as exc:
        # Credits are optional. A temporary API problem should not prevent the
        # rest of the show's metadata from refreshing.
        log.warning("Optional credits request failed for %s: %s", path, exc)
        return []


def person_image_url(person: dict[str, Any]) -> str | None:
    images = person.get("images")
    if not isinstance(images, dict):
        return None
    jpg = images.get("jpg")
    if not isinstance(jpg, dict):
        return None
    return jpg.get("image_url") or jpg.get("large_image_url")


def character_image_url(character: dict[str, Any]) -> str | None:
    images = character.get("images")
    if not isinstance(images, dict):
        return None
    jpg = images.get("jpg")
    if not isinstance(jpg, dict):
        return None
    return jpg.get("image_url") or jpg.get("large_image_url")


def get_additional_picture_urls(mal_id: int) -> list[str]:
    if not INCLUDE_ADDITIONAL_PICTURES:
        return []
    urls: list[str] = []
    for entry in safe_data_list(f"/anime/{mal_id}/pictures"):
        images = entry.get("jpg") if isinstance(entry, dict) else None
        if not isinstance(images, dict):
            continue
        url = images.get("large_image_url") or images.get("image_url")
        if url and str(url) not in urls:
            urls.append(str(url))
    return urls


def unique_people(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: set[tuple[str, str]] = set()
    result: list[dict[str, Any]] = []
    for item in items:
        tag = str(item.get("tag") or "").strip()
        role = str(item.get("role") or "").strip()
        if not tag:
            continue
        key = (tag.casefold(), role.casefold())
        if key in seen:
            continue
        seen.add(key)
        result.append({k: v for k, v in item.items() if v})
    return result


def get_show_credits(mal_id: int, episode=None) -> dict[str, list[dict[str, Any]]]:
    roles: list[dict[str, Any]] = []
    directors: list[dict[str, Any]] = []
    writers: list[dict[str, Any]] = []
    producers: list[dict[str, Any]] = []

    # MAL lists voice performers per character and language. Prefer exactly one
    # Japanese performer for each character. If none exists, use the first
    # performer MAL supplies as a fallback.
    cast = (
        (
            episode.get("characters") or []
            if episode is not None
            else safe_data_list(f"/anime/{mal_id}/characters")
        )
        if INCLUDE_CAST
        else []
    )
    if SETTINGS["cast_mode"] == "main_first":
        cast = sorted(cast, key=lambda c: c.get("role") != "Main")
    for entry in cast:
        if SETTINGS["cast_mode"] == "main" and entry.get("role") != "Main":
            continue
        if (entry.get("favorites") or 0) < SETTINGS["min_favorites"]:
            continue
        character = entry.get("character")
        if not isinstance(character, dict):
            continue
        character_name = str(character.get("name") or "").strip()
        voice_actors = entry.get("voice_actors")
        if not isinstance(voice_actors, list) or not voice_actors:
            continue
        valid = [
            x
            for x in voice_actors
            if isinstance(x, dict) and isinstance(x.get("person"), dict)
        ]
        if not valid:
            continue
        chosen = next(
            (
                x
                for x in valid
                if str(x.get("language") or "").casefold()
                == PREFERRED_VOICE_LANGUAGE.casefold()
            ),
            None,
        )
        if chosen is None:
            if not VOICE_ACTOR_FALLBACK:
                continue
            chosen = valid[0]
        person = chosen["person"]
        actor_name = str(person.get("name") or "").strip()
        if not actor_name:
            continue
        role_item: dict[str, Any] = {"tag": actor_name, "role": character_name}
        # The original bundle defaults to character artwork for cast entries,
        # with an option to use the voice performer's photo instead.
        if CAST_IMAGE.casefold() == "voice actor".casefold():
            thumb = person_image_url(person)
        else:
            thumb = character_image_url(character)
        if thumb:
            role_item["thumb"] = thumb
        roles.append(role_item)

    # MAL's staff endpoint supplies people plus one or more production positions.
    staff = (
        (
            episode.get("staff") or []
            if episode is not None
            else safe_data_list(f"/anime/{mal_id}/staff")
        )
        if INCLUDE_DIRECTORS or INCLUDE_WRITERS or INCLUDE_PRODUCERS
        else []
    )
    for entry in staff:
        person = entry.get("person")
        if not isinstance(person, dict):
            continue
        name = str(person.get("name") or "").strip()
        if not name:
            continue
        base: dict[str, Any] = {"tag": name}
        thumb = person_image_url(person)
        if thumb:
            base["thumb"] = thumb
        positions = entry.get("positions")
        if not isinstance(positions, list):
            continue
        normalized = [str(x).strip().casefold() for x in positions if x]
        if any("director" in x for x in normalized):
            directors.append(base.copy())
        if any(
            any(
                term in x
                for term in (
                    "script",
                    "screenplay",
                    "series composition",
                    "original creator",
                )
            )
            for x in normalized
        ):
            writers.append(base.copy())
        if any("producer" in x for x in normalized):
            producers.append(base.copy())

    return {
        "Role": unique_people(roles),
        "Director": unique_people(directors),
        "Writer": unique_people(writers),
        "Producer": unique_people(producers),
    }


def parse_key(key: str) -> tuple[str, int, int | None, int | None]:
    patterns = [
        ("show", r"^mal-show-(\d+)$"),
        ("season", r"^mal-season-(\d+)-(\d+)$"),
        ("episode", r"^mal-episode-(\d+)-(\d+)-(\d+)$"),
    ]
    for kind, pattern in patterns:
        m = re.match(pattern, key)
        if m:
            nums = [int(v) for v in m.groups()]
            return (
                kind,
                nums[0],
                nums[1] if len(nums) > 1 else None,
                nums[2] if len(nums) > 2 else None,
            )
    raise ProviderError(f"Unknown rating key: {key}")


@app.errorhandler(ProviderError)
def handle_provider_error(exc: ProviderError):
    message = str(exc)
    status = (
        503
        if (
            "rate limit" in message.casefold()
            or "temporarily refused" in message.casefold()
            or "request failed" in message.casefold()
        )
        else 502
    )
    if "HTTP 404" in message or message.startswith("Unknown rating key"):
        status = 404
    if re.search(r"HTTP 5\d\d", message):
        status = 503
    log.warning("Provider error returned to Plex as HTTP %s: %s", status, message)
    return jsonify({"error": message}), status


@app.before_request
def log_request() -> None:
    if not request.path.startswith("/admin"):
        log.info("%s %s", request.method, request.path)


@app.after_request
def log_response(response):
    if request.path.startswith("/tv"):
        panel.api_log.appendleft(
            time.strftime("%H:%M:%S  ")
            + f"Plex {response.status_code} {request.path[:160]}"
        )
    if not request.path.startswith("/admin"):
        log.info("%s %s -> %s", request.method, request.path, response.status_code)
    return response


@app.get("/health")
def health():
    return jsonify(
        {
            "status": "ok",
            "version": VERSION,
            "provider": PROVIDER_TITLE,
            "api_base": API_BASE,
            "time": datetime.now(timezone.utc).isoformat(),
        }
    )


@app.get("/")
@app.get(ROOT_PATH)
def provider_info():
    types = [{"type": t, "Scheme": [{"scheme": PROVIDER_ID}]} for t in (2, 3, 4)]
    return jsonify(
        {
            "MediaProvider": {
                "identifier": PROVIDER_ID,
                "title": PROVIDER_TITLE,
                "version": VERSION,
                "Types": types,
                "Feature": [
                    {"type": "metadata", "key": "/library/metadata"},
                    {"type": "match", "key": "/library/metadata/matches"},
                ],
            }
        }
    )


@app.post("/library/metadata/matches")
@app.post("/tv/tv/library/metadata/matches")
@app.post(f"{ROOT_PATH}/library/metadata/matches")
def matches():
    body = request.get_json(force=True) or {}
    media_type = int(body.get("type", 0))
    include_children = bool(int(body.get("includeChildren", 0) or 0))
    explicit_id = mal_id_from_text(
        body.get("guid"),
        body.get("title"),
        body.get("parentTitle"),
        body.get("grandparentTitle"),
        body.get("filename"),
    )

    if media_type == 2:
        if explicit_id:
            results = [get_anime(explicit_id)]
        else:
            title = str(body.get("title") or "").strip()
            if not title:
                return jsonify(metadata_container([]))
            results = search_anime(title, body.get("year"))
        items = [
            show_metadata(x, include_children)
            for x in results[: (10 if body.get("manual") else 1)]
        ]
        return jsonify(metadata_container(items))

    title = str(body.get("parentTitle") or body.get("grandparentTitle") or "").strip()
    if explicit_id:
        anime = get_anime(explicit_id)
    elif title:
        found = search_anime(title, body.get("year"))
        if not found:
            return jsonify(metadata_container([]))
        anime = found[0]
    else:
        return jsonify(metadata_container([]))

    if media_type == 3:
        season = int(body.get("index") or 1)
        return jsonify(
            metadata_container([season_metadata(anime, season, include_children)])
        )
    if media_type == 4:
        season = int(body.get("parentIndex") or 1)
        number = int(body.get("index") or 0)
        episode = single_episode(int(anime["mal_id"]), number)
        return jsonify(
            metadata_container(
                [episode_metadata(anime, episode, season, fetch_synopsis=True)]
            )
        )
    return jsonify(metadata_container([]))


@app.get("/library/metadata/<rating_key>")
@app.get("/tv/tv/library/metadata/<rating_key>")
@app.get(f"{ROOT_PATH}/library/metadata/<rating_key>")
def metadata(rating_key: str):
    try:
        kind, mal_id, season, episode = parse_key(rating_key)
        anime = get_anime(mal_id)
        include_children = request.args.get("includeChildren", "0") == "1"
        if kind == "show":
            item = show_metadata(anime, include_children, include_credits=True)
        elif kind == "season":
            item = season_metadata(anime, season or 1, include_children)
        else:
            ep = single_episode(mal_id, episode)
            item = episode_metadata(anime, ep, season or 1, fetch_synopsis=True)
        return jsonify(metadata_container([item]))
    except ProviderError as exc:
        log.exception("Metadata failed")
        return handle_provider_error(exc)


@app.get("/library/metadata/<rating_key>/children")
@app.get("/tv/tv/library/metadata/<rating_key>/children")
@app.get(f"{ROOT_PATH}/library/metadata/<rating_key>/children")
def children(rating_key: str):
    try:
        kind, mal_id, season, _ = parse_key(rating_key)
        anime = get_anime(mal_id)
        if kind == "show":
            items = [season_metadata(anime, 1, False)]
        elif kind == "season":
            items = [
                episode_metadata(anime, ep, season or 1, fetch_synopsis=True)
                for ep in get_all_episodes(mal_id)
            ]
        else:
            items = []
        start = int(
            request.args.get(
                "X-Plex-Container-Start",
                request.headers.get("X-Plex-Container-Start", 0),
            )
        )
        size = int(
            request.args.get(
                "X-Plex-Container-Size",
                request.headers.get("X-Plex-Container-Size", 20),
            )
        )
        return jsonify(
            metadata_container(items[start : start + size], start, len(items))
        )
    except ProviderError as exc:
        return handle_provider_error(exc)


@app.get("/library/metadata/<rating_key>/grandchildren")
@app.get("/tv/tv/library/metadata/<rating_key>/grandchildren")
@app.get(f"{ROOT_PATH}/library/metadata/<rating_key>/grandchildren")
def grandchildren(rating_key: str):
    try:
        kind, mal_id, _, _ = parse_key(rating_key)
        if kind != "show":
            return jsonify(metadata_container([]))
        anime = get_anime(mal_id)
        items = [
            episode_metadata(anime, ep, 1, fetch_synopsis=True)
            for ep in get_all_episodes(mal_id)
        ]
        start = int(
            request.args.get(
                "X-Plex-Container-Start",
                request.headers.get("X-Plex-Container-Start", 0),
            )
        )
        size = int(
            request.args.get(
                "X-Plex-Container-Size",
                request.headers.get("X-Plex-Container-Size", 20),
            )
        )
        return jsonify(
            metadata_container(items[start : start + size], start, len(items))
        )
    except ProviderError as exc:
        return handle_provider_error(exc)


@app.get("/library/metadata/<rating_key>/extras")
@app.get("/tv/tv/library/metadata/<rating_key>/extras")
@app.get(f"{ROOT_PATH}/library/metadata/<rating_key>/extras")
def extras(rating_key: str):
    # Plex probes this endpoint during metadata refresh. Remote YouTube extras
    # are not supported here, so return a valid empty metadata container.
    return jsonify(metadata_container([]))


@app.get("/library/metadata/<rating_key>/images")
@app.get("/tv/tv/library/metadata/<rating_key>/images")
@app.get(f"{ROOT_PATH}/library/metadata/<rating_key>/images")
def images(rating_key: str):
    try:
        kind, mal_id, _, number = parse_key(rating_key)
        if kind == "episode":
            url = (
                image_url(single_episode(mal_id, number))
                if SETTINGS["include_episode_images"]
                else None
            )
            choices = (
                [{"type": "snapshot", "url": url, "alt": f"Episode {number}"}]
                if url
                else []
            )
            return jsonify(
                MediaContainer=dict(
                    offset=0,
                    size=len(choices),
                    totalSize=len(choices),
                    identifier=PROVIDER_ID,
                    Image=choices,
                )
            )
        anime = get_anime(mal_id)
        poster = image_url(anime)
        title = title_for(anime)
        images_out: list[dict[str, Any]] = []
        seen_urls: set[tuple[str, str]] = set()

        def add_image(image_type: str, url: str | None, alt: str) -> None:
            if not url:
                return
            key = (image_type, str(url))
            if key in seen_urls:
                return
            seen_urls.add(key)
            images_out.append({"type": image_type, "url": str(url), "alt": alt})

        # Match the original bundle: default MAL poster plus every additional
        # MAL picture as selectable posters. Only the default poster is also
        # assigned as Plex Square Art. No normal background is supplied.
        add_image("coverPoster", poster, title)
        if POSTER_AS_SQUARE_ART:
            add_image("backgroundSquare", poster, title)
        for index, url in enumerate(get_additional_picture_urls(mal_id), start=1):
            add_image("coverPoster", url, f"{title} — MAL picture {index}")

        # The artwork picker expects Image directly under MediaContainer.
        # Provider image type "backgroundSquare" is serialized by PMS as squareArt.
        return jsonify(
            {
                "MediaContainer": {
                    "offset": 0,
                    "totalSize": len(images_out),
                    "identifier": PROVIDER_ID,
                    "size": len(images_out),
                    "Image": images_out,
                }
            }
        )
    except ProviderError as exc:
        return handle_provider_error(exc)


@app.errorhandler(Exception)
def unhandled(exc: Exception):
    if isinstance(exc, HTTPException):
        return exc
    log.exception("Unhandled error")
    return jsonify({"error": "Internal provider error"}), 500


from control import Control

panel = Control(sys.modules[__name__])

if __name__ == "__main__":
    panel.start()
    log.info("Starting %s v%s", PROVIDER_TITLE, VERSION)
    log.info("Provider URL for Plex: http://127.0.0.1:%d%s", PORT, ROOT_PATH)
    log.info("Health check: http://127.0.0.1:%d/health", PORT)
    log.info("Loaded user settings from: %s", app_dir() / "settings.json")
    log.info(
        "Title: %s | Voice actors: %s | Fallback: %s | Cast image: %s",
        PREFERRED_TITLE,
        PREFERRED_VOICE_LANGUAGE,
        VOICE_ACTOR_FALLBACK,
        CAST_IMAGE,
    )
    log.info(
        "Cast=%s Directors=%s Writers=%s Producers=%s",
        INCLUDE_CAST,
        INCLUDE_DIRECTORS,
        INCLUDE_WRITERS,
        INCLUDE_PRODUCERS,
    )
    log.info(
        "Genres=%s Themes=%s Demographics=%s Studios=%s",
        INCLUDE_GENRES,
        INCLUDE_THEMES,
        INCLUDE_DEMOGRAPHICS,
        INCLUDE_STUDIOS,
    )
    log.info(
        "Episode titles=%s | Synopses=%s | Fallback requests=%s | Scores=%s",
        EPISODE_TITLE_LANGUAGE,
        INCLUDE_EPISODE_SYNOPSES,
        EPISODE_SYNOPSIS_FALLBACK_REQUESTS,
        INCLUDE_EPISODE_SCORES,
    )
    log.info("Additional posters=%s", INCLUDE_ADDITIONAL_PICTURES)
    log.info("Rating source=%s", RATING_SOURCE)
    log.info(
        "Square art from poster=%s | Background=%s | Rating badge=%s",
        POSTER_AS_SQUARE_ART,
        INCLUDE_BACKGROUND,
        RATING_SOURCE,
    )
    log.info(
        "Tenrai client limits=%s/sec, %s/min | retries=%s | "
        "429 default wait=%ss | temporary 403 retry=%s (%ss)",
        TENRAI_REQUESTS_PER_SECOND,
        TENRAI_REQUESTS_PER_MINUTE,
        TENRAI_RETRY_ATTEMPTS,
        TENRAI_RETRY_DEFAULT_SECONDS,
        TENRAI_RETRY_TEMPORARY_403,
        TENRAI_RETRY_FORBIDDEN_SECONDS,
    )
    serve(app, host="0.0.0.0", port=PORT, threads=8)
