import io
import json
import tempfile
import unittest
import subprocess
from pathlib import Path
from unittest.mock import patch, Mock
from datetime import datetime, timezone
from PIL import Image
from imageio_ffmpeg import get_ffmpeg_exe
import app
import artwork
import metadata as mal
import sync

anime = dict(
    mal_id=42, title="Example", status="Currently Airing", episodes=12, year=2026
)
episodes = [
    dict(mal_id=i, aired="2025-01-01" if i <= 10 else "2099-01-01")
    for i in range(1, 13)
]
show = dict(
    ratingKey="5",
    guid=app.guid_for("mal-show-42"),
    librarySectionID="2",
    summary="Plot",
    Genre=[dict(tag="Drama")],
)
cfg = {**app.DEFAULTS, "library_id": 2, "automatic_updates": True}


class Provider(unittest.TestCase):
    def setUp(self):
        app.CACHE.clear()
        self.client = app.app.test_client()
        previous = app.SETTINGS
        app.apply_settings(cfg.copy())
        self.addCleanup(app.apply_settings, previous)

    def test_completed_display(self):
        finished = dict(anime, status="Finished Airing")
        item = dict(
            show, summary="[MAL · 12/12 episodes aired]\n\nPlot", thumb="/custom"
        )
        edits = sync.changes(item, finished, cfg, None)
        self.assertEqual(
            edits, {"summary.value": "Plot", "genre[0].tag.tag": "Finished Airing"}
        )
        count = dict(cfg, completed_episode_display="episode_count")
        self.assertEqual(
            sync.changes(item, finished, count, None)["summary.value"],
            "[MAL · 12 episodes]\n\nPlot",
        )
        self.assertEqual(
            mal.progress(dict(finished, episodes=1), count, None), "1 episode"
        )
        self.assertEqual(
            mal.progress(anime, count, lambda: episodes), "10/12 episodes aired"
        )
        self.assertFalse(
            sync.changes(
                dict(
                    item, Field=[dict(name=k, locked=1) for k in ("genre", "summary")]
                ),
                finished,
                cfg,
                None,
            )
        )

    def test_bulk_resume(self):
        with tempfile.TemporaryDirectory() as folder:
            rows = [
                dict(
                    show,
                    ratingKey=str(i),
                    guid=app.guid_for(f"mal-show-{i}"),
                    summary="[MAL · 11/11 episodes aired]\n\nPlot",
                )
                for i in range(1, 28)
            ]
            plex = Mock()
            plex.container.return_value = {"machineIdentifier": "server"}
            plex.rows.return_value = rows
            plex.item.side_effect = lambda k: rows[k - 1]

            def worker():
                w = sync.Manager(app, Path(folder), "token", "", Mock())
                w.plex = plex
                w.batches = lambda ids: [
                    dict(anime, mal_id=i, status="Finished Airing") for i in ids
                ]
                return w

            w = worker()
            w.cancelled = lambda: w.stats["processed"] >= 3
            w.run("backfill")
            self.assertEqual(plex.call.call_count, 3)
            w = worker()
            w.run("backfill")
            self.assertEqual(plex.call.call_count, 27)
            self.assertEqual(w.progress["resumed"], 3)
            self.assertEqual(w.progress["percent"], 100)
            self.assertEqual(plex.call.call_args.args[2]["summary.value"], "Plot")
            plex.upload.assert_not_called()
            w = worker()
            w.batches = Mock(return_value=[])
            w.run("backfill")
            self.assertTrue(all(c.args[0] == [] for c in w.batches.call_args_list))
            self.assertEqual(w.stats["changed"], 27)

    def test_bulk_background(self):
        with tempfile.TemporaryDirectory() as folder:
            w = sync.Manager(app, Path(folder), "token", "", Mock())
            plex = w.plex = Mock()
            plex.container.return_value = {"machineIdentifier": "server"}
            a = dict(show, art="/old", thumb="/custom")
            b = dict(a, ratingKey="6", Field=[dict(name="art", locked=True)])
            plex.item.side_effect = lambda k: {5: a, 6: b, 7: {}}[k]
            plex.rows.side_effect = lambda path, *args: iter(
                [a, b] if "sections" in path else [{"ratingKey": 7}]
            )
            w.backup = Mock()
            with patch("artwork.generate", return_value=b"image"):
                w.run("backdrops")
            plex.upload.assert_called_once_with(5, "art", b"image")
            self.assertEqual(w.stats["skipped"], 1)
            self.assertIn("Locked background", w.progress["skips"][0])
            self.assertEqual(w.stats["changed"], 1)

    def test_bulk_confirmation(self):
        for job in ("backfill", "backdrops"):
            response = self.client.post(
                "/admin/run",
                headers={"X-Panel-Key": app.panel.password},
                json={"job": job},
            )
            self.assertEqual(response.status_code, 400)

    def test_queue_order(self):
        import threading

        panel = app.panel
        gate = threading.Event()
        calls = []

        def execute(job, target):
            calls.append((job, target))
            gate.wait(3)

        def post(action, **data):
            return self.client.post(
                "/admin/" + action, json=data, headers={"X-Panel-Key": panel.password}
            )

        with patch.object(panel, "execute", side_effect=execute):
            try:
                self.assertEqual(
                    post("run", job="backfill", confirm="backfill").json["position"], 0
                )
                self.assertEqual(
                    post("run", job="backdrops", confirm="backdrops").json["position"],
                    1,
                )
                self.assertEqual(
                    post("run", job="status", target=5).json["position"], 2
                )
                self.assertEqual(
                    post("run", job="backdrops", confirm="backdrops").status_code, 409
                )
                self.assertIsNone(panel.launch("scheduled", {}))
                state = post("state").json
                self.assertEqual(state["running"], "backfill")
                self.assertEqual(
                    [t["job"] for t in state["queue"]], ["backdrops", "status"]
                )
                self.assertEqual(
                    post("remove", id=state["queue"][1]["id"]).status_code, 200
                )
                self.assertEqual(post("save", settings={}).status_code, 409)
                self.assertFalse(panel.cancel.is_set())
            finally:
                gate.set()
                self.assertTrue(panel.lock.acquire(timeout=3))
                panel.lock.release()
            self.assertEqual(calls, [("backfill", None), ("backdrops", None)])
            self.assertFalse(post("state").json["running"])

    def test_queue_stop(self):
        panel = app.panel
        for all_jobs in (True, False):
            calls = []

            def execute(job, target):
                calls.append((job, target, panel.cancel.is_set()))
                if job == "update":
                    panel.cancel.wait(3)

            with patch.object(panel, "execute", side_effect=execute):
                self.assertEqual(panel.launch("update"), 0)
                self.assertEqual(panel.launch("status", 55), 1)
                response = self.client.post(
                    "/admin/cancel",
                    headers={"X-Panel-Key": panel.password},
                    json={"all": all_jobs, "id": panel.active["id"]},
                )
                self.assertEqual(response.status_code, 200)
                self.assertTrue(panel.lock.acquire(timeout=4))
                panel.lock.release()
                self.assertEqual(len(calls), 1 if all_jobs else 2)
                if not all_jobs:
                    self.assertEqual(calls[-1], ("status", 55, False))

    def test_progress(self):
        self.assertEqual(
            mal.progress(anime, cfg, lambda: episodes), "10/12 episodes aired"
        )
        self.assertIn(
            "TBA", mal.progress(dict(anime, episodes=None), cfg, lambda: episodes)
        )
        self.assertIsNone(mal.aired_count(episodes[1:]))
        self.assertIsNone(mal.aired_count([{"mal_id": 1, "aired": None}]))
        self.assertEqual(
            mal.summary(mal.summary("Plot", "a"), "b"), "[MAL · b]\n\nPlot"
        )

    def test_broadcast(self):
        self.assertIn(
            "Friday 22:30",
            mal.broadcast(
                {
                    "broadcast": dict(
                        day="Saturdays", time="00:30", timezone="Asia/Tokyo"
                    )
                },
                "Asia/Bangkok",
            ),
        )

    def test_change_scope(self):
        edits = sync.changes(show, anime, cfg, lambda: episodes)
        self.assertEqual(set(edits), {"summary.value", "genre[0].tag.tag"})
        self.assertEqual(edits["summary.value"], "[MAL · 10/12 episodes aired]\n\nPlot")
        locked = dict(
            show, Field=[dict(name=k, locked=True) for k in ["summary", "genre"]]
        )
        self.assertFalse(sync.changes(locked, anime, cfg, lambda: episodes))
        item = dict(
            show,
            Genre=[{"tag": "Drama"}, {"tag": "Currently Airing"}],
            summary=edits["summary.value"],
        )
        self.assertFalse(sync.changes(item, anime, cfg, lambda: episodes))
        self.assertEqual(
            sync.changes(item, dict(anime, status="Finished Airing"), cfg, lambda: [])[
                "genre[].tag.tag-"
            ],
            "Currently Airing",
        )

    def test_episode(self):
        app.apply_settings(dict(cfg, include_episode_synopses=False, mark_filler=True))
        result = app.episode_metadata(
            anime,
            dict(
                mal_id=3,
                synopsis="spoiler",
                score=4.6,
                duration=24,
                filler=True,
                images={"jpg": {"image_url": "https://example.org/a"}},
            ),
            2,
        )
        self.assertEqual(result["summary"], "")
        self.assertEqual(result["Image"][0]["type"], "snapshot")
        self.assertEqual(result["Rating"][0]["value"], 9.2)
        self.assertEqual(result["duration"], 1440000)
        self.assertEqual(result["parentIndex"], 2)
        self.assertTrue(result["title"].startswith("[Filler]"))
        self.assertEqual(mal.runtime("1 hr 30 min 5 sec"), 5405000)
        self.assertIsNone(app.aired_date({}))

    def test_lookup(self):
        with patch.object(
            app, "fetch", side_effect=[{"data": anime}, {"data": episodes[1]}]
        ) as fetch:
            for _ in range(2):
                result = self.client.get("/tv/library/metadata/mal-episode-42-1-2")
                self.assertEqual(result.status_code, 200)
            self.assertEqual(fetch.call_count, 2)
            self.assertEqual(fetch.call_args.args[0], "/anime/42/episodes/2")

    def test_pagination(self):
        with patch.object(
            app,
            "fetch",
            side_effect=[
                {"data": episodes, "pagination": {"has_next_page": True}},
                {"data": [{"mal_id": 101}]},
            ],
        ) as fetch:
            self.assertEqual(len(app.get_all_episodes(42)), 13)
            self.assertEqual(app.single_episode(42, 101)["mal_id"], 101)
            self.assertEqual(fetch.call_count, 2)

    def test_error(self):
        with patch.object(
            app,
            "fetch",
            side_effect=[app.ProviderError("Tenrai request failed"), {"data": anime}],
        ):
            self.assertEqual(
                self.client.get("/tv/library/metadata/mal-show-42").status_code, 503
            )
            self.assertEqual(app.get_anime(42), anime)

    def test_match(self):
        with patch.object(
            app,
            "fetch",
            return_value={"data": [dict(anime, year=1999, mal_id=7), anime]},
        ):
            result = self.client.post(
                "/tv/library/metadata/matches",
                json=dict(type=2, title="Example", year=2026),
            )
            self.assertEqual(
                result.json["MediaContainer"]["Metadata"][0]["ratingKey"], "mal-show-42"
            )
        self.assertEqual(app.mal_id_from_text("[mal-42]"), 42)

    def test_admin(self):
        self.assertEqual(
            self.client.get(
                "/admin", environ_base={"REMOTE_ADDR": "192.0.2.1"}
            ).status_code,
            403,
        )
        self.assertEqual(self.client.post("/admin/state", json={}).status_code, 401)
        headers = {"X-Panel-Key": app.panel.password}
        self.assertEqual(
            self.client.post(
                "/admin/save", headers=headers, json={"settings": {"airing_hours": 0}}
            ).status_code,
            400,
        )
        self.assertEqual(
            self.client.post(
                "/admin/run", headers=headers, json={"job": "library"}
            ).status_code,
            400,
        )
        result = self.client.post("/admin/state", headers=headers, json={})
        self.assertIsInstance(result.json["credentials"]["plex_token"], bool)
        self.assertEqual(
            self.client.get("/tv").json["MediaProvider"]["version"], "1.8.7"
        )

    def test_scheduler(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(
            app, "fetch", return_value={"data": dict(anime, status="Finished Airing")}
        ) as fetch:
            worker = sync.Manager(app, Path(folder), "fake", "", print)
            plex = worker.plex = Mock()
            plex.container.return_value = {"machineIdentifier": "server"}
            plex.rows.return_value = [show, dict(show, guid="other://show/10")]
            plex.item.return_value = show
            worker.run("scheduled")
            worker.run("scheduled")
            self.assertEqual(fetch.call_count, 1)
            plex.call.assert_not_called()
            plex.item.assert_not_called()
            worker.run("status", 5)
            self.assertEqual(plex.call.call_count, 1)
            self.assertEqual(plex.call.call_args.args[0], "/library/sections/2/all")
            plex.upload.assert_not_called()
            self.assertEqual(
                sync.due_at("Finished Airing", "Currently Airing", 0, cfg, 10), 604810
            )
            self.assertEqual(
                sync.due_at("Finished Airing", "Finished Airing", 10, cfg, 11), 0
            )

    def test_transition(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(
            app,
            "fetch",
            side_effect=[
                {"data": anime},
                {"data": dict(anime, status="Finished Airing")},
                {"data": dict(anime, status="Finished Airing")},
            ],
        ) as fetch, patch.object(app, "get_all_episodes", return_value=episodes):
            worker = sync.Manager(app, Path(folder), "fake", "", print)
            plex = worker.plex = Mock()
            plex.container.return_value = {"machineIdentifier": "server"}
            plex.rows.return_value = [show]
            plex.item.return_value = show
            for when in [1, 3600, 86402, 86403, 86402 + 604801, 9999999]:
                with patch("sync.time.time", return_value=when):
                    worker.run("scheduled")
            self.assertEqual(fetch.call_count, 3)
            self.assertEqual(plex.call.call_count, 3)
            self.assertTrue(
                all(
                    c.args[0] == "/library/sections/2/all"
                    for c in plex.call.call_args_list
                )
            )
            plex.upload.assert_not_called()

    def test_batches(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(
            app,
            "fetch",
            side_effect=[
                {
                    "data": dict(mal_id=1),
                    "included": [dict(mal_id=i) for i in range(2, 26)],
                },
                {"data": dict(mal_id=26)},
            ],
        ) as fetch:
            worker = sync.Manager(app, Path(folder), "fake", "", print)
            self.assertEqual(len(list(worker.batches(list(range(1, 27))))), 26)
            self.assertEqual(fetch.call_count, 2)
            self.assertEqual(len(fetch.call_args_list[0].args[1]["ids"].split(",")), 24)

    def test_backup_restore(self):
        with tempfile.TemporaryDirectory() as folder:
            worker = sync.Manager(app, Path(folder), "fake", "", print)
            worker.folder = Path(folder)
            plex = worker.plex = Mock()
            plex.rows.return_value = []
            raw = io.BytesIO()
            Image.new("RGB", (16, 16), "red").save(raw, "PNG")
            plex.binary.return_value = raw.getvalue()
            plex.item.return_value = show
            worker.backup(dict(show, thumb="/library/metadata/5/thumb/1"))
            worker.restore(show)
            plex.upload.assert_called_once_with(5, "thumb", raw.getvalue())

    def test_disabled_studio(self):
        for action, data in [
            ("frame", dict(mode="info", target=5)),
            ("run", dict(job="alternatives", target=5, confirm="alternatives")),
        ]:
            self.assertEqual(
                self.client.post(
                    "/admin/" + action,
                    json=data,
                    headers={"X-Panel-Key": app.panel.password},
                ).status_code,
                403,
            )

    def test_dark_preview(self):
        buf = io.BytesIO()
        Image.new("RGB", (640, 360), "black").save(buf, "PNG")
        self.assertIsNone(artwork.prepare(buf.getvalue()))
        warnings = []
        self.assertTrue(artwork.prepare(buf.getvalue(), warnings=warnings))
        self.assertIn("Very dark", warnings)

    def test_alternative_selection(self):
        with tempfile.TemporaryDirectory() as folder:
            w = sync.Manager(app, Path(folder), "fake", "", Mock())
            w.folder = Path(folder)
            p = w.plex = Mock()
            p.item.return_value = dict(show, Field=[dict(name="art", locked=True)])
            with self.assertRaises(sync.PlexError):
                w.alternatives(5)
            p.upload.assert_not_called()
            w.source = Mock(return_value=(9, {}))
            choices = [dict(ratingKey="old", selected=True)]
            p.container.side_effect = lambda path: dict(Metadata=choices)

            def upload(*args):
                choices[-1]["selected"] = False
                choices.append(dict(ratingKey=str(len(choices)), selected=True))

            p.upload.side_effect = upload

            def restore(path, method, params):
                for x in choices:
                    x["selected"] = x["ratingKey"] == params["url"]

            p.call.side_effect = restore
            with patch(
                "artwork.sample", side_effect=[(bytes([i]), i, i) for i in range(3)]
            ):
                w.alternatives(5, True)
                w.alternatives(5, True)
            self.assertTrue(choices[0]["selected"])
            self.assertEqual(p.upload.call_count, 3)
            p.call.assert_called_once_with(
                "/library/metadata/5/art", "PUT", {"url": "old"}
            )

    def test_limit_and_survey(self):
        with tempfile.TemporaryDirectory() as folder:
            w = sync.Manager(app, Path(folder), "fake", "", Mock())
            p = w.plex = Mock()
            p.item.return_value = show
            rows = [
                dict(ratingKey=k, selected=k == "pick")
                for k in ("old", "new", "pick", "custom")
            ]
            p.container.side_effect = lambda path: dict(
                machineIdentifier="demo", Metadata=rows
            )
            w.connect()
            path, _ = w.preference(show)
            w.save_pref(
                path,
                dict(
                    variants={
                        k: dict(seconds=i) for i, k in enumerate(("old", "new", "pick"))
                    }
                ),
            )
            for key in (None, 5):
                self.assertEqual(w.survey(key, 1)["rows"][0]["eligible"], [0])
                self.assertEqual(w.survey(key, 0)["rows"][0]["eligible"], [0, 1])
            w.source = Mock(return_value=(9, {}))
            w.cfg["maximum_alternatives"] = 2
            with self.assertRaisesRegex(sync.PlexError, "slots left"):
                w.alternatives(5, True, ["abc"])
            p.call.assert_not_called()
            p.upload.assert_not_called()
            w.cfg["maximum_alternatives"] = 3
            w.replay = Mock(return_value=(b"new", dict(seconds=15), 42))
            p.upload.side_effect = lambda *a: rows.append(
                dict(ratingKey="added", selected=False)
            )
            self.assertEqual(w.alternatives(5, True, ["abc"])["added"], 1)
            self.assertEqual(w.survey(5, 0)["rows"][0]["eligible"], [0, 1, 15])

    def test_manual_frame(self):
        with tempfile.TemporaryDirectory() as folder:
            movie = Path(folder) / "sample video.mp4"
            subprocess.run(
                [
                    get_ffmpeg_exe(),
                    "-v",
                    "error",
                    "-f",
                    "lavfi",
                    "-i",
                    "testsrc2=size=640x360:rate=3",
                    "-t",
                    "4",
                    "-c:v",
                    "mpeg4",
                    str(movie),
                ],
                check=True,
            )
            w = sync.Manager(app, Path(folder), "fake", "", Mock())
            p = w.plex = Mock()
            p.container.return_value = dict(machineIdentifier="demo")
            p.rows.side_effect = lambda path: iter([dict(ratingKey=9)])
            p.item.side_effect = lambda k: (
                show
                if k == 5
                else dict(Media=[dict(Part=[dict(file=str(movie), duration=4000)])])
            )
            with self.assertRaises(ValueError):
                w.studio(5, "preview", 4)
            result = w.studio(5, "preview", 2)
            w.studio(5, "preview", 1)
            with self.assertRaises(sync.PlexError):
                w.studio(5, "apply", token="stale")
            p.upload.assert_not_called()
            p.upload.side_effect = RuntimeError()
            with self.assertRaises(RuntimeError):
                w.studio(5, "apply", token=result["token"])
            self.assertIsNone(w.studio(5, "info")["saved"])
            p.upload.side_effect = None
            w.studio(5, "apply", token=result["token"])
            self.assertEqual(w.studio(5, "info")["saved"]["seconds"], 2)
            original = p.upload.call_args
            w.background(show, True, True)
            self.assertEqual(p.upload.call_args, original)
            w.studio(5, "reset")
            self.assertIsNone(w.studio(5, "info")["saved"])

    def test_background(self):
        with tempfile.TemporaryDirectory() as folder:
            movie = Path(folder) / "episode.mp4"
            subprocess.run(
                [
                    get_ffmpeg_exe(),
                    "-v",
                    "error",
                    "-f",
                    "lavfi",
                    "-i",
                    "testsrc2=size=1280x720:rate=2",
                    "-t",
                    "3",
                    "-c:v",
                    "mpeg4",
                    str(movie),
                ],
                check=True,
            )
            worker = sync.Manager(app, Path(folder), "fake", "", print)
            worker.folder = Path(folder)
            plex = worker.plex = Mock()
            plex.rows.return_value = iter([dict(ratingKey=8), dict(ratingKey=9)])
            plex.item.side_effect = [
                dict(Media=[dict(Part=[dict(file=str(movie), duration=3000)])]),
                show,
            ]
            self.assertTrue(worker.background(show, False))
            self.assertEqual(plex.item.call_args_list[0].args, (8,))
            key, field, raw = plex.upload.call_args.args
            self.assertEqual((key, field), (5, "art"))
            self.assertEqual(Image.open(io.BytesIO(raw)).size, (1280, 720))
            self.assertFalse(worker.background(dict(show, art="/existing"), False))
            self.assertFalse(
                worker.background(dict(show, Field=[dict(name="art", locked=1)]), False)
            )
            self.assertIsNone(
                artwork.generate({"thumb": "/thumb"}, lambda _: raw, 1920)
            )


if __name__ == "__main__":
    unittest.main()
