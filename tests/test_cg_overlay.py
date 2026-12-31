"""Verify live CG quit overlay graphics, cancellation and release in VICE.
Native joystick inputs and monitor read/checkpoints only; no memory writes.
"""

from pathlib import Path
import vice as t
from types import SimpleNamespace
from concurrent.futures import ThreadPoolExecutor
import argparse, json, struct, hashlib
from source.cg_overlay import FLAG, REG_BACK2, BACK2_RANGES
from source import overlay
from rendered_panel import verify

p = argparse.ArgumentParser()
p.add_argument("--rom", type=Path, required=True)
p.add_argument("--report", type=Path, required=True)
p.add_argument("--vice", default="/usr/bin/x64sc")
p.add_argument("--jobs", type=int, default=4)
p.add_argument("--display", action="store_true")
p.add_argument("--video-driver", default="system")
p.add_argument("--joy-driver", choices=("joystick", "auto", "binary", "text"), default="joystick")
p.add_argument("--events", nargs="+", type=int)
p.add_argument("--mode", choices=("both", "practice", "competition"), default="both")
p.add_argument("--region", choices=("pal", "ntsc"), default="pal")
a = p.parse_args()
a.report.mkdir()
rom = a.rom.read_bytes()
meta = t.manifest()
assert hashlib.sha256(rom).hexdigest() == meta["sha256"]
regs = overlay.VIC_REGS


def check(ok, msg):
    if not ok:
        raise AssertionError(msg)


def test(job):
    e, mode = job
    key = e["id"] - 31
    g = t.GAMES["CG"]
    d = a.report / f"{e['id']}-{mode}"
    d.mkdir()
    row = {"id": e["id"], "game": "CG", "event": e["name"], "mode": mode, "status": "FAIL"}
    opt = SimpleNamespace(
        vice=str(Path(a.vice).resolve()),
        timeout=40,
        video_driver=a.video_driver,
        display=a.display,
        joy_driver=a.joy_driver,
        region=a.region,
    )
    try:
        with t.session(rom, opt, d) as (m, v, driver):
            banks = {
                b[3 : 3 + b[2]].decode("ascii", "replace").lower(): int.from_bytes(b[:2], "little")
                for b in m.table(m.request(0x82))
                if len(b) >= 3
            }

            def io(addr, n=1):
                return m.request(
                    0x01, struct.pack("<BHHBH", 0, addr, addr + n - 1, 0, banks["io"])
                )[2:]

            def both():
                m.joy(t.FIRE, 1)
                m.joy(t.FIRE, 2)

            def native(h):
                check(
                    m.bounded(h, 32, pattern=(0, t.FIRE, 0, t.LEFT, 0, t.RIGHT)) in h,
                    "No native CG poll",
                )

            def capture(H, phase, k, qualified=False):
                both()
                m.goto(H["start_hold"])
                vic = io(0xD000, 0x29)
                saved = bytes(vic[i] for i in regs)
                bank = (3 - (io(0xDD00)[0] & 3)) * 0x4000
                page = vic[0x18]
                if k == 5 and m.byte(0x45) >> 4 == 9:
                    page = m.byte(0x45)
                screen = bank + (page >> 4) * 1024
                old_ptr = m.read(screen + 0x3F8, screen + 0x3FF)
                ram = m.read(bank, bank + 0x3FFF)
                cpu = m.registers()["01"]
                nmi = io(0xDD0E)[0]
                visible = bool(vic[0x11] & 16)
                row[phase + "_screen_enabled"] = visible
                old_border = vic[0x20] & 15
                m.goto(H["frame"])
                flag = m.byte(FLAG)
                check(flag in (1, 2), "No overlay")
                check(flag == 1 if visible else flag == 2, "Wrong indicator type for screen state")
                row[phase + "_display"] = "sprite" if flag == 1 else "border"
                if flag == 1:
                    ptr = m.byte(screen + 0x3F8)
                    pat = bank + ptr * 64
                    check(m.read(pat, pat + 127) == overlay.art(), "HOLD TO EXIT art mismatch")
                    check(io(0xD015)[0] & 3 == 3, "Overlay sprites not enabled")
                    check(
                        io(0xD01C)[0] & 3 == 3
                        and io(0xD025)[0] & 15 == 0
                        and io(0xD026)[0] & 15 == 7
                        and io(0xD027)[0] & 15 == 1
                        and io(0xD028)[0] & 15 == 1,
                        "Not black/white/yellow",
                    )
                    check(m.byte(screen + 0x3F9) == ptr + 1, "Second sprite missing")
                    check(io(0xD000, 4) == bytes([136, 128, 184, 128]), "Panel not centered")
                else:
                    check((io(0xD020)[0] & 15) == 7, "Border fallback not yellow")
                check(
                    m.registers()["01"] == cpu and io(0xDD0E)[0] == nmi,
                    "Native mapping or CIA2 timer changed",
                )
                for i in range(2):
                    m.goto(H["tick"], repeat=i > 0)
                check(m.screenshot(d / (phase + "-hold.png")), "No rendered screenshot")
                if flag == 1:
                    row[phase + "_hold_pixels"] = verify(d / (phase + "-hold.png"), overlay.art())
                # Let the native hold run for approximately 1.4 seconds.
                m.bounded([H["accepted"]], 6, pattern=(t.FIRE,), count=60000, clear_after=False)
                if flag == 1:
                    mid = m.read(pat + 48, pat + 56)
                    check(mid != overlay.art()[48:57], "No progress")
                    row[phase + "_mid_progress"] = mid.hex()
                else:
                    check(
                        0 < m.registers()["X"] < (181 if a.region == "ntsc" else 151),
                        "Fallback countdown did not advance",
                    )
                m.screenshot(d / (phase + "-progress.png"))
                if qualified:
                    check(
                        m.goto(H["accepted"], H["cancel"]) == H["accepted"],
                        "Hold cancelled before threshold",
                    )
                    m.goto(meta["cg_overlay_common"][str(k)]["release"])
                    if flag == 1:
                        check(
                            m.read(pat, pat + 127) == overlay.art(True), "LET GO EXIT art mismatch"
                        )
                        check(
                            m.read(pat + 48, pat + 56) == overlay.art(True)[48:57],
                            "Progress not full",
                        )
                    check(
                        m.registers()["01"] == cpu and io(0xDD0E)[0] == nmi,
                        "Mapping changed before buttons released",
                    )
                    m.advance(14000)
                    check(
                        m.screenshot(d / (phase + "-release.png")), "No rendered release screenshot"
                    )
                    if flag == 1:
                        row[phase + "_release_pixels"] = verify(
                            d / (phase + "-release.png"), overlay.art(True), True
                        )
                    m.joy(0, 1)
                    m.goto(meta["cg_overlay_common"][str(k)]["release"], repeat=True)
                    if flag == 1:
                        check(
                            m.read(pat, pat + 14) == overlay.art(True)[:15],
                            "Overlay disappeared on partial release",
                        )
                    m.clear()
                    m.goto(meta["cg_accept_labels"]["release"])
                    row[phase + "_release"] = "PASS"
                else:
                    m.clear()
                    m.goto(H["restore"])
                vic = io(0xD000, 0x29)
                if flag == 1:
                    check(bytes(vic[i] for i in regs) == saved, "VIC registers not restored")
                    after_ptr = m.read(screen + 0x3F8, screen + 0x3FF)
                    check(after_ptr[:2] == old_ptr[:2], "Native sprite 0 pointer not restored")
                    if after_ptr[2:] != old_ptr[2:]:
                        row[phase + "_native_other_pointers_changed"] = True
                    check(
                        m.read(pat, pat + 127) == ram[pat - bank : pat - bank + 128],
                        "Native pattern not restored",
                    )
                    row[phase + "_pattern"] = hex(pat)
                    check(
                        m.read(REG_BACK2, REG_BACK2 + 4) == bytes(5),
                        "Extra register scratch not zeroed",
                    )
                    for lo, hi, addr in BACK2_RANGES:
                        check(
                            m.read(addr, addr + hi - lo - 1) == bytes(hi - lo),
                            "Extra pattern scratch not zeroed",
                        )
                else:
                    check((vic[0x20] & 15) == old_border, "Border did not restore")
                row[phase + "_restore"] = "PASS"

            t.cassette(m, g)
            t.boot_game(m, "CG", g)
            m.goto(g["loop"])
            H = meta["cg_labels"]["0"]
            capture(H, "menu_cancel", 0)
            m.goto(g["loop"])
            t.dispatch_event(m, "CG", g, e, mode)
            native(e["probes"])
            H = meta["cg_labels"]["1"]
            capture(H, "event_cancel", key)
            native(e["probes"])
            # Enter later native input states to test that the installation survives
            # beyond the first instruction or practice intro.
            for i in range(30):
                m.advance(35000)
                native(e["probes"])
                if io(0xD011)[0] & 16 and i >= 2:
                    break
            row["event_later_display_enabled"] = bool(io(0xD011)[0] & 16)
            capture(H, "event_quit", key, True)
            m.goto(g["loop"])
            capture(meta["cg_labels"]["0"], "menu_quit", 0, True)
            m.goto(t.POLL)
            row["status"] = "PASS"
    except Exception as ex:
        row["error"] = str(ex)
    print(json.dumps(row), flush=True)
    return row


jobs = [
    (e, mode)
    for e in t.CASES
    if e["game"] == "CG" and (not a.events or e["id"] in a.events)
    for mode in ("practice", "competition")
    if a.mode in ("both", mode)
]
with ThreadPoolExecutor(max_workers=a.jobs) as pool:
    rows = list(pool.map(test, jobs))
(a.report / "results.json").write_text(
    json.dumps({"crt_sha256": meta["sha256"], "region": a.region, "results": rows}, indent=2) + "\n"
)
print("PASS", sum(r["status"] == "PASS" for r in rows), "/", len(rows), flush=True)
raise SystemExit(0 if rows and all(r["status"] == "PASS" for r in rows) else 1)
