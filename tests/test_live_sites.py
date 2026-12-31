"""Compare original instructions with installed hooks at native module entry."""

import os
import argparse
import json
import struct
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from test_single_fire import original, boot
import vice as t

from source.sites import SITES as sites

meta = t.manifest()

# Sites preceded by a known CIA port A latch write.
LATCH = {
    "SG2": {0xA498, 0xA4A5, 0x97F6, 0x9A9E},
    "WG": {0x63B2, 0x7904, 0x988B, 0x4ECC, 0x6CB6, 0x9EB0},
    "CG": {0x1607, 0x161D, 0x25AF, 0x25CD, 0xDE1, 0xDED, 0x1CE1, 0x1CF7, 0x1D0D, 0x1D23},
}


def run(e):
    k, i = e["game"], e["id"]
    key = e["index"] * {"WG": 12, "SG2": 12, "WOG": 2}.get(k, 1)
    entries = sites[k][key]
    row = dict(id=i, event=e["name"], sites=len(entries), errors=[])
    for patched in (0, 1):
        folder = args.report / f"{i}-{patched}"
        folder.mkdir()
        opt = SimpleNamespace(
            vice=str(args.vice.resolve()),
            timeout=90,
            video_driver="dummy",
            display=False,
            joy_driver="joystick",
            region=args.region,
        )
        with t.session(images[patched], opt, folder, patched=patched) as (m, *_):
            boot(m, k, patched)
            t.dispatch_event(m, k, t.GAMES[k], e, "practice")

            def verify(addr, expected):
                data = m.read(addr, addr + len(expected) - 1)
                if data != expected:
                    row["errors"].append([patched, hex(addr), expected.hex(), data.hex()])

            def backing_io(addr, code):
                io = {
                    b[3 : 3 + b[2]].decode().lower(): int.from_bytes(b[:2], "little")
                    for b in m.table(m.request(0x82))
                    if len(b) >= 3
                }["io"]
                prior = m.bank
                try:
                    m.bank = io
                    verify(addr, code)
                finally:
                    m.bank = prior

            for addr, op, _ in entries:
                raw = bytes.fromhex(op)
                if not patched or i == 36:
                    verify(addr, raw)
                    continue
                jsr = m.read(addr, addr + 2)
                target = int.from_bytes(jsr[1:], "little")
                if k == "CG":
                    labels = meta["cg_labels"]["1"]
                    if addr in LATCH[k]:
                        assert target == meta["cg_known_pa"]
                        verify(target, bytes.fromhex("482087df688d00dc4c83df"))
                        assert op == "ad01dc"
                        verify(addr, b"\x20" + struct.pack("<H", target))
                        continue
                else:
                    labels = meta[
                        "raster_labels"
                        if i in (6, 7, 25)
                        else "mux_labels"
                        if i in (5, 10, 15, 29, 31)
                        else "io_labels"
                    ]
                allowed = {labels["op" + op]}
                if k != "CG" and op == "ad01dc" and addr in LATCH.get(k, set()):
                    allowed = {labels["opad01dc_known_pa"]}
                if target not in allowed:
                    row["errors"].append([patched, hex(addr), str(allowed), hex(target)])
                    continue
                verify(addr, b"\x20" + struct.pack("<H", target))
                backing_io(target, b"\x20" + struct.pack("<H", labels["check"]) + raw + b"\x60")
            if i == 28:
                verify(0x1133, bytes.fromhex("2040df" if patched else "203911"))
                if patched:
                    backing_io(0xDF40, bytes.fromhex("2046df4c39110848ad00dc2910d0034cbbdf682860"))
            if i == 36:
                if patched:
                    backing_io(0xDF79, bytes.fromhex("8d16d02087dfa90760"))
                verify(0x1372, bytes.fromhex("4c79df" if patched else "8d16d0"))
            if i in (6, 7) and patched:
                for src, dest in [(0x6330, 0xDF60), (0x6641, 0xDF66), (0x664B, 0xDF6E)]:
                    verify(src, b"\x4c" + struct.pack("<H", dest))
    row["status"] = "FAIL" if row["errors"] else "PASS"
    print(row, flush=True)
    return row


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for name in ("original", "rom", "vice", "report"):
        p.add_argument("--" + name, type=Path, required=True)
    p.add_argument("--region", choices=("pal", "ntsc"), default="pal")
    p.add_argument("--jobs", type=int, default=min(8, os.cpu_count() or 1))
    p.add_argument("--events", nargs="+", type=int, choices=range(1, 38))
    args = p.parse_args()
    images = [original(args.original), args.rom.read_bytes()]
    assert t.sha(images[1]) == meta["sha256"]
    args.report.mkdir()
    with ThreadPoolExecutor(args.jobs) as pool:
        rows = list(
            pool.map(run, [e for e in t.CASES if not args.events or e["id"] in args.events])
        )
    (args.report / "results.json").write_text(
        json.dumps(dict(crt_sha256=meta["sha256"], region=args.region, results=rows), indent=2)
    )
    assert rows and not any(r["errors"] for r in rows)
