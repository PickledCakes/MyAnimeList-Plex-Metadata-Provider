"""Plex writes use the local server's ratingKey, never a provider ratingKey."""

import re
import json
import time
import sqlite3
import hashlib
from pathlib import Path
from contextlib import closing
import requests
import metadata as mal
import artwork
from PIL import Image
from io import BytesIO


class Plex:
    def __init__(self, port, token):
        if not token:
            raise ValueError("Plex token missing")
        self.base = f"http://127.0.0.1:{int(port)}"
        self.client = requests.Session()
        self.client.trust_env = False
        self.client.headers.update(
            {
                "Accept": "application/json",
                "X-Plex-Token": token,
                "X-Plex-Client-Identifier": "pickledcakes-mal-180",
            }
        )

    def call(self, path, method="GET", params=None, body=None):
        if (
            path != "/"
            and not re.fullmatch(r"/(?:identity|library/[A-Za-z0-9_./-]+)", path)
            or ".." in path
        ):
            raise ValueError("Unexpected Plex path")
        r = self.client.request(
            method,
            self.base + path,
            params=params,
            data=body,
            timeout=30,
            allow_redirects=False,
            headers=(
                {"Content-Type": "image/jpeg"}
                if body and body.startswith(b"\xff\xd8")
                else {}
            ),
        )
        if not 200 <= r.status_code < 300:
            raise RuntimeError(f"Plex HTTP {r.status_code}")
        return r

    def container(self, path, params=None):
        return self.call(path, params=params).json()["MediaContainer"]

    def rows(self, path, params=None):
        start = 0
        while True:
            data = self.container(
                path,
                {
                    **(params or {}),
                    "X-Plex-Container-Start": start,
                    "X-Plex-Container-Size": 200,
                },
            )
            items = data.get("Metadata") or []
            if not items:
                return
            yield from items
            start += len(items)
            if start >= int(data.get("totalSize", start)):
                return

    def item(self, key):
        return self.container(f"/library/metadata/{int(key)}", {"includeGuids": 1})[
            "Metadata"
        ][0]

    def binary(self, url):
        return self.call(url.split("?")[0]).content

    def upload(self, key, field, raw):
        self.call(f"/library/metadata/{int(key)}/{field}", "POST", body=raw)


def locked(item, field):
    return any(
        x.get("name") == field and str(x.get("locked")).lower() in ("1", "true")
        for x in item.get("Field", [])
    )


def changes(item, anime, settings, rows):
    edits = {}
    status = mal.state(anime)
    if status == "Unknown":
        return edits
    if settings["include_airing_status"] and not locked(item, "genre"):
        current = {g["tag"] for g in item.get("Genre", [])}
        old = (current & set(mal.STATES.values())) - {status}
        if old:
            edits["genre[].tag.tag-"] = ",".join(sorted(old))
        if status not in current:
            edits["genre[0].tag.tag"] = status
    if (settings["include_progress"] or settings["include_broadcast"]) and not locked(
        item, "summary"
    ):
        header = mal.progress(anime, settings, rows)
        old = item.get("summary") or ""
        updated = mal.summary(old, header)
        if updated != old and (header or status != "Currently Airing"):
            edits["summary.value"] = updated
    return edits


def due_at(status, previous, final_due, settings, now):
    if status == "Finished Airing":
        if previous in ("Currently Airing", "Not Yet Aired", "Unknown"):
            return now + settings["final_check_hours"] * 3600
        if final_due and final_due > now:
            return final_due
        return 0
    key = {"Currently Airing": "airing_hours", "Not Yet Aired": "upcoming_hours"}.get(
        status, "unknown_hours"
    )
    return now + settings[key] * 3600


class Manager:
    def __init__(self, provider, root, token, key, report):
        self.p = provider
        self.cfg = provider.SETTINGS.copy()
        self.root = root
        self.plex = Plex(self.cfg["plex_port"], token)
        self.secret = key
        self.report = report
        self.section = int(self.cfg["library_id"])

    def match(self, item):
        m = re.fullmatch(
            re.escape(self.p.PROVIDER_ID) + r"://show/mal-show-(\d+)",
            item.get("guid", ""),
        )
        return int(m[1]) if m else None

    def verify(self, key, mal_id):
        item = self.plex.item(key)
        if self.match(item) != mal_id or str(item.get("librarySectionID")) != str(
            self.section
        ):
            raise ValueError("Plex item changed")
        return item

    def batches(self, ids):
        for offset in range(0, len(ids), 25):
            group = ids[offset : offset + 25]
            if self.secret and self.p.API_BASE == "https://api.tenrai.org/v1":
                result = self.p.fetch(
                    "/anime/bulk",
                    {"ids": ",".join(map(str, group)), "include": "full"},
                    server_key=self.secret,
                )
                items = [x["full"] for x in result["data"]]
            else:
                params = (
                    {"ids": ",".join(map(str, group[1:]))} if len(group) > 1 else {}
                )
                result = self.p.fetch(f"/anime/{group[0]}/full", params)
                items = [result["data"]] + (result.get("included") or [])
            for anime in items:
                if anime.get("mal_id") in group:
                    yield anime

    def backup(self, item):
        key = int(item["ratingKey"])
        directory = self.folder / "backups" / str(key) / str(time.time_ns())
        directory.mkdir(parents=True)
        manifest = []
        for row in [item, *self.plex.rows(f"/library/metadata/{key}/children")]:
            for field in ("thumb", "art", "squareArt", "clearLogo"):
                if row.get(field):
                    raw = self.plex.binary(row[field])
                    with Image.open(BytesIO(raw)) as image:
                        image.verify()
                    name = f'{int(row["ratingKey"])}-{field}.img'
                    (directory / name).write_bytes(raw)
                    manifest.append([int(row["ratingKey"]), row["guid"], field, name])
        if manifest:
            (directory / "index.json").write_text(json.dumps(manifest))

    def restore(self, item):
        directory = self.folder / "backups" / str(int(item["ratingKey"]))
        index = max(directory.glob("*/index.json"), default=None)
        if not index:
            raise ValueError("No backup")
        for key, guid, field, name in json.loads(index.read_text()):
            row = self.plex.item(key)
            if row["guid"] != guid or (
                row["guid"] != item["guid"]
                and str(row.get("parentRatingKey")) != str(item["ratingKey"])
            ):
                raise ValueError("Backup mismatch")
            if (
                field not in ("thumb", "art", "squareArt", "clearLogo")
                or name != f"{int(key)}-{field}.img"
            ):
                raise ValueError("Invalid backup")
            self.plex.upload(key, field, (index.parent / name).read_bytes())

    def background(self, item, force):
        key = int(item["ratingKey"])
        if not force and (item.get("art") or locked(item, "art")):
            return False
        cache = self.folder / f"{key}-{self.match(item)}.jpg"
        if cache.exists() and not force:
            raw = cache.read_bytes()
        else:
            first = next(self.plex.rows(f"/library/metadata/{key}/allLeaves"), None)
            if not first:
                return False
            episode = self.plex.item(first["ratingKey"])
            raw = artwork.generate(
                episode, self.plex.binary, self.cfg["thumbnail_min_width"]
            )
            if not raw:
                self.report(f"No usable frame for {key}. Leaving background unset.")
                return False
        current = self.verify(key, self.match(item))
        if not force and (current.get("art") or locked(current, "art")):
            return False
        if force and current.get("art") and self.cfg["backup_before_refresh"]:
            self.backup(current)
        self.plex.upload(key, "art", raw)
        cache.write_bytes(raw)
        return True

    def run(self, action, target=None):
        server = self.plex.container("/")["machineIdentifier"]
        self.folder = (
            self.root
            / hashlib.sha256(f"{server}/{self.section}".encode()).hexdigest()[:20]
        )
        self.folder.mkdir(parents=True, exist_ok=True)
        if not self.section:
            raise ValueError("Choose a library")
        with closing(sqlite3.connect(self.folder / "history.db")) as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS shows (id INTEGER PRIMARY KEY,status TEXT,due REAL)"
            )
            known = {k: (s, d) for k, s, d in db.execute("SELECT * FROM shows")}
            now = time.time()
            active = {}
            count = errors = 0
            items = (
                [self.plex.item(target)]
                if target
                else self.plex.rows(
                    f"/library/sections/{self.section}/all", {"type": 2}
                )
            )
            for row in items:
                mid = self.match(row)
                if not mid:
                    if target:
                        raise ValueError("Not a MAL series")
                    continue
                key = int(row["ratingKey"])
                previous, due = known.get(mid, (None, None))
                if action in ("scheduled", "update", "status") and (
                    action != "scheduled" or self.cfg["automatic_updates"]
                ):
                    if (
                        action == "status"
                        or due is None
                        or (due and (due <= now or action == "update"))
                    ):
                        active.setdefault(mid, []).append(key)
                try:
                    if action == "scheduled" and (
                        not self.cfg["include_background"] or row.get("art")
                    ):
                        continue
                    if (
                        action == "scheduled"
                        and (self.folder / f"{key}-{mid}.retry").exists()
                        and (self.folder / f"{key}-{mid}.retry").stat().st_mtime
                        > now - 86400
                    ):
                        continue
                    if action in ("update", "status"):
                        continue
                    item = self.verify(key, mid)
                    if action in ("scheduled", "missing", "regenerate"):
                        changed = self.background(item, action == "regenerate")
                        if not changed and action == "scheduled":
                            (self.folder / f"{key}-{mid}.retry").touch()
                        count += int(changed)
                    elif action == "backup":
                        self.backup(item)
                        count += 1
                    elif action == "restore":
                        self.restore(item)
                        count += 1
                    elif action in ("refresh", "library"):
                        if self.cfg["backup_before_refresh"]:
                            self.backup(item)
                        self.plex.call(f"/library/metadata/{key}/refresh", "PUT")
                        count += 1
                    elif action == "recent":
                        episodes = list(
                            self.plex.rows(f"/library/metadata/{key}/allLeaves")
                        )
                        for ep in sorted(
                            episodes,
                            key=lambda x: int(x.get("addedAt", 0)),
                            reverse=True,
                        )[:3]:
                            self.plex.call(
                                f'/library/metadata/{int(ep["ratingKey"])}/refresh',
                                "PUT",
                            )
                            count += 1
                except Exception as exc:
                    errors += 1
                    self.report(
                        f"{action} failed for Plex {key} ({type(exc).__name__})"
                    )
            pending = set(active)
            for anime in self.batches(list(active)):
                mid = anime["mal_id"]
                pending.discard(mid)
                previous, due = known.get(mid, (None, None))
                try:
                    # Retire existing completed shows without touching their Plex metadata.
                    initial_finished = (
                        previous is None and mal.state(anime) == "Finished Airing"
                    )
                    for key in (
                        [] if initial_finished and action != "status" else active[mid]
                    ):
                        item = self.verify(key, mid)
                        edits = changes(
                            item, anime, self.cfg, lambda: self.p.get_all_episodes(mid)
                        )
                        if edits:
                            self.plex.call(
                                f"/library/sections/{self.section}/all",
                                "PUT",
                                {"type": 2, "id": key, **edits},
                            )
                            count += 1
                    status = mal.state(anime)
                    db.execute(
                        "INSERT OR REPLACE INTO shows VALUES (?,?,?)",
                        (mid, status, due_at(status, previous, due, self.cfg, now)),
                    )
                    db.commit()
                except Exception as exc:
                    errors += 1
                    self.report(f"Update failed for MAL {mid} ({type(exc).__name__})")
            counts = dict(
                db.execute("SELECT status,COUNT(*) FROM shows GROUP BY status")
            )
            self.report(
                f"History · {sum(counts.values())} tracked · {counts.get('Currently Airing',0)} airing"
            )
            self.report(
                f"{action} complete · {len(active)} MAL IDs checked · {count} actions · {errors+len(pending)} errors or missing IDs"
            )
