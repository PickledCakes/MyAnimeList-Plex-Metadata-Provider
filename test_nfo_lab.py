from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
from tempfile import TemporaryDirectory
import xml.etree.ElementTree as ET
import nfo_lab as lab


class Lab(TestCase):
    def setUp(self):
        d = TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.root = Path(d.name)
        p = patch.object(lab, "ROOT", self.root)
        p.start()
        self.addCleanup(p.stop)

    def test_fixture_and_direct(self):
        c = lab.app.test_client()
        for run in ("A", "B"):
            lab.generate(run)
            self.assertEqual(len(list(self.root.rglob("*.mp4"))), 6)
            self.assertEqual(len(list(self.root.rglob("*.nfo"))), 6)
            for i in range(3):
                expected = lab.values(i, run)
                nfo = ET.parse(self.root / "NFO" / lab.title("NFO", i) / "tvshow.nfo")
                self.assertEqual(nfo.findtext("status"), expected)
                r = c.post(
                    "/library/metadata/matches",
                    json=dict(title=lab.title("Direct", i), type=2, includeChildren=1),
                ).json["MediaContainer"]["Metadata"][0]
                self.assertEqual(r.get("status"), expected)
                self.assertNotIn("Genre", r)
                self.assertNotIn("status", r["Children"]["Metadata"][0])
                self.assertEqual(
                    c.get(r["key"]).json["MediaContainer"]["Metadata"][0].get("status"),
                    expected,
                )

    def test_reports(self):
        def fake(session, path, xml=False):
            if path == "/library/sections":
                return dict(
                    Directory=[dict(title="Status Lab NFO", key="1", type="show")]
                )
            if "includeMeta" in path:
                return dict(
                    Meta=dict(Type=[dict(type="show", Field=[dict(key="show.status")])])
                )
            if "all?" in path:
                return dict(
                    Metadata=[
                        dict(title=lab.title("NFO", i), ratingKey=i + 1)
                        for i in range(3)
                    ]
                )
            i = int(path.split("/")[-1]) - 1
            row = dict(
                summary=lab.marker("NFO", i, lab.phase()),
                status=lab.values(i, lab.phase()),
                token="private",
            )
            return row if xml else dict(Metadata=[row])

        with patch.object(lab, "fetch", fake):
            a = lab.inspect(None, "NFO")
            (self.root / "phase-B").touch()
            b = lab.inspect(None, "NFO")
            self.assertNotIn("private", str(a))
            self.assertIn("show.status", a["filters"])
            self.assertIn("xml.status", lab.compare(a, b))
            self.assertIn("No status", lab.compare(a, a))
            a["all_markers_seen"] = False
            self.assertIn("Inconclusive", lab.compare(a, b))
