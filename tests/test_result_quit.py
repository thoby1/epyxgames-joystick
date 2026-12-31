"""Test native result-screen helper integrity and Quit with real player data."""

from pathlib import Path
import vice as t
from types import SimpleNamespace
from concurrent.futures import ThreadPoolExecutor
import argparse, json, hashlib, struct

p = argparse.ArgumentParser()
p.add_argument("--rom", type=Path, required=True)
p.add_argument("--report", type=Path, required=True)
p.add_argument("--vice", default="/usr/bin/x64sc")
p.add_argument("--region", choices=("pal", "ntsc", "both"), default="both")
p.add_argument("--jobs", type=int, default=4)
p.add_argument(
    "--games", nargs="+", choices=("SG1", "SG2", "WG", "WOG"), default=["SG1", "SG2", "WG", "WOG"]
)
p.add_argument("--display", action="store_true")
p.add_argument("--video-driver", default="dummy")
p.add_argument("--joy-driver", default="joystick")
a = p.parse_args()
a.report.mkdir()
rom = a.rom.read_bytes()
meta = t.manifest()
t.check(hashlib.sha256(rom).hexdigest() == meta["sha256"], "Wrong CRT revision")


def run(job):
    key, region = job
    d = a.report / (key + "-" + region)
    d.mkdir()
    g = t.GAMES[key]
    e = next(x for x in t.CASES if x["game"] == key)
    row = {"game": key, "region": region, "status": "FAIL"}
    opt = SimpleNamespace(
        vice=str(Path(a.vice).resolve()),
        timeout=40,
        video_driver=a.video_driver,
        display=a.display,
        joy_driver=a.joy_driver,
        region=region,
    )
    H = meta["hold_labels"]
    V = meta["vars"]
    M = meta["menu_labels"][key]
    try:
        with t.session(rom, opt, d) as (m, v, driver):
            banks = {
                b[3 : 3 + b[2]].decode("ascii", "replace").lower(): int.from_bytes(b[:2], "little")
                for b in m.table(m.request(0x82))
                if len(b) >= 3
            }

            def ib(addr):
                return m.request(0x01, struct.pack("<BHHBH", 0, addr, addr, 0, banks["io"]))[2]

            def bounded(targets, bursts=120, mask=0):
                hit = m.bounded(targets, bursts, pattern=(mask,), count=60000, clear_after=False)
                t.check(hit in targets, "Missed checkpoint " + str(targets))
                return hit

            def both():
                m.joy(t.FIRE, 1)
                m.joy(t.FIRE, 2)

            t.cassette(m, g)
            t.boot_game(m, key, g)
            m.goto(g["loop"])
            menu_sig = m.read(g["loop"], g["loop"] + 15)
            helper_sig = m.read(M["opad00dc"], M["shadow"] - 1)
            # Self-modified AND operand can change during menu actions: normalize it.
            offset = M["mask"] + 1 - M["opad00dc"]
            norm = lambda s: s[:offset] + s[offset + 1 :]
            if key == "WOG" and m.byte(0x087F) == 0:
                t.choose(m, key, g, 6)
                m.goto(g["loop"])
            t.choose(m, key, g, 0)
            t.name_registration(m, key, g)
            loader = 0x0903
            pattern = (
                t.FIRE,
                0,
                t.LEFT,
                t.RIGHT,
                t.UP,
                t.DOWN,
                t.FIRE | t.LEFT,
                0,
                t.FIRE | t.RIGHT,
                0,
            )
            for _ in range(8):
                hit = m.bounded([loader], 300, pattern=pattern)
                t.check(hit == loader, "Tournament dispatch missing")
                if m.registers()["X"] == e["index"] + (key == "WOG"):
                    break
                m.advance(1)
            else:
                raise RuntimeError("First event dispatch not reached")
            m.goto(e["entry"])
            # Player name writes must leave the native result hook intact.
            p = {"SG1": 0x139B, "SG2": 0x17F5, "WG": 0x17D4, "WOG": 0x1862}[key]
            hit = m.bounded([p, loader], 600, pattern=pattern)
            t.check(hit == p, "Native result poll not reached")
            t.check(
                m.read(p, p + 2) == b"\x20" + struct.pack("<H", M["opad00dc_result"]),
                "Result hook missing",
            )
            t.check(
                norm(m.read(M["opad00dc"], M["shadow"] - 1)) == norm(helper_sig),
                "Result helper overwritten",
            )
            row["result_helper_intact"] = "PASS"
            # Early release: continue at the native result-poll return.
            both()
            bounded([H["start_hold"]], 20, t.FIRE)
            m.goto(H["tick"])
            m.goto(H["tick"], repeat=True)
            m.joy(0, 1)
            m.goto(H["cancel"])
            m.clear()
            m.goto(p + 3)
            row["cancel_result"] = "PASS"
            # Reach the result poll again, then quit back to the SG1 game menu.
            m.goto(p, repeat=True)
            both()
            bounded([H["start_hold"]], 20, t.FIRE)
            t.check(ib(V["limit"]) == (181 if region == "ntsc" else 151), "Wrong hold threshold")
            bounded([H["accepted"]], 70, t.FIRE)
            m.clear()
            t.check(bounded([g["loop"], t.POLL], 500) == g["loop"], "Unexpected collection menu")
            t.check(m.read(g["loop"], g["loop"] + 15) == menu_sig, "Main menu signature mismatch")
            row["return_game"] = "PASS"
            row["status"] = "PASS"
    except Exception as exc:
        row["error"] = str(exc)
    print(json.dumps(row), flush=True)
    return row


with ThreadPoolExecutor(max_workers=a.jobs) as pool:
    rows = list(
        pool.map(
            run, [(key, r) for key in a.games for r in ("pal", "ntsc") if a.region in (r, "both")]
        )
    )
(a.report / "results.json").write_text(
    json.dumps({"crt_sha256": meta["sha256"], "results": rows}, indent=2) + "\n"
)
print("PASS", sum(r["status"] == "PASS" for r in rows), "/", len(rows), flush=True)
raise SystemExit(0 if rows and all(r["status"] == "PASS" for r in rows) else 1)
