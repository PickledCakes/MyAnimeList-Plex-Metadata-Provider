"""Plex writes use the local server's ratingKey, never a provider ratingKey."""

import re
import base64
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


class PlexError(RuntimeError):
    pass


def detail(exc):
    return str(exc) if isinstance(exc, PlexError) else type(exc).__name__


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
            raise PlexError(f"Plex HTTP {r.status_code} {method} {path}")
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
        endpoint = {
            "art": "arts",
            "thumb": "posters",
            "clearLogo": "clearLogos",
            "squareArt": "squareArts",
        }[field]
        self.call(f"/library/metadata/{int(key)}/{endpoint}", "POST", body=raw)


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
    if (
        settings["include_progress"]
        or settings["include_broadcast"]
        or status == "Finished Airing"
    ) and not locked(item, "summary"):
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
    def __init__(
        self, provider, root, token, key, report, cancelled=lambda: False, progress=None
    ):
        self.p = provider
        self.cfg = provider.SETTINGS.copy()
        self.root = root
        self.plex = Plex(self.cfg["plex_port"], token)
        self.secret = key
        self.report = report
        self.cancelled = cancelled
        self.progress = progress if progress is not None else {}
        self.streak = 0

        self.stats = dict(processed=0, changed=0, skipped=0, failed=0)
        self.progress.update(self.stats)
        self.section = int(self.cfg["library_id"])

    def record(self, result):
        self.stats["processed"] += 1
        self.stats[result] += 1
        self.progress.update(self.stats)
        self.streak = self.streak + 1 if result == "failed" else 0

    def skip(self, key, mid, title, reason):
        self.report(f"Skipped Plex {key} MAL {mid} · {title} · {reason}")
        self.progress.setdefault("skips", []).append(
            f"{title} · Plex {key} · MAL {mid} · {reason}"
        )

    def stopped(self):
        if self.cancelled() or self.streak >= 5:
            self.report(
                "Maintenance cancelled"
                if self.cancelled()
                else "Stopped after five consecutive errors"
            )
            return True
        return False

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
            if self.cancelled() or self.streak >= 5:
                return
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

    def preference(self, item):
        path = self.folder / f"{int(item['ratingKey'])}-{self.match(item)}.json"
        if path.exists():
            return path, json.loads(path.read_text())
        matches = list(self.folder.glob(f"*-{self.match(item)}.json"))
        if len(matches) == 1:
            saved = json.loads(matches[0].read_text()).get("saved")
            if saved:
                return path, {"saved": saved}
        return path, {}

    def save_pref(self, path, pref):
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(pref))
        tmp.replace(path)

    def source(self, key):
        first = next(self.plex.rows(f"/library/metadata/{key}/allLeaves"), None)
        if not first:
            raise PlexError("No first episode available")
        return first["ratingKey"], self.plex.item(first["ratingKey"])

    def studio(self, key, action, seconds=None, token=None):
        self.connect()
        item = self.plex.item(key)
        mid = self.match(item)
        if not mid or str(item.get("librarySectionID")) != str(self.section):
            raise PlexError("Select a matched series in this library")
        path, pref = self.preference(item)
        preview = path.with_suffix(".preview")
        if action == "info":
            return dict(saved=pref.get("saved"), locked=locked(item, "art"))
        if action == "publish":
            if (
                not isinstance(token, list)
                or not 1 <= len(token) <= self.cfg["alternative_background_count"]
                or not all(isinstance(x, str) for x in token)
                or len(set(token)) != len(token)
            ):
                raise PlexError("Choose distinct previews")
            return self.alternatives(key, True, token)
        if action == "reset":
            pref.pop("history", None)
            for name in ("saved", "preview", "seen"):
                pref.pop(name, None)
            self.save_pref(path, pref)
            preview.unlink(missing_ok=True)
            path.with_suffix(".jpg").unlink(missing_ok=True)
            return dict(saved=None)
        ep, episode = self.source(key)
        if action == "preview":
            seen = pref.get("seen", []) + [
                v["seconds"] for v in pref.get("variants", {}).values()
            ]
            if "saved" in pref:
                seen = seen + [pref["saved"]["seconds"]]
            warnings = []
            raw, t, _ = artwork.sample(episode, seconds, seen, warnings=warnings)
            stamp = dict(
                seconds=t,
                episode=ep,
                mode="manual" if seconds is not None else "random",
            )
            digest = hashlib.sha256(raw).hexdigest()
            token = hashlib.sha256(f"{ep}:{t}:{digest}".encode()).hexdigest()
            history = pref.setdefault("history", {})
            history.pop(token, None)
            history[token] = dict(stamp=stamp, digest=digest)
            while len(history) > 60:
                del history[next(iter(history))]
            pref["seen"] = (pref.get("seen", []) + [t])[-500:]
            self.save_pref(path, pref)
            return dict(
                warnings=warnings,
                image=base64.b64encode(raw).decode(),
                token=token,
                stamp=stamp,
            )
        if action != "apply":
            raise PlexError("Invalid action")
        raw, stamp, _ = self.replay(pref, token, ep, episode)
        if item.get("art") and self.cfg["backup_before_refresh"]:
            self.backup(item)
        self.verify(key, mid)
        self.plex.upload(key, "art", raw)
        pref["saved"] = stamp
        self.save_pref(path, pref)
        path.with_suffix(".jpg").write_bytes(raw)
        preview.unlink(missing_ok=True)
        return dict(saved=pref["saved"])

    def replay(self, pref, token, ep, episode):
        entry = pref.get("history", {}).get(token) if isinstance(token, str) else None
        if not entry or entry["stamp"]["episode"] != ep:
            raise PlexError("Preview expired. Generate another frame.")
        raw, _, h = artwork.sample(episode, entry["stamp"]["seconds"])
        if hashlib.sha256(raw).hexdigest() != entry["digest"]:
            raise PlexError("Source changed. Preview again.")
        return raw, entry["stamp"], h

    def survey(self, key, keep):
        self.connect()
        report = []
        for path in self.folder.glob("*-*.json"):
            pair = re.fullmatch(r"(\d+)-(\d+)", path.stem)
            if not pair or (key and int(pair[1]) != key):
                continue
            k, mid = map(int, pair.groups())
            variants = json.loads(path.read_text()).get("variants", {})
            if not variants:
                continue
            try:
                item = self.verify(k, mid)
                c = self.plex.container(f"/library/metadata/{k}/arts")
                rows = c.get("Metadata") or c.get("Photo") or []
                selected = [
                    v["ratingKey"]
                    for v in rows
                    if str(v.get("selected")).lower() in ("1", "true")
                ]
                if len(selected) != 1:
                    raise PlexError("Unclear selection")
                ids = {r.get("ratingKey") for r in rows}
                old = [
                    v["seconds"]
                    for name, v in variants.items()
                    if name in ids and name != selected[0]
                ]
                report.append(
                    dict(
                        title=item.get("title", str(k)),
                        count=len(old),
                        eligible=old[: max(0, len(old) - keep)],
                    )
                )
            except Exception:
                report.append(dict(title=f"Plex {k} · unavailable", eligible=[]))
        return dict(rows=report)

    def alternatives(self, key, allow_locked=False, tokens=None):
        item = self.plex.item(key)
        mid = self.match(item)
        if not mid:
            raise PlexError("Not a matched series")
        item = self.verify(key, mid)
        if locked(item, "art") and not allow_locked:
            raise PlexError(
                "Background locked. Reload the panel and confirm Add alternatives in Plex."
            )
        path, pref = self.preference(item)
        endpoint = f"/library/metadata/{key}/arts"

        def choices():
            c = self.plex.container(endpoint)
            return {
                r["ratingKey"]: r
                for r in (c.get("Metadata") or c.get("Photo") or [])
                if r.get("ratingKey")
            }

        before = choices()
        selected = next(
            (
                k
                for k, v in before.items()
                if str(v.get("selected")).lower() in ("1", "true")
            ),
            None,
        )
        if not selected:
            raise PlexError("Choose a background in Plex first so it can be restored")
        ep, episode = self.source(key)
        count = self.cfg["alternative_background_count"]
        if type(count) != int or not 3 <= count <= 5:
            raise PlexError("Choose 3–5 images")
        variants = pref.setdefault("variants", {})
        limit = self.cfg["maximum_alternatives"]
        if type(limit) != int or not 1 <= limit <= 100:
            raise PlexError("Invalid alternative limit")
        old = [v for k, v in variants.items() if k in before and k != selected]
        slots = limit - len(old)
        if tokens and len(tokens) > slots:
            raise PlexError(
                f"Only {max(0,slots)} slots left. Deselect frames or raise the limit."
            )
        count = len(tokens) if tokens else min(count - len(old), slots)
        if count <= 0:
            self.report(
                "Alternative set full. Use preview controls or raise the limit."
            )
            self.record("skipped")
            return dict(added=0)
        candidates = []
        for i in range(count):
            if self.cancelled():
                return
            if tokens:
                raw, stamp, h = self.replay(pref, tokens[i], ep, episode)
                t = stamp["seconds"]
            else:
                raw, t, h = artwork.sample(
                    episode,
                    None,
                    [v["seconds"] for v in variants.values()]
                    + [v[1] for v in candidates]
                    + pref.get("seen", [])
                    + [pref.get("saved", {}).get("seconds", -99)],
                    [v["hash"] for v in variants.values()] + [v[2] for v in candidates],
                    (0.18 + 0.66 * i / count, 0.18 + 0.66 * (i + 1) / count),
                )
            if any(v["seconds"] == t for v in variants.values()) or any(
                v[1] == t or v[0] == raw for v in candidates
            ):
                raise PlexError("Duplicate alternative. Replace that candidate.")
            candidates.append((raw, t, h))
        created = 0
        try:
            for raw, t, h in candidates:
                if self.cancelled():
                    break
                if (
                    locked(self.verify(key, mid), "art")
                    and not allow_locked
                    and not created
                ):
                    raise PlexError("Background lock changed. Retry with confirmation.")
                self.plex.upload(key, "art", raw)
                after = choices()
                added = after.keys() - before.keys()
                if len(added) != 1:
                    raise PlexError(
                        "Cannot identify new artwork. Check Plex before retrying."
                    )
                variants[added.pop()] = dict(seconds=t, hash=h, episode=ep)
                self.save_pref(path, pref)
                before = after
                created += 1
        finally:
            if str(choices().get(selected, {}).get("selected")).lower() not in (
                "1",
                "true",
            ):
                self.plex.call(endpoint[:-1], "PUT", {"url": selected})
                if str(choices().get(selected, {}).get("selected")).lower() not in (
                    "1",
                    "true",
                ):
                    raise PlexError("Check your original background selection in Plex")
        if locked(item, "art") and not locked(self.verify(key, mid), "art"):
            raise PlexError("Plex changed the background lock. Check Edit in Plex.")
        self.record("changed" if created else "skipped")
        self.report(f"Plex {key} · {created} alternatives added")

        return dict(added=created)

    def background(self, item, force, bulk=False):
        key = int(item["ratingKey"])
        if not force and (item.get("art") or locked(item, "art")):
            return False
        cache = self.folder / f"{key}-{self.match(item)}.jpg"
        path, pref = self.preference(item)
        stamp = {}
        self.reason = "Existing or locked artwork"
        if bulk and pref.get("variants") and item.get("art"):
            self.reason = "Preserved Plex alternative selection"
            return False
        if pref.get("saved"):
            ep, episode = self.source(key)
            stamp = dict(pref["saved"], episode=ep)
            try:
                raw, _, _ = artwork.sample(episode, stamp["seconds"])
            except ValueError:
                self.reason = "Saved frame unavailable or outside episode"
                return False
        elif cache.exists() and not force:
            raw = cache.read_bytes()
        else:
            first = next(self.plex.rows(f"/library/metadata/{key}/allLeaves"), None)
            if not first:
                self.reason = "No first episode"
                return False
            self.report(f"First episode for Plex {key}: {first['ratingKey']}")
            episode = self.plex.item(first["ratingKey"])
            raw = artwork.generate(
                episode,
                self.plex.binary,
                self.cfg["thumbnail_min_width"],
                self.report,
                stamp,
            )
            if stamp:
                stamp["episode"] = first["ratingKey"]
            if not raw:
                self.reason = "No usable frame or thumbnail"
                self.report(f"No usable frame for {key}. Keeping existing artwork.")
                return False
        current = self.verify(key, self.match(item))
        if bulk and locked(current, "art"):
            return False
        if not force and (current.get("art") or locked(current, "art")):
            return False
        if force and current.get("art") and self.cfg["backup_before_refresh"]:
            self.backup(current)
        if self.cancelled():
            return False
        self.report(f"Uploading background for Plex {key}")
        self.plex.upload(key, "art", raw)
        if stamp:
            pref["saved"] = stamp
            self.save_pref(path, pref)
        cache.write_bytes(raw)
        return True

    def bulk(self, db, action, items, known):
        """Resume a partially completed pass for this server, library and settings."""
        art = action == "backdrops"
        options = (
            ("thumbnail_min_width", "backup_before_refresh")
            if art
            else (
                "include_airing_status",
                "include_progress",
                "completed_episode_display",
                "include_broadcast",
                "broadcast_timezone",
            )
        )
        signature = json.dumps([self.cfg.get(k) for k in options])
        db.execute(
            "CREATE TABLE IF NOT EXISTS checkpoints (job TEXT, options TEXT, plex INTEGER, mal INTEGER, PRIMARY KEY(job,plex))"
        )
        db.execute(
            "DELETE FROM checkpoints WHERE job=? AND options!=?", (action, signature)
        )
        db.commit()
        done = set(
            db.execute("SELECT plex,mal FROM checkpoints WHERE job=?", (action,))
        )
        queue = {}
        for row in items:
            if self.stopped():
                return
            mid = self.match(row)
            if mid:
                queue[int(row["ratingKey"]), mid] = row.get("title", "")
        pending = [pair for pair in queue if pair not in done]
        resumed = len(queue) - len(pending)
        self.progress.update(total=len(queue), resumed=resumed, remaining=len(pending))
        self.report(f"{action} · {len(queue)} matched · {resumed} previously processed")
        start = time.monotonic()
        for offset in range(0, len(pending), 25):
            if self.stopped():
                return
            group = pending[offset : offset + 25]
            results = {}
            if not art:
                ids = list(dict.fromkeys(mid for _, mid in group))
                for mid in ids:
                    if (
                        known.get(mid) == ("Finished Airing", 0)
                        and self.cfg.get("completed_episode_display") == "hidden"
                    ):
                        results[mid] = {"mal_id": mid, "status": "Finished Airing"}
                for anime in self.batches([mid for mid in ids if mid not in results]):
                    results[anime["mal_id"]] = anime
            for key, mid in group:
                if self.stopped():
                    return
                try:
                    item = self.verify(key, mid)
                    if art:
                        self.reason = "Locked background"
                        changed = not locked(item, "art") and self.background(
                            item, True, bulk=True
                        )
                        if self.cancelled() and not changed:
                            self.stopped()
                            return
                    else:
                        anime = results.get(mid)
                        if not anime or mal.state(anime) == "Unknown":
                            raise PlexError("Missing MAL status")
                        edits = changes(
                            item, anime, self.cfg, lambda: self.p.get_all_episodes(mid)
                        )
                        if edits:
                            self.plex.call(
                                f"/library/sections/{self.section}/all",
                                "PUT",
                                {"type": 2, "id": key, **edits},
                            )
                        changed = bool(edits)
                        status = mal.state(anime)
                        due = due_at(
                            status, *known.get(mid, (None, None)), self.cfg, time.time()
                        )
                        db.execute(
                            "INSERT OR REPLACE INTO shows VALUES (?,?,?)",
                            (mid, status, due),
                        )
                    db.execute(
                        "INSERT OR REPLACE INTO checkpoints VALUES (?,?,?,?)",
                        (action, signature, key, mid),
                    )
                    db.commit()
                    if not changed:
                        self.skip(
                            key,
                            mid,
                            queue[key, mid],
                            self.reason if art else "Up to date or fields locked",
                        )
                    self.record("changed" if changed else "skipped")
                except Exception as exc:
                    db.rollback()
                    self.record("failed")
                    self.report(
                        f"{action} failed for {queue[key,mid]} Plex {key} MAL {mid} ({detail(exc)})"
                    )
                n = self.stats["processed"]
                left = len(pending) - n
                self.progress.update(
                    remaining=left,
                    percent=100 * (resumed + n) // len(queue),
                    eta_seconds=round((time.monotonic() - start) * left / n),
                )
        if self.stats["failed"]:
            self.report("Run the same action again to retry failed series.")
        else:
            db.execute("DELETE FROM checkpoints WHERE job=?", (action,))
            db.commit()
        self.report(
            f"{action} complete · {self.stats['changed']} changed · {self.stats['skipped']} skipped · {self.stats['failed']} failed"
        )

    def connect(self):
        server = self.plex.container("/")["machineIdentifier"]
        self.folder = (
            self.root
            / hashlib.sha256(f"{server}/{self.section}".encode()).hexdigest()[:20]
        )
        self.folder.mkdir(parents=True, exist_ok=True)
        if not self.section:
            raise ValueError("Choose a library")

    def run(self, action, target=None):
        self.connect()
        if action in ("alternatives", "locked_choices"):
            return self.alternatives(target, action == "locked_choices")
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
            if action in ("backfill", "backdrops"):
                return self.bulk(db, action, items, known)
            titles = {}
            for row in items:
                if self.stopped():
                    return
                mid = self.match(row)
                if not mid:
                    if target:
                        raise ValueError("Not a MAL series")
                    continue
                key = int(row["ratingKey"])
                titles[key] = row.get("title", "")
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
                    before = count
                    item = self.verify(key, mid)
                    if action in ("scheduled", "missing", "regenerate"):
                        self.reason = "Existing or locked artwork"
                        changed = self.background(item, action == "regenerate")
                        if not changed:
                            self.skip(key, mid, titles[key], self.reason)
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
                    self.record("changed" if count > before else "skipped")
                except Exception as exc:
                    self.record("failed")
                    errors += 1
                    self.report(
                        f"{action} failed for {titles[key]} Plex {key} ({detail(exc)})"
                    )
            if self.stopped():
                return
            pending = set(active)
            for anime in self.batches(list(active)):
                if self.stopped():
                    return
                before = count
                mid = anime["mal_id"]
                key = active[mid][0]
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
                        if self.cancelled():
                            return self.stopped()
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
                    self.record("changed" if count > before else "skipped")
                except Exception as exc:
                    self.record("failed")
                    errors += 1
                    self.report(
                        f"Update failed for {titles[key]} Plex {key} MAL {mid} ({detail(exc)})"
                    )
            if self.stopped():
                return
            for mid in pending:
                self.record("failed")
            counts = dict(
                db.execute("SELECT status,COUNT(*) FROM shows GROUP BY status")
            )
            self.report(
                f"History · {sum(counts.values())} tracked · {counts.get('Currently Airing',0)} airing"
            )
            self.report(
                f"{action} complete · {len(active)} MAL IDs checked · {count} actions · {errors+len(pending)} errors or missing IDs"
            )
