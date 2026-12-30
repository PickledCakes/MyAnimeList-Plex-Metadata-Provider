"""Loopback-only control panel and single maintenance worker."""

import hmac
import json
import os
import secrets
import threading
import time
from collections import deque
from pathlib import Path
from zoneinfo import ZoneInfo
from flask import request, jsonify, abort, Response
from sync import Manager, Plex, detail, locked
import updater

CHOICES = dict(
    completed_episode_display=["hidden", "episode_count"],
    title_language=["default", "english", "japanese"],
    episode_title_language=["default", "english", "japanese", "romanji", "romaji"],
    cast_mode=["all", "main", "main_first"],
    cast_image=["character", "voice actor"],
    rating_source=["tmdb", "imdb"],
    episode_duration_unit=["minutes", "seconds"],
)
RANGES = dict(
    alternative_background_count=(3, 5),
    maximum_alternatives=(1, 100),
    plex_port=(1, 65535),
    library_id=(0, 2147483647),
    thumbnail_min_width=(320, 3840),
    min_favorites=(0, 10000000),
    tenrai_requests_per_second=(1, 4),
    tenrai_requests_per_minute=(1, 120),
    tenrai_retry_attempts=(0, 10),
    tenrai_retry_default_seconds=(1, 300),
    tenrai_retry_forbidden_seconds=(1, 600),
)
SINGLE = {
    "alternatives",
    "locked_choices",
    "status",
    "refresh",
    "backup",
    "restore",
    "recent",
    "regenerate",
}
GROUP = {"backfill", "backdrops", "update", "library", "missing", "test"}


def atomic(path, data):
    tmp = path.with_suffix(".tmp")
    with tmp.open("wb") as handle:
        handle.write(data)
    tmp.replace(path)


def validate(defaults, values):
    if not isinstance(values, dict):
        raise ValueError
    for key, value in values.items():
        if key not in defaults or type(value) != type(defaults[key]):
            raise ValueError
        if key in CHOICES and value not in CHOICES[key]:
            raise ValueError
        if type(value) == int:
            low, high = RANGES.get(key, (1, 8760))
            if not low <= value <= high:
                raise ValueError
        if isinstance(value, str) and not 0 < len(value) <= 100:
            raise ValueError
        if key == "broadcast_timezone":
            ZoneInfo(value)
    return values


class Control:
    def __init__(self, provider):
        self.p = provider
        self.root = provider.app_dir() / "data"
        self.root.mkdir(exist_ok=True, mode=0o700)
        password = self.root / "panel.key"
        if not password.exists():
            atomic(password, secrets.token_urlsafe(32).encode())
        self.password = password.read_text().strip()
        if not self.password:
            raise ValueError("Missing panel key")
        self.lock = threading.Lock()
        self.guard = threading.Lock()
        self.pending = deque()
        self.active = None
        self.events = deque(maxlen=100)
        self.api_log = deque(maxlen=100)
        self.running = ""
        self.cancel = threading.Event()
        self.progress = {}
        self.schedule = self.root / "schedule.json"
        self.due = {"automatic_updates": 0, "include_background": 0}
        if self.schedule.exists():
            self.due.update(json.loads(self.schedule.read_text()))
        self.last = ""
        self.secret = {}
        self.reload()
        provider.app.add_url_rule("/admin", "panel", self.page)
        provider.app.add_url_rule(
            "/admin/<action>", "panel_api", self.api, methods=["POST"]
        )

    def reload(self):
        for key in ("plex_token", "tenrai_key"):
            file = self.root / (key + ".bin")
            value = os.environ.get(key.upper(), "")
            if not value and file.exists() and os.name == "nt":
                import win32crypt

                try:
                    value = win32crypt.CryptUnprotectData(
                        file.read_bytes(), None, None, None, 1
                    )[1].decode()
                except Exception:
                    self.report("Credential unavailable under this Windows account")
            self.secret[key] = value

    def report(self, message):
        self.events.appendleft(time.strftime("%H:%M:%S  ") + message)
        self.p.log.info("%s", message)

    def local(self):
        if request.remote_addr not in ("127.0.0.1", "::1") or request.host.split(":")[
            0
        ] not in ("127.0.0.1", "localhost"):
            abort(403)

    def page(self):
        self.local()
        return Response(
            Path(__file__).with_name("panel.html").read_text(encoding="utf8"),
            mimetype="text/html",
            headers={
                "Cache-Control": "no-store",
                "X-Frame-Options": "DENY",
                "Referrer-Policy": "no-referrer",
                "Content-Security-Policy": "default-src 'none'; img-src data:; connect-src 'self'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'",
            },
        )

    def api(self, action):
        self.local()
        if not hmac.compare_digest(
            request.headers.get("X-Panel-Key", "").encode(), self.password.encode()
        ):
            abort(401)
        if not request.is_json or (request.content_length or 0) > 65536:
            abort(400)
        data = request.get_json()
        if not isinstance(data, dict):
            abort(400)
        if action == "art_lock":
            key = data.get("target")
            if type(key) != int or key < 1:
                abort(400)
            try:
                item = Plex(
                    self.p.SETTINGS["plex_port"], self.secret["plex_token"]
                ).item(key)
                if str(item.get("librarySectionID")) != str(
                    self.p.SETTINGS["library_id"]
                ):
                    return jsonify(error="Select a series in this library."), 400
                return jsonify(locked=locked(item, "art"))
            except Exception as exc:
                return jsonify(error=detail(exc)), 502
        if action == "frame":
            if not self.p.SETTINGS["enable_experimental_features"]:
                abort(403)
            key = data.get("target")
            seconds = data.get("seconds")
            if data.get("mode") == "publish" and data.get("confirm") != "publish":
                abort(400)
            if data.get("mode") == "survey":
                if type(data.get("keep")) != int or not 0 <= data["keep"] <= 100:
                    abort(400)
                if key == 0:
                    key = None
            if not (key is None and data.get("mode") == "survey") and (
                type(key) != int
                or key < 1
                or (
                    seconds is not None
                    and (type(seconds) != int or seconds < 0 or seconds > 359999)
                )
            ):
                abort(400)
            if not self.lock.acquire(False):
                return jsonify(error="Wait for maintenance to finish."), 409
            try:
                worker = Manager(
                    self.p,
                    self.root,
                    self.secret["plex_token"],
                    self.secret["tenrai_key"],
                    self.report,
                )
                if data.get("mode") == "survey":
                    return jsonify(worker.survey(key, data["keep"]))
                return jsonify(
                    worker.studio(key, data.get("mode"), seconds, data.get("token"))
                )
            except Exception as exc:
                msg = (
                    str(exc)
                    if type(exc) == ValueError
                    and str(exc).startswith(
                        (
                            "Frame ",
                            "Timestamp outside",
                            "No usable distinct",
                            "No readable first",
                        )
                    )
                    else detail(exc)
                )
                return jsonify(error=msg), 400
            finally:
                self.lock.release()
        if action == "state":
            with self.guard:
                snapshot = dict(
                    running=self.running,
                    current=self.active,
                    queue=list(self.pending),
                    stopping=self.cancel.is_set(),
                    progress=self.progress.copy(),
                )
            return jsonify(
                version=self.p.VERSION,
                settings={k: self.p.SETTINGS[k] for k in self.p.DEFAULTS},
                choices=CHOICES,
                limits=RANGES,
                credentials={k: bool(v) for k, v in self.secret.items()},
                windows=os.name == "nt",
                **snapshot,
                last=self.last,
                events=list(self.events.copy()),
                api_log=list(self.api_log.copy()),
                next=min(
                    (v for k, v in self.due.items() if self.p.SETTINGS[k]), default=0
                ),
            )
        if action == "remove":
            with self.guard:
                for entry in self.pending:
                    if entry["id"] == data.get("id"):
                        self.pending.remove(entry)
                        self.report("Removed from queue: " + entry["job"])
                        return jsonify(ok=True)
            return jsonify(error="Task no longer waiting."), 409
        if action == "cancel":
            with self.guard:
                if (
                    self.active
                    and data.get("id", self.active["id"]) == self.active["id"]
                ):
                    if data.get("all") is True:
                        self.pending.clear()
                    self.cancel.set()
                    self.report("Stop requested. Waiting for current operation.")
                    return jsonify(ok=True)
            return jsonify(error="That task has already ended."), 409
        if action == "version":
            try:
                return jsonify(available=updater.release()[1])
            except Exception:
                return jsonify(error="Could not check GitHub. Try again later."), 502
        if action == "shows":
            try:
                s = self.p.SETTINGS
                plex = Plex(s["plex_port"], self.secret["plex_token"])
                libraries = [
                    dict(id=int(x["key"]), name=x["title"])
                    for x in plex.container("/library/sections")["Directory"]
                    if x["type"] == "show"
                ]
                shows = []
                if s["library_id"]:
                    for row in plex.rows(
                        f'/library/sections/{s["library_id"]}/all', {"type": 2}
                    ):
                        if row.get("guid", "").startswith(
                            self.p.PROVIDER_ID + "://show/mal-show-"
                        ):
                            shows.append(
                                dict(
                                    id=int(row["ratingKey"]),
                                    title=row["title"],
                                    mal=row["guid"].split("-")[-1],
                                )
                            )
                return jsonify(libraries=libraries, shows=shows)
            except Exception:
                return jsonify(error="Check Plex token, port and TV library."), 502
        if action == "save":
            if not self.lock.acquire(False):
                return (
                    jsonify(
                        error="Wait for the queue to finish or stop maintenance before saving."
                    ),
                    409,
                )
            try:
                updated = {
                    **self.p.SETTINGS,
                    **validate(self.p.DEFAULTS, data.get("settings")),
                }
                for key in self.secret:
                    value = data.get(key, "")
                    if not value:
                        continue
                    if (
                        os.name != "nt"
                        or os.environ.get(key.upper())
                        or not isinstance(value, str)
                        or not value.isascii()
                        or len(value) > 512
                        or any(c.isspace() for c in value)
                    ):
                        raise ValueError
                    import win32crypt

                    file = self.root / (key + ".bin")
                    if value == "-":
                        file.unlink(missing_ok=True)
                    else:
                        atomic(
                            file,
                            win32crypt.CryptProtectData(
                                value.encode(), key, None, None, None, 1
                            ),
                        )
                self.reload()
                atomic(
                    self.p.app_dir() / "settings.json",
                    json.dumps(updated, indent=2).encode(),
                )
                self.p.apply_settings(updated)
                self.report("Settings saved")
                return jsonify(ok=True)
            except (ValueError, TypeError, KeyError):
                return jsonify(error="Check settings, credentials and timezone."), 400
            finally:
                self.lock.release()
        if action == "run":
            job = data.get("job")
            if (
                job in ("alternatives", "locked_choices")
                and not self.p.SETTINGS["enable_experimental_features"]
            ):
                abort(403)
            target = data.get("target")
            if (
                not isinstance(job, str)
                or job not in SINGLE | GROUP
                or (job in SINGLE and (type(target) != int or target < 1))
            ):
                abort(400)
            if (
                job
                in {
                    "alternatives",
                    "locked_choices",
                    "backfill",
                    "backdrops",
                    "library",
                    "refresh",
                    "restore",
                    "regenerate",
                    "recent",
                }
                and data.get("confirm") != job
            ):
                abort(400)
            position = self.launch(job, target if job in SINGLE else None)
            if position is None:
                return (
                    jsonify(
                        error="Already running or queued, queue full, or settings being saved."
                    ),
                    409,
                )
            return jsonify(ok=True, position=position)
        abort(404)

    def execute(self, job, target):
        try:
            if job == "test":
                self.p.fetch("/anime/1")
                self.report("Tenrai available")
                Plex(self.p.SETTINGS["plex_port"], self.secret["plex_token"]).container(
                    "/library/sections"
                )
                self.report("Plex available")
            else:
                worker = Manager(
                    self.p,
                    self.root,
                    self.secret["plex_token"],
                    self.secret["tenrai_key"],
                    self.report,
                    self.cancel.is_set,
                    self.progress,
                )
                if job == "scheduled":
                    worker.cfg.update(target)
                worker.run(job, None if job == "scheduled" else target)
            self.last = time.strftime("%Y-%m-%d %H:%M")
        except Exception as exc:
            self.report(f"{job} failed ({detail(exc)}).")

    def activate(self, entry):
        self.cancel.clear()
        self.progress = {}
        self.active = entry
        self.running = entry["job"]
        self.report("Starting " + self.running)

    def drain(self):
        while True:
            self.execute(self.active["job"], self.active["target"])
            with self.guard:
                if not self.pending:
                    self.running = ""
                    self.active = None
                    self.cancel.clear()
                    self.lock.release()
                    return
                self.activate(self.pending.popleft())

    def launch(self, job, target=None):
        entry = dict(job=job, target=target, id=secrets.token_hex(8))
        with self.guard:
            if self.active:
                if (
                    job == "scheduled"
                    or len(self.pending) >= 50
                    or any(
                        (
                            task["job"] == job
                            or {task["job"], job} == {"alternatives", "locked_choices"}
                        )
                        and task["target"] == target
                        for task in (self.active, *self.pending)
                    )
                ):
                    return None
                self.pending.append(entry)
                self.report(f"Queued {job} · position {len(self.pending)}")
                return len(self.pending)
            if not self.lock.acquire(False):
                return None
            self.activate(entry)
            threading.Thread(target=self.drain, daemon=True).start()
            return 0

    def scheduler(self):
        while True:
            time.sleep(30)
            s = self.p.SETTINGS
            if (
                (s["automatic_updates"] or s["include_background"])
                and s["library_id"]
                and self.secret["plex_token"]
            ):
                now = time.time()
                due = {k: bool(s[k] and now >= v) for k, v in self.due.items()}
                if any(due.values()) and self.launch("scheduled", due) == 0:
                    for k, enabled in due.items():
                        if enabled:
                            self.due[k] = now + 3600
                    atomic(self.schedule, json.dumps(self.due).encode())

    def start(self):
        threading.Thread(target=self.scheduler, daemon=True).start()
