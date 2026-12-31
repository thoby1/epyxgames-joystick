"""Read Docs path with released, finite joystick pulses and page-pointer checks."""

from pathlib import Path
import vice as t
from types import SimpleNamespace
from concurrent.futures import ThreadPoolExecutor
import argparse, json, struct

p = argparse.ArgumentParser()
p.add_argument("--rom", type=Path, required=True)
p.add_argument("--vice", required=True)
p.add_argument("--report", type=Path, required=True)
p.add_argument("--jobs", type=int, default=3)
p.add_argument("--regions", nargs="+", choices=["pal", "ntsc"], default=["pal", "ntsc"])
a = p.parse_args()
a.report.mkdir()
rom = a.rom.read_bytes()
metadata = t.manifest()
t.check(t.sha(rom) == metadata["sha256"], "Wrong CRT")


def run(job):
    key, region = job
    g = t.GAMES[key]
    d = a.report / f"{key}-{region}"
    d.mkdir()
    row = {"game": key, "region": region, "status": "FAIL", "steps": []}
    opt = SimpleNamespace(
        vice=str(Path(a.vice).resolve()),
        timeout=35,
        video_driver="dummy",
        display=False,
        joy_driver="joystick",
        region=region,
    )

    def ok(label, cond=True):
        t.check(cond, label)
        row["steps"].append(label)

    try:
        with t.session(rom, opt, d) as (m, v, driver):

            def pulse(mask, num=25000, settle=60000):
                m.joy(mask)
                m.advance(num)
                m.clear()
                m.advance(settle)

            def ptr(a=0xE):
                return int.from_bytes(m.read(a, a + 1), "little")

            def watch(addr):
                return int.from_bytes(
                    m.request(
                        0x12, struct.pack("<HHBBBBB", addr, addr, 0, 1, 4, 0, 0), response=0x11
                    )[:4],
                    "little",
                )

            def count(n):
                return int.from_bytes(
                    m.request(0x11, struct.pack("<I", n), response=0x11)[13:17], "little"
                )

            def action(label, addr, mask, count_expected=1):
                n = watch(addr)
                try:
                    pulse(mask)
                    ok(label, count(n) == count_expected)
                finally:
                    m.remove(n)

            m.goto(t.POLL)
            for i in range(g["f"]):
                pulse(t.DOWN)
                ok("cassette Down exactly once", m.byte(0x42EC) == i + 1)
            pulse(t.FIRE)
            m.goto(0xC637)
            ok("correct game", m.byte(0xFC) == g["f"])
            m.clear()
            m.advance(60000)
            pulse(t.DOWN)
            ok("READ DOCS YES selected", m.byte(0xC5EC) == 1)
            pulse(t.FIRE)
            m.goto(0x836)
            m.clear()
            m.goto(0x839)
            m.goto(0x836)
            # The first-page renderer can already have run by the time a fixed
            # press is released. Assert the actual displayed state at the real
            # document-reader poll, never an obsolete renderer hit count.
            before = m.read(0x400, 0x7E7)
            pulse(t.FIRE)
            m.goto(0x1E10)
            first = ptr()
            end = ptr(0x9C0)
            ok(
                "Fire opens actual first document page",
                first == 0x26E8 and m.read(0x400, 0x7E7) != before,
            )
            row["first_page_pointer"] = hex(first)
            row["last_page_pointer"] = hex(end)
            # Renderer advances pointer from start; actual poll sees displayed page end.
            m.goto(0x1E10, repeat=True)
            pulse(t.LEFT)
            row["pointer_after_left"] = hex(ptr())
            row["pc_after_left"] = hex(m.last_pc)
            # Wait for page renderer completion, then examine the displayed pointer.
            m.goto(0x222C)
            ok("left wraps to final page", ptr() == end)
            m.goto(0x1E10)
            m.goto(0x1E10, repeat=True)
            pulse(t.RIGHT)
            row["pointer_after_right"] = hex(ptr())
            m.goto(0x222C)
            ok("right wraps to first displayed page", ptr() == first)
            m.goto(0x1E10)
            m.goto(0x1E10, repeat=True)
            action("Down+Fire exits documentation once", 0x1D00, t.DOWN | t.FIRE)
            if key == "SG1":
                m.goto(0xC437)
                m.clear()
                m.advance(60000)
                pulse(t.DOWN)
                ok("alternate option selected", m.byte(0xC3FB) == 1)
                pulse(t.FIRE)
                m.goto(0xC10E)
                m.joy(t.FIRE)
                m.goto(0xC120)
                m.clear()
                m.goto(g["loop"])
                ok(
                    "alternate title reaches native menu",
                    m.read(g["hook"], g["hook"] + 2) == b"\x20\x00\xc9",
                )
            # Title continuation varies; use existing synchronization after the
            # finite doc interaction. The normal title path has its own test.
            if key != "SG1":
                t.boot_game(m, key, g)
            row["status"] = "PASS"
    except Exception as ex:
        row["error"] = str(ex)
    (d / "result.json").write_text(json.dumps(row, indent=2) + "\n")
    print("DOC_RESULT", json.dumps(row), flush=True)
    return row


with ThreadPoolExecutor(max_workers=a.jobs) as pool:
    rows = list(pool.map(run, [(k, r) for k in t.GAMES for r in a.regions]))
(a.report / "results.json").write_text(
    json.dumps({"crt_sha256": t.sha(rom), "results": rows}, indent=2) + "\n"
)
raise SystemExit(0 if all(r["status"] == "PASS" for r in rows) else 1)
