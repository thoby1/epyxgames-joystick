"""Exercise a short staggered chord and a long staggered chord in native menus."""

from pathlib import Path
import vice as t
from types import SimpleNamespace
from concurrent.futures import ThreadPoolExecutor
import argparse, json, hashlib

p = argparse.ArgumentParser()
p.add_argument("--rom", required=True, type=Path)
p.add_argument("--vice", required=True)
p.add_argument("--report", required=True, type=Path)
p.add_argument("--jobs", default=4, type=int)
p.add_argument(
    "--games", nargs="+", default=["SG1", "SG2", "WG", "WOG"], choices=["SG1", "SG2", "WG", "WOG"]
)
p.add_argument("--regions", nargs="+", default=["pal", "ntsc"], choices=["pal", "ntsc"])
p.add_argument("--display", action="store_true")
p.add_argument("--video-driver", default="dummy", choices=["dummy", "system"])
p.add_argument("--joy-driver", default="joystick", choices=["joystick", "auto", "binary", "text"])
a = p.parse_args()
a.report.mkdir()
rom = a.rom.read_bytes()
meta = t.manifest()
assert meta["sha256"] == hashlib.sha256(rom).hexdigest()
H = meta["hold_labels"]
G = meta["guard_labels"]


def run(job):
    key, region, port = job
    g = t.GAMES[key]
    d = a.report / f"{key}-{region}-{port}"
    d.mkdir()
    row = dict(game=key, region=region, first_port=port, status="FAIL")
    opt = SimpleNamespace(
        vice=str(Path(a.vice).resolve()),
        timeout=40,
        video_driver=a.video_driver,
        display=a.display,
        joy_driver=a.joy_driver,
        region=region,
    )
    try:
        with t.session(rom, opt, d) as (m, v, driver):
            t.cassette(m, g)
            t.boot_game(m, key, g)
            m.clear()
            m.goto(g["loop"])
            before = m.byte(0x30)

            def check_menu():
                t.check(m.byte(0x30) == before, "Cursor moved unexpectedly")

            def start():
                m.joy(t.FIRE, port)
                # First press is observed during the menu's grace period.
                if port == 2:
                    m.goto(G["loop"])
                    m.goto(G["loop"], repeat=True)
                else:
                    m.advance(12000)
                check_menu()
                m.joy(t.FIRE, 3 - port)
                m.goto(H["start_hold"])

            start()
            m.goto(H["tick"])
            m.goto(H["tick"], repeat=True)
            m.joy(0, 2)
            m.goto(H["menu_release"])
            m.goto(H["menu_release"], repeat=True)
            m.clear()
            m.goto(g["loop"])
            check_menu()
            # Give native menu a chance to process any erroneously replayed Fire.
            m.advance(60000)
            m.goto(g["loop"])
            check_menu()
            row["cancel"] = "PASS"
            start()
            m.goto(H["accepted"])
            m.joy(0, port)
            m.goto(H["release_wait"])
            m.goto(H["release_wait"], repeat=True)
            m.clear()
            m.goto(t.POLL)
            t.calibrate(m)
            row["return_collection"] = "PASS"
            row["status"] = "PASS"
    except Exception as ex:
        row["status"] = "FAIL"
        row["error"] = str(ex)
    print(json.dumps(row), flush=True)
    return row


with ThreadPoolExecutor(max_workers=a.jobs) as pool:
    rows = list(pool.map(run, [(k, r, p) for k in a.games for r in a.regions for p in (1, 2)]))
(a.report / "results.json").write_text(
    json.dumps({"crt_sha256": meta["sha256"], "results": rows}, indent=2) + "\n"
)
print("PASS", sum(r["status"] == "PASS" for r in rows), "/", len(rows))
raise SystemExit(
    0 if bool(rows) and all(r["status"] == "PASS" and not r.get("error") for r in rows) else 1
)
