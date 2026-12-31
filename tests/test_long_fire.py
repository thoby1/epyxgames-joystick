"""Monitor for false Exit during sustained single Fire, using live VICE input."""

from pathlib import Path
import vice as t
from types import SimpleNamespace
from concurrent.futures import ThreadPoolExecutor
import argparse, json, struct

p = argparse.ArgumentParser()
for name in ("rom", "report", "vice"):
    p.add_argument("--" + name, type=Path, required=True)
p.add_argument("--jobs", type=int, default=4)
p.add_argument("--events", type=int, nargs="+")
p.add_argument("--regions", nargs="+", default=["pal", "ntsc"], choices=["pal", "ntsc"])
a = p.parse_args()
a.report.mkdir()
rom = a.rom.read_bytes()
meta = t.manifest()
assert t.sha(rom) == meta["sha256"]


def test(job):
    e, region, first = job
    i = e["id"]
    k = e["game"]
    g = t.GAMES[k]
    d = a.report / f"{region}-{i:02d}-{first}"
    d.mkdir()
    opt = SimpleNamespace(
        vice=str(a.vice.resolve()),
        timeout=60,
        video_driver="dummy",
        display=False,
        joy_driver="joystick",
        region=region,
    )
    row = dict(id=i, event=e["name"], region=region, status="FAIL", holds=[])
    try:
        with t.session(rom, opt, d) as (m, *_):
            t.cassette(m, g)
            t.boot_game(m, k, g)
            t.dispatch_event(m, k, g, e, "practice")
            probes = e["probes"]
            if i == 14:
                m.goto(0x2E4E)
                m.joy(t.DOWN)
                m.goto(0x2E4E, repeat=True)
                m.clear()
                m.goto(0x2E4E, repeat=True)
                m.joy(t.FIRE)
                m.goto(0x2E71)
                m.clear()
                probes = [x for x in probes if x not in (0x2E4E, 0x2E71)]
            assert m.bounded(probes, 50, pattern=(0, 16, 0, 4, 0, 8)) in probes
            m.clear()
            for mask in [] if i in (6, 7) else [0, 16, 0, 8, 0, 16, 0, 4, 0]:
                m.joy(mask)
                m.advance(35000)

            def watch(addr, op=4):
                return int.from_bytes(
                    m.request(
                        0x12, struct.pack("<HHBBBBB", addr, addr, 0, 1, op, 0, 0), response=0x11
                    )[:4],
                    "little",
                )

            def count(n):
                return int.from_bytes(
                    m.request(0x11, struct.pack("<I", n), response=0x11)[13:17], "little"
                )

            h = meta["cg_labels"]["1"] if k == "CG" else meta["hold_labels"]
            # ROM addresses overlap native code in RAM. Watch writes to the
            # EasyFlash hold counter, or the dedicated California Games I/O entry.
            check = (
                {"start": watch(h["start_hold"])}
                if k == "CG"
                else {"counter_stores": watch(meta["vars"]["count"], 2)}
            )
            polls = [watch(addr) for addr in probes]
            for port in [first] if first else ([2, 1] if region == "pal" else [1, 2]):
                m.clear()
                m.advance(40000)
                before = sum(map(count, polls))
                m.joy(t.FIRE, port)
                # 1.8 million instructions, at least 3.6 million emulated cycles.
                for j in range(30):
                    m.advance(60000)
                delta = sum(map(count, polls)) - before
                m.clear()
                m.advance(40000)
                row["holds"].append(
                    dict(
                        port=port,
                        poll_hits=delta,
                        **{label: count(w) for label, w in check.items()},
                    )
                )
            for n in polls:
                m.remove(n)
            # Positive control on the same emulator, with a maximum wait.
            m.joy(16, 1)
            m.joy(16, 2)
            for j in range(100):
                m.advance(60000)
                if any(count(n) > 0 for n in check.values()):
                    break
            row["control_hits"] = sum(count(n) for n in check.values())
            for n in check.values():
                m.remove(n)
            if any(q.get("counter_stores", 0) or q.get("start", 0) for q in row["holds"]):
                row["status"] = "REVIEW"
            elif not row["control_hits"]:
                row["status"] = "NO_CONTROL"
            elif any(not q["poll_hits"] for q in row["holds"]):
                row["status"] = "NO_POLL"
            else:
                row["status"] = "PASS"
    except Exception as exc:
        row["error"] = str(exc)
    print("RESULT", json.dumps(row), flush=True)
    return row


with ThreadPoolExecutor(a.jobs) as pool:
    rows = list(
        pool.map(
            test,
            [
                (e, r, first)
                for r in a.regions
                for e in t.CASES
                if not a.events or e["id"] in a.events
                for first in ((1, 2) if e["id"] in (6, 7) else (0,))
            ],
        )
    )
(a.report / "results.json").write_text(
    json.dumps(dict(crt_sha256=t.sha(rom), results=rows), indent=2)
)
assert rows and all(row["status"] == "PASS" for row in rows)
