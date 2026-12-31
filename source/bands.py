"""Raster splits during Exit. Each entry gives line, scroll, charset and palette."""

from .assembler import Asm

SCHEDULES = {
    1: "0:18 244:08",
    3: "0:16:-:053 53:06 82:16:-:018 228:06:-:553 241:-:-:053",
    5: "0:18 242:08",
    6: "0:00:-:361 86:17:-:161",
    8: "0:18:-:561 225:-:-:061 228:08",
    9: "0:15:0d:bc1 147:-:0b:85c 242:00:03:05c",
    10: "0:17 59:10 155:14 242:10",
    11: "0:17:61:bc1 147:-:63:85c 242:-:69:05c",
    12: "0:10:3d:9c3 106:17:-:9ce 132:-:-:5c6 160:-:39:c95 242:07:33:095",
    15: "0:07:1b 58:10:19 98:-:09 100:-:0b 146:00 155:14:09 196:-:0b 242:00",
    19: "0:17 60:10 156:14 242:10",
    20: "0:17:81:06f 125:11 192:-:-:062 242:08:87:061",
    24: "0:18 226:08",
    25: "0:17:21:eb5 164:-:-:3c0 177:-:25 241:-:-:6c0",
    27: "0:04:-:000 77:10:-:1ca",
    29: "0:17:31:8fe 82:-:-:bf8 228:07:33:0f8",
    30: "0:14:-:efc 98:17:-:5bf 234:-:-:0bf 239:04",
    32: "0:18:-:ceb 239:08:-:0eb",
    33: "0:18:-:ceb 230:08:-:0eb",
    34: "0:17:79:cbf 71:-:-:6be 242:-:75:0be",
    35: "0:13:05:eee 78:-:-:c9f 88:17 157:-:07:cbf 217:10:09:0bf",
    36: "0:17:87:cbf 74:10:-:cba 85:17:95:f98 236:07:87:098",
    37: "0:17:03:0f2 86:-:05:89d 94:-:-:39d 118:-:-:99d 133:-:-:ecf 157:-:-:5bf 214:10:03:000",
}
SCHEDULES[4] = SCHEDULES[3]
SCHEDULES[7] = SCHEDULES[6]
SCHEDULES[22] = SCHEDULES[20]


def emit(a, j):
    prev = {}
    for s in SCHEDULES[j].split():
        line, scroll, mem, pal = (s + "::-:-").split(":")[:4]
        if int(line):
            a.i("ldx", int(line) - 1).call("band_wait")
        for addr, val in [(0xD016, scroll), (0xD018, mem)] + [
            (0xD021 + i, c) for i, c in enumerate(pal)
        ]:
            if val in ("-", "") or prev.get(addr) == val:
                continue
            if addr == 0xD018 and (
                j == 29
                or (j in (9, 11, 12, 20, 22, 25) and int(line) < 240)
                or (j == 15 and int(line) >= 98 and int(line) < 240)
            ):
                # Preserve the native sprite pointer table during the visible panel interval.
                a.z("lda", 0x2B).i("and", 0xF0).i("ora", int(val, 16) & 15)
            elif j in (9, 11, 29) and addr == 0xD016 and line == "0":
                a.z("lda", 0x2C).i("and", 16).br("beq", "default" + str(j))
                a.z("lda", 0x2C).go("scroll" + str(j))
                a.label("default" + str(j)).i("lda", int(val, 16)).label("scroll" + str(j))
            elif j == 36 and addr == 0xD016 and line == "85":
                # Mirror the native track's scroll formula at $1220.
                a.call("track_scroll").e("nop")
            elif j == 36 and addr == 0xD018 and line == "85":
                a.z("lda", 0x45)
            else:
                a.i("lda", int(val, 16))
            a.a("sta", addr)
            prev[addr] = val
    a.ret()


def wait(a):
    a.label("band_wait").a("bit", 0xD011).br("bmi", "band_end")
    a.a("cpx", 0xD012).br("beq", "band_end").br("bcs", "band_wait")
    a.label("band_end").ret()


def build(sites):
    a = Asm(0x8110)
    a.label("detect").e("tsx")
    # Schedule IDs follow the event order within each game.
    for g, key, start in [(1, "SG1", 1), (2, "SG2", 9), (3, "WG", 17), (4, "WOG", 24)]:
        a.a("lda", 0xDFF9).i("cmp", g).br("beq", "game" + key).go("skip" + key)
        a.label("game" + key)
        for j, (idx, siteset) in enumerate(sites[key].items(), start):
            if j not in SCHEDULES:
                continue
            for _, __, adr in siteset:
                label = "skip" + key + "_" + str(idx) + "_" + str(adr)
                a.x("lda", 0x111).i("cmp", (adr + 2) >> 8).br("bne", label)
                a.x("lda", 0x110).i("cmp", (adr + 2) & 255).br("bne", label)
                a.i("lda", j).ret()
                a.label(label)
        a.i("lda", 0).ret().label("skip" + key)
    a.i("lda", 0).ret()
    a.label("bands").z("lda", 0x2A)
    for j in sorted(SCHEDULES):
        if j >= 32:
            continue
        a.i("cmp", j).br("bne", "next" + str(j)).go("run" + str(j)).label("next" + str(j))
    a.ret()
    for j in sorted(SCHEDULES):
        if j < 32:
            a.label("run" + str(j))
            emit(a, j)
    wait(a)
    assert a.pc < 0x9000, hex(a.pc)
    return a
