from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch, Mock, call
import updater
import sync


class Updates(TestCase):
    def test_upgrade_and_recovery(self):
        for fail in (True, False):
            with self.subTest(fail=fail), TemporaryDirectory() as temp:
                root = Path(temp)
                stage = root / "stage"
                stage.mkdir()
                for name in ("settings.json", "config.json", "app.py"):
                    (root / name).write_text("original")
                for name in updater.FILES:
                    (stage / name).write_text("new")
                with patch.object(updater, "ROOT", root), patch.object(
                    updater, "switch"
                ) as switch:
                    if fail:
                        switch.side_effect = [None, RuntimeError(), None, None]
                        with self.assertRaises(RuntimeError):
                            updater.install(stage, "1.8.4", "1.8.5")
                        self.assertEqual(switch.call_args, call(True, "1.8.4"))
                    else:
                        updater.install(stage, "1.8.4", "1.8.5")
                        self.assertEqual(switch.call_args, call(True, "1.8.5"))
                self.assertEqual(
                    (root / "app.py").read_text(), "original" if fail else "new"
                )
                self.assertEqual((root / "panel.html").exists(), not fail)
                for name in ("settings.json", "config.json"):
                    self.assertEqual((root / name).read_text(), "original")

    def test_staging(self):
        source = updater.ROOT

        def download(url):
            return (source / url.split("/")[-1]).read_bytes()

        with TemporaryDirectory() as temp, patch.object(
            updater, "get", side_effect=download
        ):
            updater.stage("test/", Path(temp))
            self.assertEqual(
                updater.version((Path(temp) / "app.py").read_bytes()), "1.8.5"
            )
        with patch.object(updater, "get", return_value=b"changed"):
            with self.assertRaises(RuntimeError):
                updater.stage("test/", None)

    def test_plex_endpoint(self):
        plex = sync.Plex(32400, "private")
        plex.client.request = Mock(return_value=Mock(status_code=404))
        with self.assertRaises(sync.PlexError) as err:
            plex.upload(43875, "art", b"jpeg")
        self.assertEqual(
            str(err.exception), "Plex HTTP 404 POST /library/metadata/43875/arts"
        )

    def test_stop(self):
        worker = sync.Manager(
            Mock(SETTINGS=dict(plex_port=32400, library_id=1)),
            None,
            "private",
            "",
            Mock(),
        )
        for i in range(5):
            self.assertFalse(worker.stopped())
            worker.record("failed")
        self.assertTrue(worker.stopped())
        worker.record("changed")
        self.assertFalse(worker.stopped())
        worker.cancelled = lambda: True
        self.assertTrue(worker.stopped())
