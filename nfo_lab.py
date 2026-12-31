"""MAL Plex 1.8.8 experimental status lab. Run from the Windows source venv."""

from pathlib import Path
from getpass import getpass
import os, json, re, subprocess, threading
import xml.etree.ElementTree as ET
import requests
from flask import Flask, request, abort
from imageio_ffmpeg import get_ffmpeg_exe
from waitress import create_server

ROOT = Path(__file__).resolve().parent / "data" / "status-lab"
PROVIDER = "tv.plex.agents.custom.pickledcakes.statuslab"
app = Flask(__name__, static_folder=None)
names = ("Alpha", "Bravo", "Charlie")
modes = ("NFO", "Direct")
port = 4568


def phase():
    return "B" if (ROOT / "phase-B").exists() else "A"


def values(i, run):
    return (
        ("Continuing", "Ended", None) if run == "A" else ("Ended", "Continuing", None)
    )[i]


def title(mode, i):
    return f"Status Lab {mode} {names[i]}"


def marker(mode, i, run):
    return f"Probe {mode} {names[i]} pass {run}"


def generate(run):
    ROOT.mkdir(parents=True, exist_ok=True)
    if any(ROOT.iterdir()) and not (ROOT / ".lab").is_file():
        raise RuntimeError("Unrecognized test directory. Stopping.")
    (ROOT / ".lab").touch()
    for m, mode in enumerate(modes):
        for i in range(3):
            name = title(mode, i)
            folder = ROOT / mode / name
            season = folder / "Season 01"
            season.mkdir(parents=True, exist_ok=True)
            movie = season / f"{name} - S01E01.mp4"
            if not movie.exists():
                tmp = movie.with_suffix(".partial.mp4")
                subprocess.run(
                    [
                        get_ffmpeg_exe(),
                        "-v",
                        "error",
                        "-nostdin",
                        "-y",
                        "-f",
                        "lavfi",
                        "-i",
                        f"color=c={['navy','teal','maroon','purple','olive','green'][m*3+i]}:s=640x360:r=5",
                        "-t",
                        "75",
                        "-c:v",
                        "libx264",
                        "-preset",
                        "ultrafast",
                        "-pix_fmt",
                        "yuv420p",
                        str(tmp),
                    ],
                    check=True,
                )
                tmp.replace(movie)
            if mode == "NFO":
                for path, kind, fields in [
                    (
                        folder / "tvshow.nfo",
                        "tvshow",
                        dict(
                            title=name,
                            year=2020,
                            premiered="2020-01-01",
                            plot=marker(mode, i, run),
                            status=values(i, run),
                        ),
                    ),
                    (
                        movie.with_suffix(".nfo"),
                        "episodedetails",
                        dict(
                            title="Sample",
                            showtitle=name,
                            season=1,
                            episode=1,
                            aired="2020-01-01",
                            plot="Synthetic test episode",
                        ),
                    ),
                ]:
                    node = ET.Element(kind)
                    for k, v in fields.items():
                        if v is not None:
                            ET.SubElement(node, k).text = str(v)
                    ET.SubElement(
                        node, "uniqueid", type="local", default="true"
                    ).text = f"lab-{kind}-{i+1}"
                    ET.ElementTree(node).write(
                        path, encoding="utf-8", xml_declaration=True
                    )
    flag = ROOT / "phase-B"
    if run == "B":
        flag.touch()
    else:
        flag.unlink(missing_ok=True)


def record(i, level, children=False):
    run = phase()
    kind = ("show", "season", "episode")[level]
    k = f"{kind}-{i}"
    row = dict(
        type=kind,
        ratingKey=k,
        key="/library/metadata/" + k,
        guid=f"{PROVIDER}://{kind}/{k}",
        title=(title("Direct", i), "Season 1", "Sample")[level],
        year=2020,
        originallyAvailableAt="2020-01-01",
        summary=marker("Direct", i, run) if not level else "Sample",
    )
    if level == 0 and values(i, run):
        row["status"] = values(i, run)
    if level:
        row["index"] = 1
        for j, prefix in [(level - 1, "parent"), (level - 2, "grandparent")]:
            if j < 0:
                continue
            ancestor = record(i, j)
            for field in ("ratingKey", "key", "guid", "type", "title", "index"):
                if field in ancestor:
                    row[prefix + field[0].upper() + field[1:]] = ancestor[field]
    if level < 2 and children:
        row["Children"] = dict(size=1, Metadata=[record(i, level + 1, True)])
    return row


def container(rows):
    return dict(
        MediaContainer=dict(
            identifier=PROVIDER,
            size=len(rows),
            offset=0,
            totalSize=len(rows),
            Metadata=rows,
        )
    )


@app.get("/")
def discovery():
    return dict(
        MediaProvider=dict(
            identifier=PROVIDER,
            title="MAL Status Lab",
            version="1.8.8",
            Types=[dict(type=i, Scheme=[dict(scheme=PROVIDER)]) for i in (2, 3, 4)],
            Feature=[
                dict(type="metadata", key="/library/metadata"),
                dict(type="match", key="/library/metadata/matches"),
            ],
        )
    )


@app.post("/library/metadata/matches")
def match():
    body = request.get_json()
    fields = " ".join(
        str(body.get(k, ""))
        for k in (
            "title",
            "parentTitle",
            "grandparentTitle",
            "filename",
            "guid",
            "parentGuid",
            "grandparentGuid",
        )
    ).lower()
    for i in range(3):
        if (
            title("Direct", i).lower() in fields
            or f"{PROVIDER}://show/show-{i}" in fields
        ):
            level = {"2": 0, "3": 1, "4": 2}.get(str(body.get("type")))
            if level is not None:
                return container(
                    [
                        record(
                            i, level, str(body.get("includeChildren")) in ("1", "True")
                        )
                    ]
                )
    return container([])


@app.get("/library/metadata/<key>")
@app.get("/library/metadata/<key>/<sub>")
def metadata(key, sub=""):
    m = re.fullmatch("(show|season|episode)-([012])", key)
    if not m:
        abort(404)
    level = ["show", "season", "episode"].index(m[1]) + {
        "": 0,
        "children": 1,
        "grandchildren": 2,
    }.get(sub, 3)
    return container(
        []
        if level > 2
        else [record(int(m[2]), level, request.args.get("includeChildren") == "1")]
    )


def fetch(session, path, xml=False):
    r = session.get(
        "http://127.0.0.1:32400" + path,
        headers={"Accept": "application/xml" if xml else "application/json"},
        timeout=15,
        allow_redirects=False,
    )
    if r.status_code != 200:
        raise RuntimeError(f"Plex HTTP {r.status_code}")
    if xml:
        root = ET.fromstring(r.content)
        return next(x.attrib for x in root if x.get("type") == "show")
    return r.json()["MediaContainer"]


def signals(row):
    # Flatten nested status fields, omitting arbitrary metadata and credentials.
    flat = {}

    def walk(value, key=""):
        if isinstance(value, dict):
            for name, v in value.items():
                if not re.search("token|secret|password|credential", name, re.I):
                    walk(v, key + "_" + name if key else name)
        elif isinstance(value, list):
            for index, child in enumerate(value):
                walk(child, f"{key}_{index}")
        elif isinstance(value, (str, int, bool)):
            flat[key] = value

    walk(row)
    row = flat
    return {
        k: v
        for k, v in row.items()
        if re.fullmatch(r"[A-Za-z0-9_]{1,64}", k)
        and (
            re.search(
                "status|ongoing|continuing|ended|airing|lastAired|endYear|seriesState|productionState|isActive|inProduction|completed",
                k,
                re.I,
            )
            or str(v).lower() in ("continuing", "ended")
        )
        and re.fullmatch(r"[a-zA-Z0-9 ._-]{1,32}", str(v))
    }


def inspect(session, mode):
    run = phase()
    sections = fetch(session, "/library/sections").get("Directory", [])
    libs = [
        x
        for x in sections
        if x.get("type") == "show" and x.get("title") == f"Status Lab {mode}"
    ]
    if len(libs) != 1:
        raise RuntimeError(f"Expected one TV library named Status Lab {mode}")
    lib = libs[0]
    base = f"/library/sections/{int(lib['key'])}"
    shows = fetch(session, base + "/all?type=2").get("Metadata", [])
    rows = []
    for i in range(3):
        result = dict(show=names[i], expected=values(i, run), marker=False)
        rows.append(result)
        hits = [s for s in shows if s.get("title") == title(mode, i)]
        if len(hits) != 1:
            result["error"] = "Missing or duplicate show"
            continue
        path = f"/library/metadata/{int(hits[0]['ratingKey'])}"
        item = fetch(session, path)["Metadata"][0]
        result.update(
            marker=item.get("summary", "").strip() == marker(mode, i, run),
            json=signals(item),
            listing=signals(hits[0]),
        )
        try:
            result["xml"] = signals(fetch(session, path, True))
        except Exception:
            result["xml"] = "unavailable"
    filters = []
    try:
        data = fetch(
            session,
            base
            + "/all?includeMeta=1&includeAdvanced=1&X-Plex-Container-Start=0&X-Plex-Container-Size=0",
        )
        for typ in data.get("Meta", {}).get("Type", []):
            if str(typ.get("type")) in ("show", "2"):
                filters.extend(
                    x["key"]
                    for x in typ.get("Filter", []) + typ.get("Field", [])
                    if re.fullmatch(r"[A-Za-z0-9_.-]+", str(x.get("key", "")))
                )
    except Exception:
        pass
    return dict(
        mode=mode,
        phase=run,
        shows=rows,
        filters=sorted(set(filters)) or "unavailable",
        all_markers_seen=all(r["marker"] for r in rows),
    )


def compare(a, b):
    if not (a["all_markers_seen"] and b["all_markers_seen"]):
        return "Inconclusive: at least one summary marker is missing."
    found = []
    for source in ("listing", "json", "xml"):
        data = [r.get(source) for report in (a, b) for r in report["shows"]]
        if not all(isinstance(d, dict) for d in data):
            continue
        for key in set().union(*data):
            x, y, z, u, v, w = [d.get(key) for d in data]
            if x != y and x == v and y == u and z == w:
                found.append(source + "." + key)
    return (
        ("Fields following the swap: " + ", ".join(sorted(found)))
        if found
        else "No status signal followed the swap in the checked fields. Internal storage remains unknown."
    )


def main():
    generate(phase())
    print("Synthetic libraries prepared. Leave this window open.")
    for mode in modes:
        print(f"Status Lab {mode}  ->  {ROOT/mode}")
    server = create_server(app, host="127.0.0.1", port=port)
    threading.Thread(target=server.run, daemon=True).start()
    print("Optional direct provider URL: http://127.0.0.1:4568")
    session = requests.Session()
    session.trust_env = False
    while True:
        print(
            f"Pass {phase()} | 1 Inspect NFO | 2 Inspect Direct | 3 Swap A/B | Q Quit"
        )
        cmd = input("> ").strip().lower()
        if cmd == "q":
            break
        if cmd == "3":
            generate("B" if phase() == "A" else "A")
            print(
                "Refresh metadata only in the test libraries before inspecting again."
            )
        if cmd not in ("1", "2"):
            continue
        if not session.headers.get("X-Plex-Token"):
            token = (
                os.getenv("PLEX_TOKEN")
                or getpass("Local Plex token (hidden, memory only): ").strip()
            )
            if not token:
                continue
            session.headers.update(
                {"X-Plex-Token": token, "X-Plex-Client-Identifier": "mal-status-lab"}
            )
        try:
            mode = modes[int(cmd) - 1]
            report = inspect(session, mode)
            out = ROOT / f"report-{mode}-{phase()}.json"
            other = ROOT / f"report-{mode}-{'B' if phase()=='A' else 'A'}.json"
            if other.exists():
                report["comparison"] = compare(json.loads(other.read_text()), report)
            out.write_text(json.dumps(report, indent=2))
            print(out.read_text(), out)
            if not report["all_markers_seen"]:
                print("Inconclusive. Check agent and refresh test metadata.")
        except RuntimeError as exc:
            print(exc)
            session.headers.pop("X-Plex-Token", None)
        except Exception as exc:
            print("Inspection failed:", type(exc).__name__)
    server.close()


if __name__ == "__main__":
    main()
