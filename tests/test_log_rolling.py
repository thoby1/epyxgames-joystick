"""Check both fixed name fields during a sustained single Fire press in VICE."""

import argparse, struct, zlib, json, hashlib
from pathlib import Path
import vice as t


def names(path, region):
    data = path.read_bytes()
    pos, blocks = 8, []
    while pos < len(data):
        size, kind = struct.unpack_from(">I4s", data, pos)
        chunk = data[pos + 8 : pos + 8 + size]
        if kind == b"IHDR":
            w, h, depth, fmt = struct.unpack_from(">IIBB", chunk)
            assert (depth, fmt) == (8, 3) and w >= 456
        if kind == b"IDAT":
            blocks.append(chunk)
        pos += size + 12
    raw = zlib.decompress(b"".join(blocks))
    assert len(raw) == (w + 1) * h and not any(raw[:: w + 1])
    y = 242 if region == "pal" else 223
    return b"".join(
        raw[r * (w + 1) + 1 + x : r * (w + 1) + 1 + end]
        for r in range(y, y + 8)
        for x, end in [(136, 213), (330, 393)]
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--vice", required=True)
    parser.add_argument("--rom", type=Path, required=True)
    parser.add_argument("--region", choices=["pal", "ntsc"], default="pal")
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--video-driver", default="dummy")
    args = parser.parse_args()
    args.timeout, args.display, args.joy_driver = 45, False, "joystick"
    args.vice = str(Path(args.vice).resolve())
    rom = args.rom.read_bytes()
    assert t.sha(rom) == t.manifest()["sha256"]
    args.report.mkdir()
    event = next(e for e in t.CASES if e["id"] == 28)
    g = t.GAMES["WOG"]
    result = {"region": args.region, "sha256": hashlib.sha256(rom).hexdigest(), "ports": {}}
    for port in (1, 2):
        d = args.report / str(port)
        d.mkdir()
        with t.session(rom, args, d) as (m, *_):
            t.cassette(m, g)
            t.boot_game(m, "WOG", g)
            t.dispatch_event(m, "WOG", g, event, "practice")
            assert m.bounded(event["probes"], 50, pattern=(0, 16, 0, 4, 0, 8)) in event["probes"]
            m.clear()
            for mask in [0, 16, 16, 0, 4, 8, 4, 8, 4, 8, 4, 8] * 2 + [0]:
                m.joy(mask)
                m.advance(35000)
            m.screenshot(d / "before.png")
            ref = names(d / "before.png", args.region)
            assert len(set(ref)) > 1
            m.joy(16, port)
            bad = []
            for i in range(48):
                m.advance(22000)
                frame = d / f"{i:02}.png"
                m.screenshot(frame)
                if names(frame, args.region) != ref:
                    bad.append(i)
            m.clear()
            result["ports"][port] = {"samples": 48, "changed_names": bad}
    (args.report / "results.json").write_text(json.dumps(result, indent=2))
    print(result)
    raise SystemExit(int(any(x["changed_names"] for x in result["ports"].values())))
