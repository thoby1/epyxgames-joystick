"""Install joystick hooks, Exit detection and game-specific return paths."""

from . import bands, cg_overlay, overlay
from .assembler import Asm
from .cartridge import jmp, jsr
from .sites import SITES

OVERLAY_DATA = overlay.graphics()
OVERLAY_CODE = overlay.code(OVERLAY_DATA)
GAME = ("SG1", "SG2", "WG", "WOG", "CG")
# The cartridge I/O2 area stays mapped while the game switches banks.
IO = 0xDF7E
STATE = 0xDFF9
TMP = 0xDFFA
LIMIT = 0xDFFB
COUNT = 0xDFFC
SG1_CHOICE = 0xDFFE
MARK1 = TMP
MARK2 = LIMIT
MARK_GAME = COUNT
NATIVE_EXIT = 0x80B6
ROM_HOLD = 0xA080
CG_ACCEPT = 0xA240
GUARD = 0x8046
MASK = 0xDFF7
JOY_SAVE = 0xDFF4
MENU_GAME = 0xDFF5
MAGIC1 = 0x51
MAGIC2 = 0xD2
# Main module alternate result-screen input.
RESULT_POLLS = {"SG1": 0x139B, "SG2": 0x17F5, "WG": 0x17D4, "WOG": 0x1862}
MENU_CALLERS = (0x1699, 0x1AAB, 0x1A8A, 0x1B1B)
# These native sites have LDA #constant / STA $DC00 immediately before
# their input load. The saved original accumulator is the exact PA latch.
KNOWN_PA = {
    "SG2": {0xA498, 0xA4A5, 0x97F6, 0x9A9E},
    "WG": {0x63B2, 0x7904, 0x988B, 0x4ECC, 0x6CB6, 0x9EB0},
    "CG": {0x1607, 0x161D, 0x25AF, 0x25CD, 0xDE1, 0xDED, 0x1CE1, 0x1CF7, 0x1D0D, 0x1D23},
}
OPS = ("ad00dc", "ad01dc", "bd00dc", "b900dc", "ae00dc", "ae01dc")
MENUS = {
    "SG1": (1, 0x1759, "ad00dc"),
    "SG2": (0, 0x1B79, "ad00dc"),
    "WG": (0, 0x1B58, "ad00dc"),
    "WOG": (0, 0x1BE9, "ad00dc"),
    "CG": (0, 0x1DBF, "ad741b"),
}
# These events cannot afford a full ROM call on every single Fire read.
# With DDRA set to input the PA latch is invisible. Rowing and Cycling
# temporarily enable outputs with the keyboard column $FE selected.
MUX_EVENTS = {"SG1": (7, 8, 9), "SG2": (60, 120), "WOG": (8, 16, 20)}
PA_IDLE = {"SG1": 0x7F, "SG2": 0xFE, "WOG": 0xFF}


def io_helper(mux=False, raster=False):
    a = Asm(IO)
    for op in OPS[:2] if raster else OPS[:3] if mux else (*OPS, "ad741b"):
        a.label("op" + op).call("check").d(bytes.fromhex(op))
        a.ret()
    a.label("check").e("php").e("pha")
    if raster:
        # Leave the native display split alone. Poll near the top or in vblank.
        a.a("lda", 0xD012).i("cmp", 64).br("bcs", "return")
    a.a("lda", 0xDC00)
    if mux:
        # Quick port 2 rejection. Only sample port 1 with PA6 selected.
        # PB is already configured for input at the selected sites. Save
        # DDRA, retain PB Fire in carry and restore the native PA latch.
        a.i("and", 16).br("bne", "return").e("sei")
        a.a("lda", 0xDC02).e("pha")
        a.i("lda", 0xC0).a("sta", 0xDC02)
        a.i("lda", 0x40).a("sta", 0xDC00).a("lda", 0xDC01)
        for _ in range(4):
            a.e("asl", "acc")
        a.label("idle_pa").i("lda", 0x7F).a("sta", 0xDC00)
        a.e("pla").a("sta", 0xDC02).br("bcs", "return")
        a.label("timer_check").a("lda", 0xDD0E).e("lsr", "acc").br("bcs", "return")
    else:
        a.a("and", 0xDC01).i("and", 0x10).br("bne", "return")
        a.label("timer_check").a("lda", 0xDD0E).i("and", 1).br("bne", "return")
        a.e("sei")
    a.e("txa").e("pha").e("tya").e("pha").z("lda", 1).e("pha")
    a.i("lda", 0x37).z("sta", 1).i("lda", overlay.BANK).a("sta", 0xDE00).i("lda", 7)
    a.a("sta", 0xDE02).call(ROM_HOLD)
    a.i("lda", 4).a("sta", 0xDE02).e("pla").z("sta", 1)
    a.label("restore").e("pla").e("tay").e("pla").e("tax")
    a.label("return").e("pla").e("plp").ret()
    a.label("opad01dc_known_pa").call("check").a("lda", 0xDC01).ret()
    return a


MENU_RAM = 0xC9C0


# Native record-list and release-wait JSR return addresses, by title.
RECORD_CALLERS = (0x0EC6, 0x1274, 0x1248, 0x1342)
UP_CALLERS = (0x16F6, 0x1B02, 0x1AE1, 0x1B72)


def wait_buttons(a):
    # Take a mux reading with IRQs masked only for the sample. Restore both
    # DDRs and the port A latch. A saved press must not ground the next read.
    a.e("php").e("sei").a("lda", 0xDC02).e("pha").a("lda", 0xDC03).e("pha")
    a.a("lda", 0xDC00).i("ora", 16).e("pha")
    a.i("lda", 0xC0).a("sta", 0xDC02).i("lda", 0).a("sta", 0xDC03)
    a.i("lda", 0x40).a("sta", 0xDC00).a("lda", 0xDC01).e("pha")
    a.i("lda", 0x80).a("sta", 0xDC00).e("pla").a("and", 0xDC00).i("and", 16)
    a.a("sta", "released")
    a.e("pla").a("sta", 0xDC00).e("pla").a("sta", 0xDC03).e("pla").a("sta", 0xDC02).e("plp")
    a.a("lda", "released").ret().label("released").d([0])


def menu_route():
    a = Asm(0xCA70)
    a.e("php").e("txa").e("pha").e("tya").e("pha").e("tsx").label("game").i("ldy", 0)
    for name, target in [("records", "plain"), ("debounce", "wait")]:
        a.x("lda", 0x106).y("cmp", name + "_lo").br("bne", name + "_next")
        a.x("lda", 0x107).y("cmp", name + "_hi").br("beq", target).label(name + "_next")
    a.e("pla").e("tay").e("pla").e("tax").e("plp").go(0xC9C3)
    a.label("wait").call("sample").br("bne", "plain")
    a.e("pla").e("tay").e("pla").e("tax").e("plp").a("lda", 0xDC00).i("and", 0xEF).ret()
    a.label("plain").e("pla").e("tay").e("pla").e("tax").e("plp").a("lda", 0xDC00).ret()
    for name, values in [("records", RECORD_CALLERS), ("debounce", UP_CALLERS)]:
        a.label(name + "_lo").d([v & 255 for v in values])
        a.label(name + "_hi").d([v >> 8 for v in values])
    a.label("sample")
    wait_buttons(a)
    return a


def cg_info():
    a = Asm(0x3C10)
    # Bypass just the menu guard during the native High Scores display.
    a.label("records").i("lda", 0x60).a("sta", 0x3F3F).call("wait").i("lda", 0x2B)
    a.a("sta", 0x11A7).go(0x1F34)
    a.label("leave").call("wait").i("lda", 0x08).a("sta", 0x3F3F).i("lda", 0x2D)
    a.a("sta", 0x11A7).go(0x1DAC)
    a.label("wait").call("sample").br("beq", "wait").ret()
    a.label("sample")
    wait_buttons(a)
    return a


def menu_helper(game):
    a = Asm(MENU_RAM)
    # Native menu debounce requires two identical successive joystick reads.
    # A completed single-Fire grace period must supply both reads, even when
    # the physical button is already released. Result polls consume only once.
    a.label("opad00dc").go(0xCA70)
    if game == "SG1":
        a.a("lda", 0x087D).a("sta", JOY_SAVE)
    a.a("lda", "pending").br("beq", "scan")
    a.i("lda", 0).a("sta", "pending").a("lda", 0xDC00).i("and", 0xEF).ret()
    a.label("scan").call("check").a("lda", "mask_value").i("and", 0x10).br("bne", "read")
    a.i("lda", 1).a("sta", "pending").go("read")
    a.label("opad00dc_result").i("lda", 0).a("sta", "pending").call("check")
    a.label("read").a("lda", 0xDC00).label("mask").i("and", 0xFF).ret()
    a.labels["mask_value"] = a.labels["mask"] + 1
    a.label("check").e("php").e("pha").i("lda", 0xFF).a("sta", a.labels["mask"] + 1)
    a.a("lda", 0xDC00).a("and", 0xDC01).i("and", 0x10).br("bne", "return")
    a.a("lda", 0xDD0E).i("and", 1).br("bne", "return")
    a.e("sei").e("txa").e("pha").e("tya").e("pha").z("lda", 1).e("pha")
    a.i("ldx", 9)
    a.label("save").x("lda", 0xDFF5).x("sta", "shadow").e("dex").br("bpl", "save")
    a.i("lda", 0).a("sta", STATE).i("lda", GAME.index(game) + 1).a("sta", MENU_GAME)
    a.i("lda", 0x37).z("sta", 1).i("lda", overlay.BANK).a("sta", 0xDE00).i("lda", 7)
    a.a("sta", 0xDE02).call(ROM_HOLD).a("sta", a.labels["mask"] + 1)
    a.i("lda", 4).a("sta", 0xDE02).e("pla").z("sta", 1)
    a.i("ldx", 9)
    a.label("restore_io").x("lda", "shadow").x("sta", 0xDFF5).e("dex")
    a.br("bpl", "restore_io")
    a.label("restore").e("pla").e("tay").e("pla").e("tax")
    a.label("return").e("pla").e("plp").ret()
    a.label("shadow").d(bytes(10))
    a.label("pending").d([0])
    return a


CG_STATE = 0xDFFF


def cg_io_helper(menu=False):
    # Fast CIA mux without mapping the cartridge or masking CIA2 NMI.
    a = Asm(0x3F2A if menu else 0xDF79)
    for op in ("ad741b", "ad00dc", "ad01dc") if menu else ("ad00dc", "ad01dc"):
        a.label("op" + op).call("check").d(bytes.fromhex(op))
        a.ret()
    if not menu:
        a.labels["opbd00dc"] = a.labels["opad00dc"]
    # Port 2 is the confirmed native-visible trigger; the mux decides
    # whether either/both Fire inputs are actually asserted.
    a.label("check").e("php").a("lda", 0xDC00).i("and", 0x10)
    if menu:
        a.br("beq", "trigger").go("return").label("trigger")
    else:
        a.br("bne", "return")
    a.e("sei").e("txa").e("pha").a("lda", 0xDC02).e("pha").a("lda", 0xDC03).e("pha")
    a.a("lda", 0xDC00).i("ora", 0x10).e("pha")
    a.i("lda", 0xC0).a("sta", 0xDC02).i("lda", 0).a("sta", 0xDC03)
    if menu:
        a.call("sample").br("beq", "start_hold")
        # Only the native main menu's keyboard latch read may replay Enter.
        # Raw CIA input consumers (name editor, sponsor/flag screen, etc.)
        # must receive ordinary single Fire without delay or synthetic Return.
        a.e("tsx").x("lda", 0x0106).i("cmp", (a.labels["opad741b"] + 2) & 255)
        a.br("bne", "restore").i("lda", 0x10)
        # Native IRQ cannot update the Enter latch during the grace period.
        a.a("bit", 0xDC00).br("bne", "guard_init").i("lda", 13).a("sta", 0x1B74)
        a.label("guard_init").i("ldx", 13)
        a.label("guard").call("next_frame").call("sample").br("beq", "start_hold")
        a.e("dex").br("bne", "guard").go("restore")
    else:
        a.call("sample").br("bne", "restore")
    a.label("start_hold").i("ldx", 151).call(
        cg_overlay.BEGIN
    )  # region-dependent operand set by installer
    a.label("frame")
    if menu:
        a.call("next_frame")
    else:
        a.label("high").a("bit", 0xD011).br("bpl", "high")
        a.label("low").a("bit", 0xD011).br("bmi", "low")
    a.call("sample").br("bne", "cancel")
    a.label("tick").call(cg_overlay.TICK).e("dex").br("bne", "frame")
    a.label("accepted")
    if menu:
        # Match the saved return address to the root menu keyboard poll.
        a.e("tsx").x("lda", 0x0106).i("cmp", (a.labels["opad741b"] + 2) & 255)
        a.br("beq", "root_menu").i("lda", 5).br("bne", "save_state")
        a.label("root_menu").i("lda", 0)
        a.label("save_state").a("sta", STATE)
    else:
        a.i("lda", 5).a("sta", STATE)
    a.go(cg_overlay.QUIT)
    a.label("cancel").call(cg_overlay.FINISH)
    if menu:
        a.i("lda", 0x2D).a("sta", "combine")
        a.label("release").call("sample").br("beq", "release")
        a.i("lda", 0x0D).a("sta", "combine").i("lda", 0).a("sta", 0x1B74).a("sta", 0x3F28)
    a.label("restore").e("pla").a("sta", 0xDC00).e("pla").a("sta", 0xDC03).e("pla")
    a.a("sta", 0xDC02).e("pla").e("tax")
    a.label("return").e("plp").ret()
    a.label("sample").i("lda", 0x40).a("sta", 0xDC00).a("lda", 0xDC01).e("pha")
    a.i("lda", 0x80).a("sta", 0xDC00).e("pla")
    a.label("combine").a("ora", 0xDC00).i("and", 0x10).ret()
    if menu:
        a.label("next_frame")
        a.label("high").a("bit", 0xD011).br("bpl", "high")
        a.label("low").a("bit", 0xD011).br("bmi", "low")
        a.ret()
    return a


def cg_accepted(hold):
    a = Asm(CG_ACCEPT)
    a.go(0xBDE0)
    # Fixed active entry: state is set only once the native game is finished.
    while a.pc < CG_ACCEPT + 11:
        a.e("nop")
    a.label("active").i("lda", 5).a("sta", STATE)
    a.label("release").i("lda", 0x40).a("sta", 0xDC00).a("lda", 0xDC01).e("pha")
    a.i("lda", 0x80).a("sta", 0xDC00).e("pla").a("and", 0xDC00).i("and", 0x10)
    a.br("beq", "release")
    a.i("lda", 0).a("sta", MARK1).a("sta", MARK2)
    a.a("lda", STATE).br("beq", "restart").i("lda", MAGIC1)
    a.a("sta", MARK1).i("lda", MAGIC2).a("sta", MARK2).i("lda", 4).a("sta", MARK_GAME)
    a.go(0x9F15)
    a.label("restart").go(hold.labels["restart"])
    return a


def guard_code(hold):
    a = Asm(GUARD)
    a.label("fast").i("lda", 0x40).a("sta", 0xDC00).a("lda", 0xDC01).i("and", 0x10)
    a.a("sta", TMP)
    a.i("lda", 0x80).a("sta", 0xDC00).a("lda", 0xDC00).i("and", 0x10).e("clc")
    a.a("adc", TMP).ret()
    # Keep the menu entry at GUARD + 28.
    while a.pc < GUARD + 28:
        a.e("nop")
    assert a.pc == GUARD + 28, hex(a.pc)
    # Latch an isolated port-2 press from the initial fast sample as well.
    # A later chord cancels this mask in the existing cancellation path.
    a.label("menu").i("cmp", 0x10).br("bne", "sync").a("lda", TMP)
    a.br("beq", "sync").i("lda", 0xEF).a("sta", MASK)
    a.label("sync").a("bit", 0xD011).br("bmi", "sync")
    a.label("high").a("bit", 0xD011).br("bpl", "high")
    a.i("lda", 15).a("sta", LIMIT)
    a.label("region").a("bit", 0xD011).br("bpl", "first")
    a.a("lda", 0xD012).i("cmp", 0x20).br("bcc", "region")
    a.i("lda", 13).a("sta", LIMIT)
    a.label("first").call("fast").br("beq", "chord")
    a.label("loop").i("cmp", 0x20).br("beq", "single_done")
    # The menu reads port 2; simulate its tap if it was released during grace.
    a.a("lda", TMP).br("beq", "no_port2").i("lda", 0xEF).a("sta", MASK)
    a.label("no_port2").a("dec", LIMIT).br("beq", "single_done")
    a.call(hold.labels["next_frame"]).call("fast").br("bne", "loop")
    a.label("chord").i("lda", 0).ret()
    a.label("single_done").i("lda", 1).ret()
    return a


def hold_code(known_pa_return):
    a = Asm(ROM_HOLD)
    # Read the pins before and after switching direction so a held joystick
    # cannot leave a keyboard line grounded when we restore the CIA latch.
    a.a("lda", 0xDC02).e("pha").a("lda", 0xDC03).e("pha").a("lda", 0xDC00).e("pha")
    a.i("lda", 0xC0).a("sta", 0xDC02).i("lda", 0).a("sta", 0xDC03)
    a.i("lda", 0x80).a("sta", 0xDC00).a("lda", 0xDC00).i("eor", 0xFF).i("and", 0x1F)
    a.a("sta", TMP)
    a.e("pla").a("ora", TMP).e("pha")
    # Dedicated wrapper return address identifies an immediately preceding
    # native PA write. Reconstruct its exact latch even if a physical
    # direction grounds the very same selected keyboard line.
    a.e("tsx").x("lda", 0x010B).i("cmp", known_pa_return & 255).br("bne", "pa_saved")
    # A menu return at $C9EC shares the low byte of the IO2 return.
    # X still indexes the outer stack, so validate its page before using A.
    a.call(0x9DE7).e("nop").e("nop").label("pa_saved")
    a.call(OVERLAY_CODE.labels["detect_profile"]).i("lda", 0).a("sta", overlay.FLAG)
    a.i("lda", 0xFF).a("sta", MASK)
    a.call(GUARD).br("beq", "measure").e("tax")
    a.a("lda", STATE).br("beq", "guard_menu").go("restore_cia")
    a.label("guard_menu").e("txa").call(GUARD + 28).br("beq", "measure").go("restore_cia")
    # Find actual PAL/NTSC raster geometry independently of game-owned $02A6.
    a.label("measure").a("bit", 0xD011).br("bmi", "measure")
    a.label("high").a("bit", 0xD011).br("bpl", "high")
    a.i("lda", 181).a("sta", LIMIT)
    a.label("region").a("bit", 0xD011).br("bpl", "start_frame")
    a.a("lda", 0xD012).i("cmp", 0x20).br("bcc", "region")
    a.i("lda", 151).a("sta", LIMIT)
    a.label("low").a("bit", 0xD011).br("bmi", "low")
    a.label("start_frame").call("sample").br("beq", "start_hold").go("cancel")
    a.label("start_hold").i("lda", 0).a("sta", COUNT).call(OVERLAY_CODE.labels["begin"])
    a.label("frame").call("next_frame").call("sample").br("beq", "tick").go("cancel")
    a.label("tick").a("inc", COUNT).call(OVERLAY_CODE.labels["tick"]).a("lda", COUNT)
    a.a("cmp", LIMIT).br("bcc", "frame")
    # Wait for both buttons to clear before passing control to a menu.
    a.label("accepted").call(OVERLAY_CODE.labels["accept"])
    a.label("release_wait").call("next_frame").call("sample").i("cmp", 0x20)
    a.br("bne", "release_wait").call(OVERLAY_CODE.labels["finish"])
    a.i("lda", 0).a("sta", MARK1).a("sta", MARK2)
    a.a("lda", STATE).br("bne", "game_marker")
    a.a("lda", MENU_GAME).br("beq", "restart").i("cmp", 5)
    a.br("bcs", "restart").e("sec").i("sbc", 1).e("tay")
    a.e("tsx").x("lda", 0x010D).y("cmp", "poll_lo").br("bne", "menu_as_active")
    a.x("lda", 0x010E).y("cmp", "poll_hi").br("bne", "menu_as_active")
    a.x("lda", 0x010F).y("cmp", "caller_lo").br("bne", "menu_as_active")
    a.x("lda", 0x0110).y("cmp", "caller_hi").br("beq", "restart")
    a.label("menu_as_active").e("tya").e("clc").i("adc", 1)
    a.label("game_marker").e("sec").i("sbc", 1).a("sta", MARK_GAME)
    a.i("lda", MAGIC1).a("sta", MARK1).i("lda", MAGIC2).a("sta", MARK2).go(NATIVE_EXIT)
    # Stop the CIA timers and clear pending interrupts before restarting EasyFlash.
    a.label("restart").e("sei").e("cld").i("lda", 0x37).z("sta", 1).i("lda", 0x2F)
    a.z("sta", 0)
    a.i("lda", 0x7F).a("sta", 0xDC0D).a("sta", 0xDD0D).a("lda", 0xDC0D).a("lda", 0xDD0D)
    a.i("lda", 0).a("sta", 0xD01A).a("sta", 0xDC0E).a("sta", 0xDC0F).a("sta", 0xDD0E)
    a.a("sta", 0xDD0F).a("sta", 0xDE00)
    a.i("lda", 0x0F).a("sta", 0xD019)
    a.i("ldx", 7)
    a.label("copy_tail").x("lda", "tail").x("sta", IO).e("dex").br("bpl", "copy_tail")
    a.go(IO)
    # Short chord: leave game alive. In the menu, suppress residual Fire until
    # both inputs are released, preventing an unintended ordinary menu choice.
    a.label("cancel").call(OVERLAY_CODE.labels["finish"]).i("lda", 0xFF).a("sta", MASK)
    a.a("lda", STATE).br("bne", "restore_cia")
    a.label("menu_release").call("sample").i("cmp", 0x20).br("bne", "menu_release")
    a.label("restore_cia").e("pla").a("sta", 0xDC00).e("pla").a("sta", 0xDC03).e("pla")
    a.a("sta", 0xDC02).go(0x9D8A)
    a.label("next_frame").go(OVERLAY_CODE.labels["next_frame"])
    a.label("sample").call(OVERLAY_CODE.labels["sample_profile"]).i("cmp", 0)
    a.br("beq", "sample_settled").go(GUARD)
    a.label("sample_settled").i("lda", 0x40).a("sta", 0xDC00).call("settle")
    a.a("lda", 0xDC01).i("and", 0x10).a("sta", TMP)
    a.i("lda", 0x80).a("sta", 0xDC00).call("settle").a("lda", 0xDC00).i("and", 0x10)
    a.e("clc").a("adc", TMP).ret()
    a.label("settle").i("ldy", 4)
    a.label("wait_outer").i("ldx", 0)
    a.label("wait_inner").e("dex").br("bne", "wait_inner")
    a.e("dey").br("bne", "wait_outer").ret()
    a.label("tail").d(bytes.fromhex("a9058d02de4c00e0"))
    polls = [MENUS[g][1] + 2 for g in GAME[:4]]
    a.label("poll_lo").d([v & 255 for v in polls])
    a.label("poll_hi").d([v >> 8 for v in polls])
    a.label("caller_lo").d([v & 255 for v in MENU_CALLERS])
    a.label("caller_hi").d([v >> 8 for v in MENU_CALLERS])
    return a


def install(cart):
    room = cart.fill
    io = io_helper()
    raster = io_helper(mux=True, raster=True)
    mux = io_helper(mux=True)
    assert raster.labels["idle_pa"] == mux.labels["idle_pa"]
    assert mux.labels["opad01dc_known_pa"] == io.labels["opad01dc_known_pa"], (
        mux.labels,
        io.labels,
    )
    assert mux.pc == io.pc
    assert io.pc <= STATE
    hold = hold_code(io.labels["opad01dc_known_pa"] + 2)
    pa = Asm(0x9DE7)
    pa.x("lda", 0x010C).i("cmp", io.labels["opad01dc_known_pa"] >> 8).br("bne", "done")
    pa.x("lda", 0x0109).x("sta", 0x0101).label("done").ret()
    for bank in (0, overlay.BANK):
        room(bank, pa.org, pa.bytes())
    hb = hold.bytes()
    assert hold.pc <= CG_ACCEPT
    room(0, ROM_HOLD, hb)
    guard = guard_code(hold)
    room(0, GUARD, guard.bytes())
    band = bands.build(SITES)
    room(overlay.BANK, band.org, band.bytes())
    room(overlay.BANK, 0x8100, jmp(band.labels["bands"]))
    room(overlay.BANK, OVERLAY_CODE.org, OVERLAY_CODE.bytes())
    room(overlay.BANK, OVERLAY_DATA.org, OVERLAY_DATA.bytes())
    room(overlay.BANK, hold.org, hb)
    room(overlay.BANK, guard.org, guard.bytes())
    bridge = Asm(0x9D8A)
    bridge.i("lda", 0).a("sta", 0xDE00).a("lda", MASK).ret()
    for bank in (0, overlay.BANK):
        room(bank, bridge.org, bridge.bytes())
    cgs = {level: cg_io_helper(level == 0) for level in (0, 1)}
    for level, helper in cgs.items():
        assert helper.pc <= (0x4000 if level == 0 else CG_STATE)
    cga = cg_accepted(hold)
    room(0, CG_ACCEPT, cga.bytes())
    install_california_return(cart, cga)
    sw = install_swimming(cart, raster, mux)
    cov_install, cov_ram = install_california_overlay(cart, cgs)
    install_game_return(cart, hold)
    install_dispatchers(cart, io, mux, raster, cga, cgs, sw, cov_install, cov_ram)


def install_california_return(cart, cga):
    room = cart.fill
    # After both Fire buttons are released, blank before changing VIC banks.
    # Use the existing installer and menu entry at $06AE. Only the loader
    # and decompression are replaced. IO2 executes while switching banks.
    tail = Asm(0xDF79)
    tail.i("lda", 49).a("sta", 0xDE00).i("ldx", 0)
    tail.label("page").x("lda", 0x8000).x("sta", 0x0A00).e("inx").br("bne", "page")
    tail.a("inc", tail.labels["page"] + 5).a("inc", tail.labels["page"] + 2)
    tail.a("lda", tail.labels["page"] + 2).i("cmp", 0xC0).br("bcc", "next")
    tail.i("lda", 0x80).a("sta", tail.labels["page"] + 2)
    tail.a("inc", "bank").label("select").i("lda", 49).a("sta", 0xDE00)
    tail.labels["bank"] = tail.labels["select"] + 1
    tail.label("next").a("lda", tail.labels["page"] + 5).i("cmp", 0xCB).br("bne", "page")
    tail.label("final").x("lda", 0x8100).x("sta", 0xCB00).e("inx").i("cpx", 0xF5)
    tail.br("bne", "final")
    tail.i("lda", 0).a("sta", 0xDE00).i("lda", 4).a("sta", 0xDE02).i("lda", 0x35).z("sta", 1)
    tail.call(0x0715).go(0x06AE)
    assert tail.pc <= STATE
    quick = Asm(0x9F15)
    quick.e("sei").e("cld").i("lda", 0)
    for dest in (
        0xD011,
        0xD015,
        0xD020,
        0xD021,
        0xD01A,
        0xD418,
        0xDC0E,
        0xDC0F,
        0xDD0E,
        0xDD0F,
        0xDC02,
        0xDC03,
    ):
        quick.a("sta", dest)
    quick.a("lda", STATE).br("beq", "fallback")
    quick.a("lda", 0x06AE).i("cmp", 0xA9).br("bne", "fallback")
    quick.a("lda", 0x06BC).i("cmp", 0x4C).br("bne", "fallback")
    quick.go(0xBE77)
    quick.label("fallback").go(cga.labels["restart"])
    quick.label("data").d(tail.bytes())
    assert quick.pc <= 0x9FCC, hex(quick.pc)
    room(0, quick.org, quick.bytes())
    prep = Asm(0xBE77)
    prep.i("lda", 8).a("sta", 0xDD0F).a("sta", 0xDC0F)
    prep.i("lda", 0x7F).a("sta", 0xDC0D).a("lda", 0xDC0D).i("lda", 15).a("sta", 0xD019)
    prep.i("ldx", 0xFF).e("txs").i("lda", 0)
    prep.a("sta", 0x05A0).label("clear").x("sta", 0x0800).e("dex").br("bne", "clear")
    prep.a("sta", 0x0800).a("sta", 0x05FE).a("sta", 0x09FE).i("lda", 0x76).a("sta", 0x05FF)
    prep.a("sta", 0x09FF).i("lda", 0x30).a("sta", 0x05A1)
    prep.i("ldx", len(tail.bytes()) - 1)
    prep.label("copy").x("lda", quick.labels["data"]).x("sta", tail.org).e("dex")
    prep.br("bpl", "copy").go(tail.org)
    assert prep.pc <= 0xBED3
    room(0, prep.org, prep.bytes())
    # A native IRQ can start the hold inside the root menu's input read.
    # At final release inspect live stack entries, including nested IRQs,
    # for the return address of the root menu's JSR at $1f02.
    root = Asm(0xBDE0)
    root.a("lda", 0x05A0).br("bne", "resume").e("tsx")
    root.label("scan").e("inx").br("beq", "resume").i("cpx", 0xFF).br("beq", "resume")
    root.x("lda", 0x0100).i("cmp", 0x04).br("bne", "scan")
    root.x("lda", 0x0101).i("cmp", 0x1F).br("bne", "scan")
    root.i("lda", 0).a("sta", STATE)
    root.label("resume").go(cga.labels["release"])
    room(0, root.org, root.bytes())
    assert root.pc <= 0xBE20


def install_swimming(cart, raster, mux):
    # The race and start delays run outside the original Fire reads.
    # Add checks in foreground waits, leaving the raster IRQ unchanged.
    swim = Asm(0xDF60)
    swim.label("race").call(raster.labels["check"]).go(0xE390)
    swim.label("delay").call(raster.labels["check"]).z("cmp", 0x92).br("bne", "delay")
    swim.ret()
    swim.label("ready").call(raster.labels["check"]).z("cpy", 0x92).br("beq", "done")
    swim.go(0xE650)
    swim.label("done").ret()
    assert swim.pc <= IO
    sw = Asm(0xBE20)
    sw.i("lda", PA_IDLE["SG1"]).a("sta", mux.labels["idle_pa"] + 1)
    sw.i("ldx", len(swim.bytes()) - 1)
    sw.label("copy").x("lda", "code").x("sta", swim.org).e("dex").br("bpl", "copy")
    for pos0, name in ((0x6330, "race"), (0x6641, "delay"), (0x664B, "ready")):
        for j, byte in enumerate(jmp(swim.labels[name])):
            sw.i("lda", byte).a("sta", pos0 + j)
    sw.ret().label("code").d(swim.bytes())
    assert sw.pc <= 0xBE77
    cart.fill(0, sw.org, sw.bytes())
    return sw


def install_california_overlay(cart, cgs):
    room = cart.fill
    # Overlay machine code resides only in unused cartridge bank 47.
    # Brief ROM calls are isolated by two small common native-RAM trampolines.
    cov_code = cg_overlay.code()
    cov_ram = cg_overlay.tramp(cov_code, cgs[1].labels["check"], cgs[1].labels["opad01dc"] + 3)
    assert len(cov_ram.bytes()) <= 146
    room(cg_overlay.SOURCE_BANK, cov_code.org, cov_code.bytes())
    room(cg_overlay.SOURCE_BANK, cg_overlay.ART, cg_overlay.art_data())
    cov_commons = {level: cg_overlay.common(cgs[level], CG_ACCEPT, cov_ram) for level in (0, 1)}
    cov_active = cov_commons[1]
    cov_install = Asm(0xBED3)
    cov_install.e("txa").e("pha").a("ldx", 0x05A0).i("cpx", 7).br("bcc", "install")
    cov_install.go("done")
    cov_install.label("install").i("ldx", 0)
    cov_install.label("copy").x("lda", "data").x("sta", cov_ram.org).e("inx")
    cov_install.i("cpx", len(cov_ram.bytes())).br("bne", "copy")
    cov_install.i("ldx", len(cov_active.bytes()) - 1)
    cov_install.label("common_copy").x("lda", "common_data").x("sta", cg_overlay.JUMP)
    cov_install.e("dex").br("bpl", "common_copy")
    cov_install.a("lda", 0x05A0).br("bne", "done")
    for label in ("combine1", "release_sample"):
        offset = cov_active.labels[label] - cg_overlay.JUMP
        bb = cov_commons[0].bytes()
        for j in (1, 2):
            cov_install.i("lda", bb[offset + j]).a("sta", cg_overlay.JUMP + offset + j)
    cov_install.label("done").e("pla").e("tax").ret()
    cov_install.label("data").d(cov_ram.bytes())
    cov_install.label("common_data").d(cov_active.bytes())
    assert cov_install.pc <= 0xBFFA, (len(cov_install.bytes()), hex(cov_install.pc))
    room(0, cov_install.org, cov_install.bytes())
    return cov_install, cov_ram


def install_game_return(cart, hold):
    put, room = cart.write, cart.fill
    # Use the resident loader when its entry point matches. Otherwise restart EasyFlash.
    native = Asm(NATIVE_EXIT)
    # SG1 JOY_SAVE is captured at its native menu poll, before sports reuse $087D.
    native.a("ldx", MARK_GAME).br("beq", "saved").a("lda", 0x087D)
    native.a("sta", JOY_SAVE)
    native.label("saved")
    native.a("lda", STATE).br("beq", "fallback")
    native.a("ldx", MARK_GAME).i("cpx", 4).br("bcs", "fallback")
    native.a("lda", 0x0900).i("cmp", 0x4C).br("bne", "fallback")
    native.a("lda", 0x0901).x("cmp", "lo").br("bne", "fallback")
    native.a("lda", 0x0902).x("cmp", "hi").br("bne", "fallback")
    native.e("txa").br("bne", "direct")
    # SG1's swimming modules have distinct competition abort semantics.
    native.z("lda", 0x16).i("cmp", 8).br("beq", "fallback")
    native.i("cmp", 9).br("beq", "fallback")
    native.label("direct").go(0x9FCC)
    native.label("fallback").go(hold.labels["restart"])
    native.label("lo").d([0xDC, 0xBC, 0xD0, 0xB5])
    native.label("hi").d([9, 10, 10, 9])
    assert native.pc <= 0x8100, (hex(native.pc), len(native.bytes()))
    room(0, native.org, native.bytes())
    room(overlay.BANK, native.org, native.bytes())
    direct = Asm(0x9FCC)
    direct.i("lda", 0).a("sta", 0x085E).a("sta", MARK1).a("sta", MARK2)
    # I/O2 survives the moment the EasyFlash ROM is switched off.
    direct.i("ldx", 12)
    direct.label("copy").x("lda", "tail").x("sta", IO).e("dex").br("bpl", "copy")
    direct.go(IO)
    direct.label("tail").d(bytes.fromhex("a9008d00dea9048d02de4c0009"))
    assert direct.pc <= 0xA000
    room(0, direct.org, direct.bytes())
    room(overlay.BANK, direct.org, direct.bytes())
    joy_restore = Asm(0xA05B)
    joy_restore.a("lda", MARK1).i("cmp", MAGIC1).br("bne", "done")
    joy_restore.a("lda", MARK2).i("cmp", MAGIC2).br("bne", "done")
    joy_restore.a("lda", JOY_SAVE).i("cmp", 1).br("bcc", "done")
    joy_restore.i("cmp", 3).br("bcs", "done").a("sta", 0x087D)
    joy_restore.label("done").ret()
    assert joy_restore.pc <= 0xA080
    room(0, joy_restore.org, joy_restore.bytes())
    # On a marked restart, enter the title loader directly after KERNAL setup.
    fast = Asm(0x3D2A)
    fast.a("lda", MARK1).i("cmp", MAGIC1).br("bne", "normal")
    fast.a("lda", MARK2).i("cmp", MAGIC2).br("bne", "normal")
    fast.a("ldx", MARK_GAME).i("cpx", 5).br("bcs", "normal").z("stx", 0xFC)
    fast.call(0x3D19)
    fast.i("lda", 0).a("sta", 0xD020).a("sta", 0xD021)
    fast.i("lda", 0x15).a("sta", 0xD018)
    fast.i("ldx", 9)
    fast.label("message").x("lda", "text").x("sta", 0x05EF).i("lda", 7).x("sta", 0xD9EF)
    fast.e("dex").br("bpl", "message")
    fast.e("cli").go(0x4100)
    fast.label("normal").i("lda", 0).e("tax").go(0x400E)
    fast.label("text").d([5, 24, 9, 20, 9, 14, 7, 46, 46, 46])
    assert fast.pc <= 0x3D80, hex(fast.pc)
    room(0, 0x8800 + fast.org - 0x4000, fast.bytes(), 0)
    put(0, 0x880B, jmp(fast.org), bytes.fromhex("a900aa"))
    # Skip READ DOCS when returning to a game.
    doc = Asm(0xC656)
    doc.a("lda", MARK1).i("cmp", MAGIC1).br("bne", "ordinary")
    doc.a("lda", MARK2).i("cmp", MAGIC2).br("bne", "ordinary")
    doc.go(0xC680)
    doc.label("ordinary").i("lda", 0x17).a("sta", 0xD018).go(0xC608)
    assert doc.pc <= 0xC680
    room(46, 0x8656, doc.bytes(), 0)
    put(46, 0x8603, jmp(doc.org) + b"\xea\xea", bytes.fromhex("a9178d18d0"))
    # Replay the game key only on a marked return from an event.
    a = Asm(0x41D3)
    a.a("lda", MARK1).i("cmp", MAGIC1).br("bne", "normal")
    a.a("lda", MARK2).i("cmp", MAGIC2).br("bne", "normal")
    a.a("ldx", MARK_GAME).i("cpx", 5).br("bcs", "normal")
    a.x("lda", "keys").ret()
    a.label("normal").go(0x4200)
    a.label("keys").d([0x85, 0x89, 0x86, 0x8A, 0x87])
    room(0, 0x8800 + (0x41D3 - 0x4000), a.bytes(), 0)
    put(0, 0x8882, jsr(0x41D3), jsr(0x4200))
    # SG1 standard choice and its raw title screen. Preserve the ordinary path.
    a = Asm(0xC460)
    a.a("lda", MARK1).i("cmp", MAGIC1).br("bne", "normal").a("lda", SG1_CHOICE).ret()
    a.label("normal").call(0xC37B).i("cmp", 0x53).br("beq", "save")
    a.i("cmp", 0x41).br("bne", "ret")
    a.label("save").a("sta", SG1_CHOICE)
    a.label("ret").ret()
    room(42, 0x8C60, a.bytes(), 0)
    put(42, 0x8C37, jsr(0xC460), jsr(0xC37B))
    # The splash overwrites $C400. The relocated I/O2 routine frees $C14C.
    a = Asm(0xC14C)
    a.a("lda", MARK1).i("cmp", MAGIC1).br("bne", "ordinary").i("lda", 0).ret()
    a.label("ordinary").a("lda", 0xDC01).ret()
    put(
        42,
        0x894C,
        a.bytes(),
        bytes.fromhex("d8a616bdbd0a8d10cebdc90a8d11ce2000ce60")[: len(a.bytes())],
    )
    put(42, 0x890E, jsr(0xC14C), bytes.fromhex("ad01dc"))


def install_dispatchers(cart, io, mux, raster, cga, cgs, sw, cov_install, cov_ram):
    put, room, read = cart.write, cart.fill, cart.read

    def ramraw(src, offset, start, addr, data, expected=None):
        put(42, src + offset + addr - start, data, expected)

    ib = io.bytes()
    # On re-entry, skip the intro through each game's own exit branch.
    intros = {
        "SG1": {0: [(0x7FE0, jmp(0x0900))]},
        "SG2": {36: [(0x5F91, jmp(0x5FA3)), (0x9FAE, jmp(0x9FC0))], 12: [(0x7624, jmp(0x763E))]},
        "WG": {36: [(0x3F75, jmp(0x3F92))], 12: [(0x85DF, jmp(0x85DC))]},
        "WOG": {4: [(0x1099, jmp(0x10B1))]},
        "CG": {7: [(0x0AF7, b"\xea\xea")]},
    }
    # Common data and copy routine in ROM. All module installs occur with IRQ disabled.
    addr = (cga.pc + 15) & ~15
    a = Asm(addr)
    a.e("txa").e("pha").i("ldx", 0)
    a.label("copy").x("lda", "data").x("sta", IO).e("inx").i("cpx", len(ib))
    a.br("bne", "copy").e("pla").e("tax").ret()
    a.label("data").d(ib)
    cp = addr
    room(0, addr, a.bytes())
    addr = (a.pc + 15) & ~15
    # Log Rolling can scan both ports once per tick at $1133, outside the raster IRQ.
    log_probe = Asm(0xDF40)
    log_probe.call("probe").go(0x1139)
    log_probe.label("probe").e("php").e("pha").a("lda", 0xDC00).i("and", 16)
    log_probe.br("bne", "idle").go(io.labels["timer_check"])
    log_probe.label("idle").e("pla").e("plp").ret()
    assert log_probe.pc <= IO
    log_install = Asm(0x9DA0)
    log_install.call(cp).e("txa").e("pha")
    for offset, expected in enumerate(jsr(0x1139)):
        log_install.a("lda", 0x1133 + offset).i("cmp", expected).br("bne", "done")
    log_install.i("ldx", len(log_probe.bytes()) - 1).label("copy")
    log_install.x("lda", "data").x("sta", log_probe.org).e("dex").br("bpl", "copy")
    for offset, value in enumerate(jsr(log_probe.org)[1:], 1):
        log_install.i("lda", value).a("sta", 0x1133 + offset)
    log_install.label("done").e("pla").e("tax").ret()
    log_install.label("data").d(log_probe.bytes())
    room(0, log_install.org, log_install.bytes())

    def copy_probe(org, probe):
        a = Asm(org)
        a.e("txa").e("pha").i("ldx", 0).label("copy")
        a.x("lda", "data").x("sta", IO).e("inx").i("cpx", len(probe.bytes()))
        a.br("bne", "copy")
        a.e("pla").e("tax").ret().label("data").d(probe.bytes())
        room(0, org, a.bytes())
        return org

    mux_copy = copy_probe(0x9E00, mux)
    raster_copy = copy_probe(0x9E90, raster)
    cg_cp = {}
    for level, helper in cgs.items():
        a = Asm(addr)
        a.e("txa").e("pha").i("ldx", 0)
        a.label("copy").x("lda", "data").x("sta", helper.org).e("inx")
        a.i("cpx", len(helper.bytes())).br("bne", "copy")
        if level == 0:
            a.call(0x9FA6)
        a.i("lda", 181).a("sta", helper.labels["start_hold"] + 1)
        a.label("low").a("bit", 0xD011).br("bmi", "low")
        a.label("high").a("bit", 0xD011).br("bpl", "high")
        a.label("region").a("bit", 0xD011).br("bpl", "done")
        a.a("lda", 0xD012).i("cmp", 0x20).br("bcc", "region")
        a.i("lda", 151).a("sta", helper.labels["start_hold"] + 1)
        a.label("done").e("pla").e("tax").ret()
        a.label("data").d(helper.bytes())
        cg_cp[level] = addr
        room(0, addr, a.bytes())
        addr = (a.pc + 15) & ~15
    menu_wrappers = {g: menu_helper(g) for g in GAME[:4]}
    route = menu_route()
    records = cg_info()
    mcp = {}
    maddr = 0xBB18
    # Summer Games II, Winter Games and World Games share a menu wrapper.
    for g in ("SG1", "SG2"):
        helper = menu_wrappers[g]
        a = Asm(maddr)
        a.i("ldx", 0)
        a.label("copy").x("lda", "data").x("sta", helper.org).e("inx")
        a.i("cpx", len(helper.bytes())).br("bne", "copy")
        a.ret()
        a.label("data").d(helper.bytes())
        mcp[g] = maddr
        room(0, maddr, a.bytes())
        maddr = a.pc
    a = Asm(maddr)
    a.i("ldx", 0)
    a.label("copy").x("lda", "data").x("sta", route.org).e("inx")
    a.i("cpx", len(route.bytes())).br("bne", "copy").ret()
    a.label("data").d(route.bytes())
    copy_route = a.org
    room(0, maddr, a.bytes())
    maddr = a.pc
    shared = mcp["SG2"]
    for i, g in enumerate(GAME[:4]):
        helper = menu_wrappers[g]
        template = "SG2" if i else "SG1"
        a = Asm(maddr)
        a.e("txa").e("pha").call(mcp[template] if i == 0 else shared).call(copy_route)
        a.i("lda", i).a("sta", route.labels["game"] + 1)
        if i > 1:
            changes = [
                (j, v) for j, v in enumerate(helper.bytes()) if menu_wrappers["SG2"].bytes()[j] != v
            ]
            assert len(changes) == 1
            a.i("lda", changes[0][1]).a("sta", helper.org + changes[0][0])
        a.e("pla").e("tax").ret()
        mcp[g] = a.org
        room(0, maddr, a.bytes())
        maddr = a.pc
    assert maddr + len(records.bytes()) <= 0xBDE0
    room(0, maddr, records.bytes())
    a = Asm(0xBFD8)
    a.i("ldx", len(records.bytes()) - 1)
    a.label("copy").x("lda", maddr).x("sta", records.org).e("dex").br("bpl", "copy")
    a.ret()
    assert a.pc <= 0xBFFA
    room(0, a.org, a.bytes())
    # Start with the guard disabled while returning from the title.
    # Enable it at the root selection loop only after a neutral sample.
    setup = Asm(0x9FA6)
    setup.call(a.org).i("lda", 0x60).a("sta", 0x3F3F)
    for p, label in [(0x1F23, "records"), (0x1F03, "leave")]:
        dest = records.labels[label]
        setup.i("lda", dest & 255).a("sta", p).i("lda", dest >> 8).a("sta", p + 1)
    setup.ret()
    assert setup.pc <= 0x9FCC
    room(0, setup.org, setup.bytes())
    installs = {}

    def game_installer(i, g, org):
        a = Asm(org)
        a.e("php").e("txa").e("pha").e("tya").e("pha")
        if g == "CG":
            a.a("ldx", 0x05A0)

        def writes(p, data):
            for k, v in enumerate(data):
                a.i("lda", v).a("sta", p + k)

        def dispatch(key, fn):
            lab = f"skip{key}"
            a.i("cpx", key).br("beq", f"case{key}").go(lab).label(f"case{key}")
            fn()
            a.go("done").label(lab)

        def wog_dynamic(key):
            # The two native selectors self-modify the low byte of CIA load addresses.
            # Re-encode their 0/1 port selection as the low byte of the wrapper entry.
            lo0 = io.labels["opad00dc"] & 255
            lo1 = io.labels["opad01dc"] & 255
            stub = Asm(0xDF40)
            if key == 8:
                stub.call("map").a("sta", 0x1554).ret()
            else:
                stub.a("sta", 0xDFF6).call("map").a("sta", 0x15CD).ret()
                stub.label("inverse").a("lda", 0xDFF6).i("eor", 1).call("map")
                stub.a("sta", 0x22E4).a("lda", 0xDFF6).ret()
            stub.label("map").e("php").i("cmp", 0).br("beq", "zero")
            stub.i("lda", lo1).br("bne", "mapped")
            stub.label("zero").i("lda", lo0)
            stub.label("mapped").e("plp").ret()
            assert stub.pc < IO
            writes(0xDF40, stub.bytes())
            if key == 8:
                writes(0x103E, [lo0])
                writes(0x1FDE, [lo0])
                writes(0x2334, jsr(0xDF40))
            else:
                writes(0x1039, [lo0])
                writes(0x1DF6, jsr(0xDF40))
                writes(0x1E0E, jsr(stub.labels["inverse"]) + b"\x60")

        def module(rows, level, key=None):
            helper = cgs[level] if g == "CG" else io if level else menu_wrappers[g]
            multiplex = level and key in MUX_EVENTS.get(g, ())
            if multiplex:
                helper = raster if (g, key) in (("SG1", 8), ("SG1", 9), ("WOG", 8)) else mux
            if not level and g != "CG":
                a.call(mcp[g])
            else:
                copier = cg_cp[level] if g == "CG" else cp
                if multiplex:
                    copier = raster_copy if helper is raster else mux_copy
                if g == "WOG" and level and key == 14:
                    copier = log_install.org
                a.call(copier).i("lda", i + 1 if level else 0)
                a.a("sta", CG_STATE if g == "CG" and level else STATE)
            if not level:
                if g != "CG":
                    a.call(0xA05B)
                a.i("lda", 0).a("sta", MARK1).a("sta", MARK2)
            if g == "CG" and level and key == 5:
                # The BMX joystick poll is between a raster wait and a VIC mode
                # change. Leave the read at $137a intact. Tail-call after the split.
                assert len(rows) == 1 and list(rows[0]) == [0x137A, "ad00dc", 0x137A]
                b = Asm(helper.org)
                b.a("sta", 0xD016).call(helper.labels["check"]).i("lda", 7).ret()
                assert b.pc <= helper.labels["check"]
                a.i("ldx", len(b.bytes()) - 1)
                a.label("bmx_copy").x("lda", "bmx_data").x("sta", b.org).e("dex")
                a.br("bpl", "bmx_copy").br("bmi", "bmx_done")
                a.label("bmx_data").d(b.bytes())
                a.label("bmx_done")
                writes(0x1372, jmp(b.org))
                return
            if g == "CG" and level and key == 3:
                writes(helper.labels["opbd00dc"] + 3, [0xBD])
            for p, op, _ in rows:
                if g == "CG" and level and op == "ad01dc" and p in KNOWN_PA["CG"]:
                    writes(p, jsr(cov_ram.labels["known_pa"]))
                    continue
                label = (
                    "opad01dc_known_pa"
                    if level and op == "ad01dc" and p in KNOWN_PA.get(g, ())
                    else "op" + op
                )
                if not level and g != "CG" and p == RESULT_POLLS[g]:
                    label = "opad00dc_result"
                writes(p, jsr(helper.labels[label]))
            if g == "SG1" and key in (8, 9):
                a.call(sw.org)
            elif multiplex:
                writes(mux.labels["idle_pa"] + 1, [PA_IDLE[g]])
            elif g == "WOG" and key == 14:
                # Log Rolling has a separate foreground mux check.
                writes(io.labels["check"] + 5, [0x0D])
            if g == "WOG" and key in (8, 16):
                wog_dynamic(key)

        mi, p, op = MENUS[g]
        menurows = [(p, op, p)]
        if g in RESULT_POLLS:
            menurows.append((RESULT_POLLS[g], "ad00dc", RESULT_POLLS[g]))
        if g == "CG":
            menurows.extend(
                [(0x1189, "ad00dc", 0x1189), (0x14F5, "ad00dc", 0x14F5), (0x2602, "ad01dc", 0x2602)]
            )
        dispatch(mi, lambda: module(menurows, 0))
        for key, rows in SITES[g].items():
            dispatch(key, lambda rows=rows, key=key: module(rows, 1, key))

        def install_intro(key, rows):
            a.a("lda", MARK1).i("cmp", MAGIC1).br("bne", f"no_intro{key}")
            a.a("lda", MARK2).i("cmp", MAGIC2).br("bne", f"no_intro{key}")
            for p, code in rows:
                writes(p, code)
            a.label(f"no_intro{key}")

        for key, rows in intros[g].items():
            dispatch(key, lambda key=key, rows=rows: install_intro(key, rows))
        a.label("done").e("pla").e("tay").e("pla").e("tax").e("plp").ret()
        return a

    for i, g in enumerate(GAME):
        a = game_installer(i, g, addr)
        installs[g] = addr
        room(0, addr, a.bytes())
        addr = a.pc
    assert addr + 9 <= 0xB800

    def launcher(org, rom, ret, sg1=False):
        a = Asm(org)
        a.i("lda", 0x37).z("sta", 1).i("lda", 0).a("sta", 0xDE00).i("lda", 7)
        a.a("sta", 0xDE02).call(rom)
        a.i("lda", 4).a("sta", 0xDE02).i("lda", 8).a("sta", 0xDE00).i("lda", 0x36)
        a.z("sta", 1)
        if sg1:
            a.i("lda", 0xFF).ret()
        else:
            a.go(ret)
        return a.bytes()

    # Extend the Summer Games I/O2 copy to include the event dispatcher.
    st = launcher(0xDF36, installs["SG1"], 0, True)
    room(42, 0x8CA8 + 0x36, st, 0)
    put(42, 0x882F, bytes([0x36 + len(st)]), bytes([0x36]))
    ramraw(0x8800, 0x17B, 0x900, 0x0A0D, jmp(0xDF36), bytes.fromhex("a9ff60"))
    # Resume the self-modifying dispatcher after each loader hook.
    for g, src, off0, slot, hook, ret in [
        ("SG2", 0x8D00, 0x100, 0x0CB5, 0x0AEF, 0x0AF3),
        ("WG", 0x9300, 0x10B, 0x0A60, 0x0B03, 0x0B07),
        ("WOG", 0x9900, 0, 0x0C20, 0x099F, 0x09A3),
    ]:
        st = launcher(slot, installs[g], ret)
        ramraw(
            src,
            off0,
            0x900,
            slot,
            st,
            read(42, src + off0 + slot - 0x900, len(st)) if g == "SG2" else b"\0" * len(st),
        )
        ramraw(src, off0, 0x900, hook, jmp(slot), bytes.fromhex("a93685"))
    # Run the California Games hooks before player registration.
    cgpos = 0x9E00 + 0x100 + 0x06AE - 0x400
    prev = read(42, cgpos + 14, 3)
    assert prev[0] == 0x4C
    a = Asm(addr)
    a.call(cov_install.org).call(installs["CG"]).go(int.from_bytes(prev[1:], "little"))
    assert a.pc <= 0xB800
    room(0, addr, a.bytes())
    put(42, cgpos + 14, jmp(addr), prev)
