"""Check the twelve original and patched menu and results locations in RAM."""

import argparse
import json
from pathlib import Path
from types import SimpleNamespace
import vice as t
from test_single_fire import boot, original

PAIRS = {
    "SG1": (0x1759, 0x139B),
    "SG2": (0x1B79, 0x17F5),
    "WG": (0x1B58, 0x17D4),
    "WOG": (0x1BE9, 0x1862),
}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for name in ("original", "rom", "vice", "report"):
        p.add_argument("--" + name, type=Path, required=True)
    args = p.parse_args()
    meta = t.manifest()
    images = [original(args.original), args.rom.read_bytes()]
    assert t.sha(images[1]) == meta["sha256"]
    args.report.mkdir()
    rows = []
    for region in ("pal", "ntsc"):
        opt = SimpleNamespace(
            vice=str(args.vice.resolve()),
            timeout=90,
            video_driver="dummy",
            display=False,
            joy_driver="joystick",
            region=region,
        )
        for k in t.GAMES:
            if k == "CG":
                labels = meta["cg_labels"]["0"]
                sites = [
                    (0x1DBF, "ad741b"),
                    (0x1189, "ad00dc"),
                    (0x14F5, "ad00dc"),
                    (0x2602, "ad01dc"),
                ]
            else:
                labels = meta["menu_labels"][k]
                menu, result = PAIRS[k]
                sites = [(menu, "ad00dc"), (result, "ad00dc_result")]
            row = dict(game=k, region=region, sites={})
            for patched, rom in enumerate(images):
                d = args.report / f"{region}-{k}-{patched}"
                d.mkdir()
                with t.session(rom, opt, d, patched=patched) as (m, *_):
                    boot(m, k, patched)
                    for addr, label in sites:
                        raw = bytes.fromhex(label[:6])
                        target = labels["op" + label]
                        expected = b"\x20" + target.to_bytes(2, "little") if patched else raw
                        live = m.read(addr, addr + 2)
                        assert live == expected, (
                            k,
                            region,
                            patched,
                            hex(addr),
                            live.hex(),
                            expected.hex(),
                        )
                        row["sites"].setdefault(hex(addr), []).append(live.hex())
            row["status"] = "PASS"
            print(row, flush=True)
            rows.append(row)
    (args.report / "results.json").write_text(
        json.dumps(dict(crt_sha256=meta["sha256"], results=rows), indent=2)
    )


if __name__ == "__main__":
    main()
