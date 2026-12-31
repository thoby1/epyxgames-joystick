"""California Games uses bank 47. Keep the CIA2 Timer A interrupt pending
to preserve the native NMI lock until Exit is confirmed.
"""

from . import bands, overlay
from .assembler import Asm

JUMP = 0x02A7
BEGIN = JUMP
TICK = JUMP + 3
ACCEPT = JUMP + 6
FINISH = JUMP + 9
QUIT = JUMP + 12
SCRATCH = 0x021C
BACK = SCRATCH
REG_BACK = BACK + 64
PTR_BACK = REG_BACK + 10
FLAG = PTR_BACK + 1
BANK = FLAG + 1
PAGE = BANK + 1
PTR = PAGE + 1
TMP = PTR + 1
NEXT = TMP + 1
STEP = NEXT + 1
STAGE = STEP + 1
OLD_BORDER = STAGE + 1
SCREEN_HI = OLD_BORDER + 1
OP = SCREEN_HI + 1
RAM = 0x036E
ART = 0x9000
HOLD = ART
RELEASE = HOLD + 128
PROGRESS = RELEASE + 128
PAGES = PROGRESS + 42
REGS = PAGES + 12
SOURCE_BANK = 47
# Borrow only empty RAM and clear it again when restoring the sprites.
REG_BACK2 = 0x0272
PTR_BACK2 = 0x0276
BACK2_RANGES = ((64, 114, 0x02E2), (114, 126, 0x0334), (126, 128, 0x0292))


def art_data():
    return (
        overlay.art()
        + overlay.art(True)
        + b"".join(overlay.progress_row(i, 0) + overlay.progress_row(i, 1) for i in range(7))
        + bytes(overlay.PAGES)
        + bytes(overlay.REGS)
    )


# RAM trampolines execute outside every cartridge window. All backup reads
# and writes use native RAM even at $A000/$D000/$E000.


def tramp(rom=None, known_check=0, known_load=0):
    a = Asm(RAM)
    for i, n in enumerate(("begin", "tick", "accept", "finish")):
        a.label(n)
        if n == "tick":
            a.a("lda", FLAG).i("cmp", 1).br("bne", "return")
        a.i("lda", i).br("bne" if i else "beq", "dispatch")
    a.label("dispatch").a("sta", OP).e("tya").e("pha").a("ldy", OP).y("lda", "lo")
    a.a("sta", "call_lo").y("lda", "hi").a("sta", "call_hi").e("pla").e("tay")
    # Native CIA2 NMI is already asserted and intentionally not acknowledged.
    # Do not access the CIA2 ICR or change the mask while borrowing ROM.
    a.z("lda", 1).e("pha").i("lda", 0x37).z("sta", 1).i("lda", SOURCE_BANK)
    a.a("sta", 0xDE00).i("lda", 7).a("sta", 0xDE02)
    a.label("call").call(0x8000)
    a.i("lda", 4).a("sta", 0xDE02).i("lda", 0).a("sta", 0xDE00).e("pla").z("sta", 1)
    a.label("return").ret()
    a.label("read").call("native")
    a.label("read_op").y("lda", 0xFF00).e("pha").go("mapped")
    a.label("write").e("pha").call("native").e("pla")
    a.label("write_op").y("sta", 0xFF00).e("pha")
    a.label("mapped").i("lda", 0x37).z("sta", 1).i("lda", 7).a("sta", 0xDE02).e("pla")
    a.ret()
    a.label("native").i("lda", 4).a("sta", 0xDE02).i("lda", 0x34).z("sta", 1).ret()
    labels = ("begin", "tick", "accept", "finish")
    a.label("lo").d([rom.labels[n] & 255 for n in labels] if rom else bytes(4))
    a.label("hi").d([rom.labels[n] >> 8 for n in labels] if rom else bytes(4))
    # The preceding native LDA #constant / STA $DC00 means the accumulator
    # is an authoritative CIA1 latch. Preserve it across a mux check and
    # restore it immediately before the original PB load.
    a.label("known_pa").e("pha").call(known_check).e("pla").a("sta", 0xDC00).go(known_load)
    for n in ("call", "read_op", "write_op"):
        a.labels[n + "_lo"] = a.labels[n] + 1
        a.labels[n + "_hi"] = a.labels[n] + 2
    return a


def code():
    r = tramp()
    a = Asm(0x8000)

    def save():
        a.e("txa").e("pha").e("tya").e("pha")

    def restore():
        a.e("pla").e("tay").e("pla").e("tax").ret()

    def reg(addr, value, op=None):
        if op:
            a.a("lda", addr).i(op, value)
        else:
            a.i("lda", value)
        a.a("sta", addr)

    def ptr_hi():
        a.a("sta", r.labels["read_op_hi"]).a("sta", r.labels["write_op_hi"])

    def ptr_lo(value):
        a.i("lda", value).a("sta", r.labels["read_op_lo"])
        a.a("sta", r.labels["write_op_lo"])

    def zero_check(addr, n, suffix):
        a.i("ldy", n - 1)
        a.label("check_zero" + suffix).y("lda", addr).br("beq", "zero_ok" + suffix)
        a.go("fallback")
        a.label("zero_ok" + suffix).e("dey").br("bpl", "check_zero" + suffix)

    def zero_clear(addr, n, suffix):
        a.i("lda", 0).i("ldy", n - 1)
        a.label("clear_zero" + suffix).y("sta", addr).e("dey")
        a.br("bpl", "clear_zero" + suffix)

    def backup_rw(op, done, suffix):
        # Y spans the 128 pattern bytes. Indexed bounds select the guarded ranges.
        a.i("cpy", 64).br("bcs", "high" + suffix).y(op, BACK).go(done)
        a.label("high" + suffix)
        for index, (lo, hi, addr) in enumerate(BACK2_RANGES):
            if index < len(BACK2_RANGES) - 1:
                a.i("cpy", hi).br("bcs", "split" + suffix + str(index))
            a.y(op, addr - lo).go(done)
            if index < len(BACK2_RANGES) - 1:
                a.label("split" + suffix + str(index))

    def reg_rw(op, done, suffix):
        a.i("cpy", 10).br("bcs", "high_reg" + suffix).y(op, REG_BACK).go(done)
        a.label("high_reg" + suffix).y(op, REG_BACK2 - 10).go(done)

    a.label("begin")
    save()
    a.i("lda", 0).a("sta", STAGE)
    a.i("cpx", 151).br("bne", "ntsc").i("lda", 25).br("bne", "step")
    a.label("ntsc").i("lda", 30)
    a.label("step").a("sta", STEP).e("txa").e("sec").a("sbc", STEP).a("sta", NEXT)
    a.a("lda", 0xD011).i("and", 0x10).br("bne", "visible").go("fallback")
    a.label("visible")
    zero_check(REG_BACK2, 5, "regs")
    for ix, (lo, hi, addr) in enumerate(BACK2_RANGES):
        zero_check(addr, hi - lo, str(ix))
    a.a("lda", 0xDD00).i("eor", 3).i("and", 3)
    for _ in range(6):
        a.e("asl", "acc")
    a.a("sta", BANK)
    a.call("panel_screen").i("and", 0xF0).e("lsr", "acc").e("lsr", "acc").e("clc")
    a.i("adc", 3).a("ora", BANK).a("sta", SCREEN_HI)
    ptr_hi()
    ptr_lo(0xF8)
    a.i("ldx", 255)
    a.label("next").e("inx")
    a.label("select").x("lda", PAGES).i("cmp", 255).br("bne", "candidate")
    a.go("fallback")
    a.label("candidate").a("sta", PAGE).call("panel_screen").i("and", 0xF0)
    a.e("lsr", "acc").e("lsr", "acc").a("cmp", PAGE).br("beq", "next")
    a.a("lda", 0xD011).i("and", 32).br("beq", "text")
    a.call("panel_screen").i("and", 8).e("asl", "acc").e("asl", "acc").a("sta", TMP)
    a.a("lda", PAGE).i("and", 32).a("cmp", TMP).br("beq", "next")
    a.go("check")
    a.label("text").call("panel_screen").i("and", 14).e("asl", "acc").e("asl", "acc")
    a.a("sta", TMP).a("lda", PAGE).i("and", 0x38).a("cmp", TMP).br("beq", "next")
    a.label("check").a("lda", PAGE).e("asl", "acc").e("asl", "acc").a("sta", PTR)
    a.i("ldy", 7)
    a.label("used").call(r.labels["read"]).i("and", 0xFE).a("cmp", PTR)
    a.br("beq", "next").e("dey").br("bpl", "used")
    a.label("chosen").i("ldy", 0).call(r.labels["read"]).a("sta", PTR_BACK)
    a.a("lda", PTR).call(r.labels["write"])
    a.e("iny").call(r.labels["read"]).a("sta", PTR_BACK2).a("lda", PTR).i("ora", 1)
    a.call(r.labels["write"])
    a.a("lda", PAGE).a("ora", BANK)
    ptr_hi()
    ptr_lo(0)
    a.i("ldy", 127).label("backup").call(r.labels["read"])
    backup_rw("sta", "backup_next", "save")
    a.label("backup_next").y("lda", HOLD).call(r.labels["write"]).e("dey")
    a.br("bpl", "backup")
    a.i("ldy", len(overlay.REGS) - 1)
    a.label("save_regs").y("lda", REGS).e("tax").x("lda", 0xD000)
    reg_rw("sta", "save_next", "save")
    a.label("save_next").e("dey").br("bpl", "save_regs")
    reg(0xD000, 136)
    reg(0xD001, 128)
    reg(0xD002, 184)
    reg(0xD003, 128)
    for p in (0xD010, 0xD01B):
        reg(p, 0xFC, "and")
    for p in (0xD017, 0xD01D, 0xD015, 0xD01C):
        reg(p, 3, "ora")
    for p, v in [(0xD025, 0), (0xD026, 7), (0xD027, 1), (0xD028, 1)]:
        reg(p, v)
    a.i("lda", 1).a("sta", FLAG).go("done")
    a.label("fallback").a("lda", 0xD020).a("sta", OLD_BORDER).i("lda", 7)
    a.a("sta", 0xD020).i("lda", 2).a("sta", FLAG)
    a.label("done")
    restore()
    a.label("tick")
    save()
    a.a("cpx", NEXT).br("beq", "progress").go("draw_frame")
    a.label("progress").a("lda", NEXT).e("sec").a("sbc", STEP).a("sta", NEXT)
    a.a("ldx", STAGE)
    for _ in range(6):
        a.e("inx")
    a.a("stx", STAGE)
    for side in (0, 1):
        for row in (16, 17, 18):
            a.i("ldy", side * 64 + 3 * row)
            for j in range(3):
                a.x("lda", PROGRESS + side * 3 + j).call(r.labels["write"])
                if j < 2:
                    a.e("iny")
    a.label("draw_frame").i("cpx", 0).br("bne", "frame_ready")
    a.label("sync_release").a("bit", 0xD011).br("bpl", "sync_release")
    a.label("wrap_release").a("bit", 0xD011).br("bmi", "wrap_release").label("frame_ready")
    regs = (0xD016, 0xD018, 0xD021, 0xD022, 0xD023)
    for addr in regs:
        a.a("lda", addr).e("pha")
    a.call("render_bands").i("ldx", 251).call("band_wait")
    for addr in reversed(regs):
        a.e("pla").a("sta", addr)
    a.go("done")
    a.label("render_bands").a("lda", 0x05A0)
    for j in range(32, 38):
        a.i("cmp", j - 31).br("bne", "skip" + str(j)).go("draw" + str(j)).label("skip" + str(j))
    a.ret()
    for j in range(32, 38):
        a.label("draw" + str(j))
        if j == 36:
            # BMX starts on a separate screen. Only the track uses $95 in the panel area.
            a.call("panel_screen").i("and", 0xF0).i("cmp", 0x90).br("beq", "track")
            a.ret()
            a.label("track")
        bands.emit(a, j)
    bands.wait(a)
    a.label("accept")
    save()
    a.a("lda", FLAG).i("cmp", 1).br("bne", "accept_border")
    a.i("ldy", 127)
    a.label("letgo").y("lda", RELEASE).call(r.labels["write"]).e("dey")
    a.br("bpl", "letgo").go("done")
    a.label("accept_border").i("lda", 5).a("sta", 0xD020).go("done")
    a.label("finish")
    save()
    a.a("lda", FLAG).i("cmp", 1).br("beq", "restore_sprites").go("finish_border")
    a.label("restore_sprites").i("ldy", 127).label("restore_pattern")
    backup_rw("lda", "restore_next", "restore")
    a.label("restore_next").call(r.labels["write"]).e("dey").br("bpl", "restore_pattern")
    a.a("lda", SCREEN_HI)
    ptr_hi()
    ptr_lo(0xF8)
    a.i("ldy", 0).a("lda", PTR_BACK).call(r.labels["write"]).e("iny")
    a.a("lda", PTR_BACK2).call(r.labels["write"])
    a.i("ldy", len(overlay.REGS) - 1).label("restore_regs").y("lda", REGS).e("tax")
    reg_rw("lda", "restore_reg_next", "restore")
    a.label("restore_reg_next").x("sta", 0xD000).e("dey").br("bpl", "restore_regs")
    zero_clear(REG_BACK2, 5, "regs")
    for ix, (lo, hi, addr) in enumerate(BACK2_RANGES):
        zero_clear(addr, hi - lo, str(ix))
    a.go("clear")
    a.label("finish_border").a("lda", OLD_BORDER).a("sta", 0xD020)
    a.label("clear").i("lda", 0).a("sta", FLAG).go("done")
    # The BMX hook runs after the bottom split. $D018 then addresses
    # the footer, while the visible track reads its screen from $45.
    # Keep native registers intact and select the track's pointer table.
    a.label("panel_screen").a("lda", 0x05A0).i("cmp", 5).br("bne", "current_screen")
    a.z("lda", 0x45).i("and", 0xF0).i("cmp", 0x90).br("bne", "current_screen")
    a.z("lda", 0x45).ret()
    a.label("current_screen").a("lda", 0xD018).ret()
    a.label("track_scroll").z("lda", 0x3E).i("and", 7).i("eor", 0x17).ret()
    assert a.pc <= ART
    return a


def common(helper, cg_accept, r):
    b = Asm(JUMP)
    for label in ("begin", "tick", "accept", "finish"):
        b.go(r.labels[label])
    b.label("qualified").call(ACCEPT)
    b.i("lda", 0x2D).label("combine1").a("sta", helper.labels["combine"])
    b.label("release").call(TICK)
    b.label("release_sample").call(helper.labels["sample"]).br("beq", "release")
    b.label("blank").i("lda", 0).a("sta", 0xD015).a("sta", 0xD011).call(FINISH)
    b.label("unlock").i("lda", 0x7F).a("sta", 0xDD0D).a("lda", 0xDD0D).i("lda", 0x37)
    b.z("sta", 1)
    # FINISH returns through the RAM trampoline, which has already selected bank zero.
    b.i("lda", 7).a("sta", 0xDE02).go(cg_accept)
    assert b.pc <= 0x02E2
    return b
