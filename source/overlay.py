"""Save and restore the display around the two-sprite Exit prompt."""

from .assembler import Asm

BANK = 48
OVERLAY = 0x9000
DATA = 0x9600
FLAG = 0xDFF8
RETLO = 0xDFF7
TMP = 0xDFFA
COUNT = 0xDFFC
LIMIT = 0xDFFB
ZP = 0xFB
STATE = 0xDFF9
PROFILE = 0xDFF6


def ram_access():
    # Use zero page for the trampoline to leave stack space for both sprites.
    a = Asm(0x02)
    a.label("read").i("lda", 4).a("sta", 0xDE02).i("lda", 0x34).z("sta", 1)
    a.e("lda", "izy", 0xFD).e("pha").go("restore")
    a.label("write").e("pha").i("lda", 4).a("sta", 0xDE02).i("lda", 0x34).z("sta", 1)
    a.e("pla").e("sta", "izy", 0xFD).e("pha")
    a.label("restore").i("lda", 0x37).z("sta", 1).i("lda", 7).a("sta", 0xDE02).e("pla")
    a.ret()
    return a


# 24 logical columns; each multicolor pixel becomes 4 physical dots
# and each row becomes 2 dots. Solid black, white words, yellow accent.
FONT = {
    "H": ["101", "101", "111", "101", "101"],
    "O": ["111", "101", "101", "101", "111"],
    "L": ["100", "100", "100", "100", "111"],
    "D": ["110", "101", "101", "101", "110"],
    "T": ["111", "010", "010", "010", "010"],
    "E": ["111", "100", "110", "100", "111"],
    "X": ["101", "101", "010", "101", "101"],
    "I": ["1", "1", "1", "1", "1"],
    "G": ["111", "100", "101", "101", "111"],
    " ": ["0"] * 5,
}
PAGES = [4, 8, 12, 32, 36, 40, 44, 48, 52, 56, 60, 255]
REGS = [0, 1, 2, 3, 0x10, 0x15, 0x17, 0x1B, 0x1C, 0x1D, 0x25, 0x26, 0x27, 0x28]
VIC_REGS = REGS + [0x16, 0x18, 0x21, 0x22, 0x23]
# Native display profile identifiers; SG2 uses the scratch byte only in SG2.
HIGH_JUMP = 96
KAYAK = 132
LOG_ROLL = 192


def pixels(row):
    assert len(row) == 12
    return bytes(sum(v << (6 - 2 * i) for i, v in enumerate(row[x : x + 4])) for x in (0, 4, 8))


def progress_row(stage, side=0):
    n = (20 * stage) // 6
    row = [1, 2] + [3] * n + [1] * (20 - n) + [2, 1]
    return pixels(row[12 * side : 12 * (side + 1)])


def art(release=False):
    px = [[1] * 24 for _ in range(21)]

    def line(s, y):
        widths = [len(FONT[c][0]) for c in s]
        gaps = [0 if c == " " else 1 for c in s[:-1]] + [0]
        width = sum(widths) + sum(gaps)
        assert width <= 22, (s, width)
        x = (24 - width) // 2
        for i, c in enumerate(s):
            for yy, r in enumerate(FONT[c]):
                for xx, b in enumerate(r):
                    if b == "1":
                        px[y + yy][x + xx] = 2
            x += widths[i] + gaps[i]

    line("LET GO" if release else "HOLD", 2)
    line("TO EXIT", 9)
    px[0] = px[20] = [3] * 24
    px[15] = px[19] = [1] + [2] * 22 + [1]
    return b"".join(
        b"".join(
            progress_row(6 if release else 0, side)
            if 16 <= y <= 18
            else pixels(row[12 * side : 12 * (side + 1)])
            for y, row in enumerate(px)
        )
        + b"\0"
        for side in (0, 1)
    )


def graphics():
    a = Asm(DATA)
    a.label("hold").d(art())
    a.label("release").d(art(True))
    a.label("progress")
    for i in range(7):
        a.d(progress_row(i, 0) + progress_row(i, 1))
    a.label("pages").d(PAGES)
    a.label("regs").d(VIC_REGS)
    a.label("ram").d(ram_access().bytes())
    return a


def code(data):
    a = Asm(OVERLAY)
    r = ram_access()
    rs = data.labels

    def save_return():
        a.e("pla").a("sta", RETLO).e("pla").a("sta", FLAG)

    def put_return():
        a.a("lda", FLAG).e("pha").a("lda", RETLO).e("pha")

    def write_reg(addr, val, op=None):
        if op:
            a.a("lda", addr).i(op, val)
        else:
            a.i("lda", val)
        a.a("sta", addr)

    a.label("begin").e("tsx").i("cpx", 0xC8).br("bcs", "vis").go("fallback")
    a.label("vis").a("lda", 0xD011).i("and", 0x10).br("bne", "setup").go("fallback")
    a.label("setup")
    save_return()
    a.z("lda", 0x2A).e("pha").call(0x8110).z("sta", 0x2A)
    a.z("lda", 0x2B).e("pha").a("lda", 0xD018).z("sta", 0x2B)
    a.z("lda", 0x2C).e("pha").a("lda", 0xD016).z("sta", 0x2C)
    a.i("ldx", 0)
    a.label("save_zp").e("lda", "zpx", ZP).e("pha").e("inx").i("cpx", 4)
    a.br("bne", "save_zp")
    a.i("ldx", 0)
    a.label("save_ram").x("lda", r.org).e("pha").x("lda", rs["ram"]).x("sta", r.org)
    a.e("inx").i("cpx", len(r.bytes())).br("bne", "save_ram")
    a.i("ldy", 0)
    a.label("save_reg").y("lda", rs["regs"]).e("tax").x("lda", 0xD000).e("pha").e("iny")
    a.i("cpy", len(VIC_REGS)).br("bne", "save_reg")
    a.a("lda", 0xDD00).i("eor", 3).i("and", 3)
    for _ in range(6):
        a.e("asl", "acc")
    a.z("sta", 0xFB)
    # Pick a page for 2 x 64-byte patterns outside screen and glyph/bitmap
    # memory; neither pointer may already be referenced by any native sprite.
    a.i("ldx", 0).z("lda", 0x2A).br("beq", "select").i("cmp", 9)
    a.br("beq", "select").a("lda", 0xD011).i("and", 32)
    a.br("bne", "select").i("ldx", 7)
    a.label("select").x("lda", rs["pages"]).i("cmp", 255).br("bne", "candidate")
    a.go("no_room")
    a.label("candidate").z("sta", 0xFC)
    # A split screen can use additional glyph banks even while the CPU is
    # paused. Exclude all those banks, not only the current D018 setting.
    a.call("profile").i("cmp", LOG_ROLL).br("beq", "logroll_page")
    a.i("cmp", HIGH_JUMP).br("beq", "highjump_page").i("cmp", KAYAK)
    a.br("bne", "standard_page")
    a.z("lda", 0xFC).i("and", 0x38).br("beq", "reject_profile")
    a.i("cmp", 0x20).br("beq", "reject_profile").go("standard_page")
    a.label("logroll_page").z("lda", 0xFC).i("and", 0x38).i("cmp", 0x30)
    a.br("beq", "reject_profile").i("cmp", 0x38).br("beq", "reject_profile")
    a.go("standard_page")
    a.label("highjump_page").z("lda", 0xFC).i("and", 0x38).i("cmp", 0x20)
    a.br("beq", "reject_profile").i("cmp", 0x28).br("beq", "reject_profile")
    a.i("cmp", 0x30).br("bne", "standard_page")
    a.label("reject_profile").go("next")
    a.label("standard_page").a("lda", 0xD018).i("and", 0xF0).e("lsr", "acc")
    a.e("lsr", "acc").z("cmp", 0xFC).br("beq", "next")
    a.a("lda", 0xD011).i("and", 0x20).br("beq", "text")
    a.a("lda", 0xD018).i("and", 8).e("asl", "acc").e("asl", "acc").a("sta", TMP)
    a.z("lda", 0xFC).i("and", 0x20).a("cmp", TMP).br("beq", "next")
    a.go("check_ptr")
    a.label("text").a("lda", 0xD018).i("and", 14).e("asl", "acc").e("asl", "acc")
    a.a("sta", TMP).z("lda", 0xFC).i("and", 0x38).a("cmp", TMP).br("beq", "next")
    a.label("check_ptr").call("screen_ptr").z("lda", 0xFC).e("asl", "acc")
    a.e("asl", "acc").a("sta", TMP).i("ldy", 7)
    a.label("used").call(r.labels["read"]).i("and", 0xFE).a("cmp", TMP)
    a.br("beq", "next").e("dey").br("bpl", "used").go("chosen")
    a.label("next").e("inx").go("select")
    a.label("chosen").i("ldy", 0).call(r.labels["read"]).e("pha").a("lda", TMP)
    a.call(r.labels["write"])
    a.e("iny").call(r.labels["read"]).e("pha").a("lda", TMP).i("ora", 1)
    a.call(r.labels["write"])
    a.call("pattern_ptr").i("ldy", 0)
    a.label("backup").call(r.labels["read"]).e("pha").y("lda", rs["hold"])
    a.call(r.labels["write"]).e("iny").i("cpy", 128).br("bne", "backup")
    write_reg(0xD000, 136)
    write_reg(0xD001, 128)
    write_reg(0xD002, 184)
    write_reg(0xD003, 128)
    for addr in (0xD010, 0xD01B):
        write_reg(addr, 0xFC, "and")
    for addr in (0xD017, 0xD01D, 0xD015, 0xD01C):
        write_reg(addr, 3, "ora")
    for addr, v in [(0xD025, 0), (0xD026, 7), (0xD027, 1), (0xD028, 1)]:
        write_reg(addr, v)
    put_return()
    a.i("lda", 0x80).a("sta", FLAG).ret()
    a.label("screen_ptr").a("lda", 0xD018).i("and", 0xF0).e("lsr", "acc")
    a.e("lsr", "acc").e("clc").i("adc", 3).z("ora", 0xFB).z("sta", 0xFE).i("lda", 0xF8)
    a.z("sta", 0xFD).ret()
    a.label("pattern_ptr").z("lda", 0xFC).z("ora", 0xFB).z("sta", 0xFE).i("lda", 0)
    a.z("sta", 0xFD).ret()
    a.label("fallback").a("lda", 0xD020).i("and", 15).i("ora", 0x40).a("sta", FLAG)
    a.i("lda", 7).a("sta", 0xD020).ret()
    a.label("tick").a("lda", FLAG).br("bmi", "tick_active").ret().label("tick_active")
    a.a("lda", LIMIT).i("cmp", 151).br("bne", "ntsc")
    a.i("lda", 25).br("bne", "step")
    a.label("ntsc").i("lda", 30)
    a.label("step").a("sta", TMP)
    a.a("lda", COUNT).i("ldx", 0)
    a.label("divide").a("cmp", TMP).br("bcc", "stage")
    a.e("sec").a("sbc", TMP)
    for _ in range(6):
        a.e("inx")
    a.go("divide")
    # Copy the same bar row three times, each half into its own sprite.
    a.label("stage")
    for side in (0, 1):
        for row in (16, 17, 18):
            a.i("ldy", side * 64 + 3 * row)
            for j in range(3):
                a.x("lda", rs["progress"] + side * 3 + j).call(r.labels["write"])
                if j < 2:
                    a.e("iny")
    a.label("tick_done").ret()
    a.label("accept").a("lda", FLAG).br("bmi", "copy_release")
    a.br("beq", "accept_done").i("lda", 5).a("sta", 0xD020)
    a.ret()
    a.label("copy_release").i("ldy", 0)
    a.label("release_loop").y("lda", rs["release"]).call(r.labels["write"]).e("iny")
    a.i("cpy", 128).br("bne", "release_loop")
    a.label("accept_done").ret()
    a.label("finish").a("lda", FLAG).br("bmi", "restore_sprite")
    a.br("beq", "finish_done").i("and", 15).a("sta", 0xD020)
    a.i("lda", 0).a("sta", FLAG)
    a.label("finish_done").ret()
    a.label("restore_sprite")
    save_return()
    a.i("ldy", 127)
    a.label("restore_pattern").e("pla").call(r.labels["write"]).e("dey")
    a.br("bpl", "restore_pattern")
    a.z("lda", 0x2B).a("sta", 0xD018).call("screen_ptr").i("ldy", 1).e("pla")
    a.call(r.labels["write"]).e("dey").e("pla").call(r.labels["write"])
    a.go("restore_common")
    a.label("no_room")

    def cleanup(suffix):
        a.i("ldy", len(VIC_REGS) - 1)
        a.label("restore_regs" + suffix).y("lda", rs["regs"]).e("tax").e("pla")
        a.x("sta", 0xD000).e("dey").br("bpl", "restore_regs" + suffix)
        a.i("ldx", len(r.bytes()) - 1)
        a.label("restore_ram" + suffix).e("pla").x("sta", r.org).e("dex")
        a.br("bpl", "restore_ram" + suffix)
        a.i("ldx", 3)
        a.label("restore_zp" + suffix).e("pla").e("sta", "zpx", ZP).e("dex")
        a.br("bpl", "restore_zp" + suffix)
        a.e("pla").z("sta", 0x2C).e("pla").z("sta", 0x2B).e("pla").z("sta", 0x2A)

    cleanup("a")
    put_return()
    a.go("fallback")
    a.label("restore_common")
    cleanup("b")
    put_return()
    a.i("lda", 0).a("sta", FLAG).ret()
    # Identify the two SG2 modules with validated profiles using their native
    # caller. WOG profile identification below uses a resident routine
    # fingerprint instead; WOG owns this scratch byte for its own selectors.
    a.label("detect_profile").a("lda", STATE).i("cmp", 2).br("bne", "detected")
    a.i("lda", 0).a("sta", PROFILE).e("tsx").x("lda", 0x0110).i("cmp", 0x67)
    a.br("bne", "check_kayak1")
    a.x("lda", 0x010F).i("cmp", 0x71).br("bne", "detected")
    a.a("lda", 0xD016).i("and", 7).i("ora", HIGH_JUMP).br("bne", "store_profile")
    a.label("check_kayak1").i("cmp", 0x7A).br("bne", "check_kayak2")
    a.x("lda", 0x010F).i("cmp", 0xF8).br("beq", "set_kayak")
    a.ret()
    a.label("check_kayak2").ret()
    a.label("set_kayak").i("lda", KAYAK)
    a.label("store_profile").e("pha").a("lda", 0xD018).i("and", 0xF0).i("cmp", 0x20)
    a.br("beq", "profile_screen").e("pla").ret()
    a.label("profile_screen").e("pla").a("sta", PROFILE)
    a.label("detected").ret()
    a.label("sample_profile").a("lda", FLAG).br("bpl", "profile")
    a.z("lda", 0x2A).br("beq", "profile").ret()
    a.label("profile").a("lda", STATE).i("cmp", 4).br("bne", "sg2_profile")
    # Recognize the resident Log Rolling split routine by exact native opcode
    # fingerprints. Never store the profile in WOG's selector at $dff6.
    for addr, val in (
        (0x12DA, 0xA9),
        (0x12DB, 5),
        (0x12DC, 0x8D),
        (0x12DD, 0x21),
        (0x12DF, 0xA9),
        (0x12E0, 0xDF),
        (0x1296, 0x8D),
        (0x129A, 0xDD),
    ):
        a.a("lda", addr).i("cmp", val).br("bne", "no_profile")
    a.i("lda", LOG_ROLL).ret()
    a.label("sg2_profile").i("cmp", 2).br("bne", "no_profile")
    a.a("lda", PROFILE).i("cmp", KAYAK).br("beq", "profile_done")
    a.i("and", 0xF8).i("cmp", HIGH_JUMP).br("beq", "profile_done")
    a.label("no_profile").i("lda", 0).label("profile_done").ret()
    # Called once near the start of the frame, before visible bitmap lines.
    a.label("raster_top").a("lda", FLAG).br("bpl", "raster_done")
    a.call("profile").i("cmp", LOG_ROLL).br("beq", "logroll_top")
    a.i("cmp", HIGH_JUMP).br("beq", "highjump_top").i("cmp", KAYAK)
    a.br("bne", "raster_done")
    write_reg(0xD018, 0x21)
    a.ret()
    a.label("logroll_top")
    for addr, val in ((0xD018, 0xDF), (0xD021, 5), (0xD023, 11)):
        write_reg(addr, val)
    a.ret()
    a.label("highjump_top")
    for addr, val in ((0xD018, 0x29), (0xD021, 11), (0xD022, 12), (0xD023, 1)):
        write_reg(addr, val)
    a.a("lda", PROFILE).i("and", 7).i("ora", 0x10).a("sta", 0xD016)
    a.label("raster_done").ret()
    # Maintain native display splits while the native program remains
    # suspended. Caller then synchronises to the next frame boundary.
    # The target raster lines are shared by PAL and NTSC.
    a.label("raster_splits").a("lda", FLAG).br("bpl", "splits_done")
    a.z("lda", 0x2A).br("beq", "profile_splits").go(0x8100)
    a.label("profile_splits").call("profile").i("cmp", LOG_ROLL)
    a.br("beq", "logroll_splits").i("cmp", HIGH_JUMP)
    a.br("beq", "highjump_splits").i("cmp", KAYAK).br("bne", "splits_done")
    a.i("ldx", 231).call("wait_line")
    write_reg(0xD018, 0x29)
    a.ret()
    a.label("logroll_splits").i("ldx", 114).call("wait_line")
    for addr, val in ((0xD021, 6), (0xD023, 9)):
        write_reg(addr, val)
    a.i("ldx", 241).call("wait_line")
    for addr, val in ((0xD023, 11), (0xD018, 0xDD)):
        write_reg(addr, val)
    a.ret()
    a.label("highjump_splits").i("ldx", 146).call("wait_line")
    write_reg(0xD018, 0x2B)
    a.i("ldx", 147).call("wait_line")
    for addr, val in ((0xD023, 12), (0xD022, 1), (0xD021, 2)):
        write_reg(addr, val)
    a.i("ldx", 241).call("wait_line")
    for addr, val in ((0xD021, 0), (0xD018, 0x2D), (0xD016, 7)):
        write_reg(addr, val)
    a.label("splits_done").ret()
    # Do not wrap around on a late first iteration after setup. A full
    # correct schedule begins on the following frame.
    a.label("wait_line").a("bit", 0xD011).br("bmi", "line_done")
    a.a("cpx", 0xD012).br("beq", "line_done").br("bcs", "wait_line")
    a.label("line_done").ret()
    a.label("next_frame").call("raster_splits")
    a.label("sync_frame").a("bit", 0xD011).br("bmi", "sync_frame")
    a.label("next_high").a("bit", 0xD011).br("bpl", "next_high")
    a.label("next_low").a("bit", 0xD011).br("bmi", "next_low").call("raster_top").ret()
    return a
