"""Player registration for text and bitmap screens."""

from .assembler import Asm


def read_joystick(a):
    # Preserve the CIA output latch and interrupt state when reading port 2.
    a.label("readjoy").e("php").e("sei").a("lda", 0xDC02).e("pha").i("lda", 0)
    a.a("sta", 0xDC02)
    a.a("lda", 0xDC00).i("eor", 255).i("and", 31).a("sta", "sample")
    a.e("pla").a("sta", 0xDC02).e("plp").a("lda", "sample").ret()


def character_menu(scanner, helper_base, help_base):
    """Show a suggested name and keep the input length at zero until accepted."""
    base = 0xC900
    a = Asm(base)
    # The native first poll precedes its one-time name-row redraw.
    # Start only when the original registration is in editing state 2.
    a.label("poll").z("lda", 0x22).i("cmp", 2).br("beq", "ready").go("none")
    a.label("ready").a("lda", "suggestion").br("bne", "input")
    a.call(help_base)
    a.z("lda", 0x25).br("bne", "manual")
    a.call("fill").i("lda", 3).call("colors")
    a.i("lda", 1).br("bne", "set_suggestion")
    a.label("manual").i("lda", 2)
    a.label("set_suggestion").a("sta", "suggestion")
    a.label("input").call("readjoy").br("beq", "neutral")
    a.i("and", 16).br("beq", "none")
    a.a("lda", "joystate").i("cmp", 1).br("bne", "none")
    a.a("lda", "sample").i("and", 2).e("lsr", "acc").e("clc").i("adc", 2)
    a.a("sta", "joystate")
    a.label("none").i("lda", 255).z("sta", 0x23).ret()
    a.label("neutral").a("ldx", "joystate").i("lda", 1).a("sta", "joystate")
    a.i("cpx", 2).br("beq", "add").i("cpx", 3).br("beq", "finish")
    a.call(scanner).z("lda", 0x23).br("bmi", "key_return")
    a.i("cmp", 13).br("beq", "keyboard_return")
    a.call("clear_suggestion")
    a.label("key_return").z("lda", 0x23).ret()
    a.label("keyboard_return").a("lda", "suggestion").i("cmp", 1).br("beq", "add")
    a.br("bne", "confirm")
    a.label("finish").z("lda", 0x25).br("bne", "none")
    a.a("lda", 0x081E).br("beq", "none")
    a.call("clear_suggestion").go("confirm")
    a.label("add").z("lda", 0x25).br("bne", "confirm")
    a.call("fill").i("lda", 8).z("sta", 0x25)
    a.label("confirm")
    a.call("restore_help")
    a.i("lda", 7).call("colors")
    a.i("lda", 0).a("sta", "suggestion").a("sta", "joystate")
    a.i("lda", 13).z("sta", 0x23).ret()
    # The loader leaves only 160 bytes at $C900. Put helpers in game-specific RAM.
    split = a.pc - base
    assert split <= 160
    a.pc = helper_base
    a.label("clear_suggestion").a("lda", "suggestion").i("cmp", 1).br("bne", "clear_done")
    a.i("lda", 2).a("sta", "suggestion").i("ldx", 7).i("lda", 32)
    a.label("erase").x("sta", 0x0417).e("dex").br("bpl", "erase")
    a.i("lda", 7).call("colors")
    a.label("clear_done").ret()
    a.label("colors").i("ldx", 7)
    a.label("color_loop").x("sta", 0xD817).e("dex").br("bpl", "color_loop")
    a.ret()
    a.label("fill").i("ldx", 6)
    a.label("fill_loop").x("lda", "player").x("sta", 0x0417).e("dex")
    a.br("bpl", "fill_loop")
    a.a("lda", 0x081E).e("clc").i("adc", 0x31).a("sta", 0x041E).ret()
    read_joystick(a)
    a.label("player").d(b"PLAYER ")
    a.label("suggestion").d([0])
    a.label("joystate").d([0])
    a.label("sample").d([0])
    end = split + a.pc - helper_base
    a.pc = help_base
    append_character_help(a, {0x33B0: 0x3339, 0x3B0A: 0x3A93, 0x3B4A: 0x3AD3}[scanner])
    code = a.bytes()
    return [(base, code[:split]), (helper_base, code[split:end]), (help_base, code[end:])]


def bitmap_menu():
    """Highlight the suggested name without committing it to the player table."""
    base, help_base = 0x3E00, 0x3B00
    a = Asm(base)
    a.label("poll").a("lda", "suggestion").br("bne", "input")
    a.call(help_base)
    a.z("lda", 0x24).br("bne", "manual")
    a.call("draw_suggestion").i("lda", 1).br("bne", "set_suggestion")
    a.label("manual").i("lda", 2)
    a.label("set_suggestion").a("sta", "suggestion")
    a.label("input").call("readjoy").br("beq", "neutral")
    a.i("and", 16).br("beq", "none")
    a.a("lda", "joystate").i("cmp", 1).br("bne", "none")
    a.a("lda", "sample").i("and", 2).e("lsr", "acc").e("clc").i("adc", 2)
    a.a("sta", "joystate")
    a.label("none").i("lda", 0).ret()
    a.label("neutral").a("ldx", "joystate").i("lda", 1).a("sta", "joystate")
    a.i("cpx", 2).br("beq", "add").i("cpx", 3).br("beq", "finish")
    a.a("lda", 0x1B74).i("and", 0x7F).br("beq", "key_return")
    a.i("cmp", 13).br("beq", "keyboard_return")
    a.e("pha").call("clear_suggestion").e("pla")
    # Delete writes at length - 1, so swallow it when the buffer is empty.
    a.i("cmp", 8).br("bne", "key_return").z("ldx", 0x24).br("bne", "key_return")
    a.i("lda", 0).a("sta", 0x1B74).i("lda", 0x1F).call(0x1B5F).i("lda", 0)
    a.label("key_return").ret()
    a.label("keyboard_return").a("lda", "suggestion").i("cmp", 1).br("beq", "add")
    a.br("bne", "confirm")
    a.label("finish").z("lda", 0x24).br("bne", "none")
    a.z("lda", 0x10).br("beq", "none")
    a.call("clear_suggestion").go("confirm")
    a.label("add").z("lda", 0x24).br("bne", "confirm")
    # Render the accepted default at the original native cursor position.
    a.call("origin").i("ldx", 0)
    a.label("fill").x("lda", "player").z("ldy", 0x24).e("sta", "izy", 0x11).call(0x175B)
    a.z("inc", 0x24).e("inx").i("cpx", 7).br("bne", "fill")
    a.z("lda", 0x10).e("clc").i("adc", 0x31).z("ldy", 0x24).e("sta", "izy", 0x11)
    a.call(0x175B).z("inc", 0x24)
    a.label("confirm")
    a.call("restore_help")
    a.i("lda", 0).a("sta", "suggestion").a("sta", "joystate").i("lda", 13).ret()
    a.label("origin").i("lda", 27).z("sta", 0x1D).i("lda", 0).z("sta", 0x1F).ret()
    a.label("draw_suggestion").call("origin").i("ldx", 0)
    a.label("draw_loop").x("lda", "player").call(0x175B).e("inx").i("cpx", 7)
    a.br("bne", "draw_loop")
    a.z("lda", 0x10).e("clc").i("adc", 0x31).call(0x175B)
    # Normal screen attributes are $10 (white foreground on black).
    # Swap the nibbles of just the eight name cells. The native blinking
    # cursor uses $1D, now at column 35, just beyond the selected name.
    a.i("ldx", 7).i("lda", 1)
    a.label("highlight").x("sta", 0xCC1B).e("dex").br("bpl", "highlight")
    a.ret()
    a.label("clear_suggestion").a("lda", "suggestion").i("cmp", 1).br("bne", "clear_done")
    a.i("lda", 2).a("sta", "suggestion").call("origin").i("ldx", 8)
    a.label("erase").i("lda", 32).call(0x175B).e("dex").br("bne", "erase")
    a.call("origin")
    a.label("clear_done").ret()
    read_joystick(a)
    a.label("player").d(b"PLAYER ")
    a.label("suggestion").d([0])
    a.label("joystate").d([0])
    a.label("sample").d([0])
    assert a.pc <= 0x4000
    split = a.pc - base
    a.pc = help_base
    append_bitmap_help(a)
    assert a.pc <= base
    code = a.bytes()
    return [(base, code[:split]), (help_base, code[split:])]


ACCEPT = b"PRESS FIRE TO ACCEPT"
FINISH = b"DOWN AND FIRE TO FINISH"


def append_character_help(a, split_line):
    assert len(ACCEPT) == 20 and len(FINISH) == 23
    # Native registration initializes all forty band cells to $5e and cyan.
    # Restore that exact band before the next native screen transition.
    a.label("draw_help").i("lda", 0x42).a("sta", split_line).i("ldx", 39)
    a.label("draw_band").x("lda", "finish_text").x("sta", 0x0428)
    a.i("lda", 7).x("sta", 0xD828).e("dex").br("bpl", "draw_band")
    a.i("ldx", len(ACCEPT) - 1)
    a.label("draw_accept").x("lda", "accept_text").x("sta", 0x0400)
    a.e("dex").br("bpl", "draw_accept").ret()
    a.label("restore_help").i("lda", 0x40).a("sta", split_line).i("ldx", 39)
    a.label("restore_band").i("lda", 0x5E).x("sta", 0x0428)
    a.i("lda", 3).x("sta", 0xD828).e("dex").br("bpl", "restore_band").ret()
    a.label("accept_text").d(ACCEPT)
    a.label("finish_text").d(FINISH.ljust(40))


def append_bitmap_help(a):
    # Row 1, all 40 columns: save native bitmap bytes and per-cell attributes.
    # Original column/row and colour context are restored for name rendering.
    # Leave raster interrupts enabled during both copies. NOP keeps the entry offsets fixed.
    n = len(FINISH)
    a.label("draw_help").e("php").e("nop")
    # Move the raster split below the second line of text.
    a.i("lda", 0x42).a("sta", 0x1168)
    a.z("lda", 0x1D).e("pha").z("lda", 0x1F).e("pha").z("lda", 0x21).e("pha")
    a.i("ldx", 0).label("save_pixels").x("lda", 0xE140).x("sta", "saved_pixels")
    a.i("lda", 0).x("sta", 0xE140).e("inx").br("bne", "save_pixels")
    a.i("ldx", 63).label("save_tail").x("lda", 0xE240).x("sta", "saved_tail")
    a.i("lda", 0).x("sta", 0xE240).e("dex").br("bpl", "save_tail")
    a.i("ldx", 39).label("save_attrs").x("lda", 0xCC28).x("sta", "saved_attrs")
    a.i("lda", 0x10).x("sta", 0xCC28).e("dex").br("bpl", "save_attrs")
    a.i("lda", 0x10).z("sta", 0x21).i("lda", 1).z("sta", 0x1D).i("lda", 0).z("sta", 0x1F)
    a.i("ldx", 0).label("render_accept").x("lda", "accept_text").call(0x175B)
    a.e("inx").i("cpx", 26).br("bne", "render_accept")
    a.i("lda", 1).z("sta", 0x1D).z("sta", 0x1F)
    a.i("ldx", 0).label("render_finish").x("lda", "finish_text").call(0x175B)
    a.e("inx").i("cpx", n).br("bne", "render_finish")
    a.e("pla").z("sta", 0x21).e("pla").z("sta", 0x1F).e("pla").z("sta", 0x1D).e("plp")
    a.ret()
    a.label("restore_help").e("php").e("nop")
    a.i("lda", 0x3A).a("sta", 0x1168)
    a.i("ldx", 0).label("restore_pixels").x("lda", "saved_pixels").x("sta", 0xE140)
    a.e("inx").br("bne", "restore_pixels")
    a.i("ldx", 63)
    a.label("restore_tail").x("lda", "saved_tail").x("sta", 0xE240).e("dex")
    a.br("bpl", "restore_tail")
    a.i("ldx", 39).label("restore_attrs").x("lda", "saved_attrs").x("sta", 0xCC28)
    a.e("dex").br("bpl", "restore_attrs")
    # Restore the player prefix before SELECT YOUR TEAM at column 10.
    a.z("lda", 0x1D).e("pha").z("lda", 0x1F).e("pha").z("lda", 0x21).e("pha")
    a.i("lda", 0x10).z("sta", 0x21).i("lda", 1).z("sta", 0x1D).i("lda", 0).z("sta", 0x1F)
    a.i("ldx", 0).label("restore_prefix").x("lda", "player").call(0x175B)
    a.e("inx").i("cpx", 7).br("bne", "restore_prefix")
    a.z("lda", 0x10).e("clc").i("adc", 0x31).call(0x175B)
    a.i("lda", 32).call(0x175B)
    a.e("pla").z("sta", 0x21).e("pla").z("sta", 0x1F).e("pla").z("sta", 0x1D).e("plp")
    a.ret()
    a.label("accept_text").d(ACCEPT.ljust(26))
    a.label("finish_text").d(FINISH)
    a.label("saved_pixels")
    a.pc += 256
    a.label("saved_tail")
    a.pc += 64
    a.label("saved_attrs")
    a.pc += 40
