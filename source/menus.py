"""Install the collection menu, player registration and document controls."""

from .assembler import Asm
from .cartridge import jmp, jsr, u16
from .cartridge_menu import assemble_menu
from .players import bitmap_menu, character_menu, read_joystick


def title_code(base, default, other, main_pos, other_pos):
    a = Asm(base)
    a.call(0xFFE4).i("cmp", 0).br("bne", "ret")
    # Move the marker between the two choices. The first is the default.
    a.i("lda", 0x3E).a("sta", main_pos).i("lda", 0x20).a("sta", other_pos)
    a.a("lda", "choice").br("beq", "showed")
    a.i("lda", 0x20).a("sta", main_pos).i("lda", 0x3E).a("sta", other_pos)
    a.label("showed").call("readjoy").br("bne", "active")
    a.i("lda", 1).a("sta", "armed").i("lda", 0).ret()
    a.label("active").a("lda", "armed").br("beq", "nothing")
    a.a("lda", "sample").i("and", 5).br("beq", "alt")
    a.i("lda", 0).a("sta", "choice").go("fire")
    a.label("alt").a("lda", "sample").i("and", 10).br("beq", "fire")
    a.i("lda", 1).a("sta", "choice")
    a.label("fire").a("lda", "sample").i("and", 16).br("beq", "nothing")
    a.a("lda", "choice").br("bne", "other").i("lda", default)
    a.ret()
    a.label("other").i("lda", other).ret()
    a.label("nothing").i("lda", 0).label("ret").ret()
    read_joystick(a)
    a.label("choice").d([0])
    a.label("armed").d([0])
    a.label("sample").d([0])
    return a


def doc_code(base):
    a = Asm(base)
    a.label("input").a("lda", 0xDC01).i("cmp", 0x7F).br("beq", "ret")
    a.i("cmp", 0xEF).br("beq", "ret")
    a.call("readjoy").br("bne", "active").i("lda", 1).a("sta", "armed").i("lda", 255).ret()
    a.label("active").a("lda", "armed").br("beq", "none")
    a.a("lda", "sample").i("and", 16).br("beq", "dir")
    a.i("lda", 0).a("sta", "armed").a("lda", "sample").i("and", 2).br("beq", "next")
    a.i("lda", 0x7F).ret()
    a.label("dir").a("lda", "sample").i("and", 4).br("beq", "right")
    a.i("lda", 0).a("sta", "armed").i("lda", 0xBE).ret()
    a.label("right").a("lda", "sample").i("and", 8).br("beq", "none")
    a.i("lda", 0).a("sta", "armed")
    a.label("next").i("lda", 0xEF).ret()
    a.label("none").i("lda", 255).label("ret").ret()
    a.label("page").call("input").i("cmp", 0x7F).br("bne", "check_next").go(0x1D00)
    a.label("check_next").i("cmp", 0xEF).br("beq", "finish")
    a.i("cmp", 0xBE).br("bne", "page")
    # The pointer is one page ahead. Move back two pages or wrap from the first.
    a.z("lda", 0x0F).i("cmp", 0x26).br("bne", "subtract_two")
    a.z("lda", 0x0E).i("cmp", 0xE8).br("bne", "subtract_two")
    a.a("lda", 0x09C0).e("sec").i("sbc", 0xE8).z("sta", 0x0E).a("lda", 0x09C1)
    a.i("sbc", 3).z("sta", 0x0F).ret()
    a.label("subtract_two").z("lda", 0x0E).e("sec").i("sbc", 0xD0).z("sta", 0x0E)
    a.z("lda", 0x0F).i("sbc", 7).z("sta", 0x0F)
    a.label("finish").ret()
    read_joystick(a)
    a.label("armed").d([0])
    a.label("sample").d([0])
    return a


def install(cart):
    patch = cart.write
    patch(0, 0x8028, [0x0A])
    patch(0, 0x8882, jsr(0x4200))
    menu = assemble_menu()
    assert len(menu) == 243
    patch(0, 0x8A00, menu)

    def ram_patch(bank, source, dest, address, data, expected=None):
        patch(bank, source + address - dest, data, expected)

    # The loaders jump through fixed bank 0 entry points. Leave the gaps erased.
    sg1, sg2, wg, wog, cg = 0x8B00, 0x8C30, 0x8D60, 0x8E90, 0x8FC0
    doc = 0x9120
    romnext = 0x9200

    def install_names(entry, hook, template, chunks):
        nonlocal romnext
        org = romnext
        a = Asm(org)
        is_cg = entry == cg
        if is_cg:
            a.a("lda", 0x05A0).br("beq", "install").go("done").label("install")
        parts = []
        for base, code in chunks:
            for i in range(0, len(code), 256):
                parts.append((base + i, code[i : i + 256]))
        for i, (addr, code) in enumerate(parts):
            label = "data" + str(i)
            loop = "copy" + str(i)
            a.i("ldx", 0).label(loop).x("lda", label).x("sta", addr).e("inx")
            if len(code) != 256:
                a.i("cpx", len(code))
            a.br("bne", loop)
        prompt = (
            b"PLAYER 1 FIRE OK DN F END".ljust(26) if is_cg else b" #1 FIRE OK DN F END".ljust(23)
        )
        for addr, data in [(hook, jsr(chunks[0][0])), (template, prompt)]:
            for i, val in enumerate(data):
                a.i("lda", val).a("sta", addr + i)
        a.label("done")
        if is_cg:
            a.i("lda", 0).a("sta", 0x087E).i("lda", 6).a("sta", 0x087F).go(0x06F8)
        else:
            a.ret()
        for i, (_, code) in enumerate(parts):
            a.label("data" + str(i)).d(code)

        assert a.pc <= 0x9D8A
        cart.fill(0, org, a.bytes())
        cart.fill(0, entry, jmp(org))
        romnext = (a.pc + 15) & ~15

    for entry, scanner, hook, template, helper, help_base, limit in [
        (sg1, 0x33B0, 0x3488, 0x385B, 0x3D40, 0x3E00, 0x3F00),
        (sg2, 0x3B0A, 0x3BE2, 0x3FBB, 0x400C, 0x5F40, 0x6000),
        (wg, 0x3B0A, 0x3BE2, 0x3FBB, 0x5E00, 0x5E70, 0x5F40),
        (wog, 0x3B4A, 0x3C22, 0x3FFB, 0x4240, 0x4300, 0x4400),
    ]:
        chunks = character_menu(scanner, helper, help_base)
        assert len(chunks[1][1]) <= 100 and help_base + len(chunks[2][1]) <= limit
        install_names(entry, hook, template, chunks)
    install_names(cg, 0x1B34, 0x1303, bitmap_menu())

    # Copy the document reader into free RAM at $1E10.
    reader = doc_code(0x1E10)
    code = reader.bytes()
    assert len(code) < 256
    a = Asm(doc)
    a.i("ldx", 0)
    a.label("copy").x("lda", "data").x("sta", reader.org).e("inx").i("cpx", len(code))
    a.br("bne", "copy")
    for address, label in [(0x0836, "input"), (0x222C, "page")]:
        for i, value in enumerate(jsr(reader.labels[label])):
            a.i("lda", value).a("sta", address + i)
    a.ret().label("data").d(code)
    assert a.pc <= 0x9200
    cart.fill(0, doc, a.bytes())

    def launcher(org, rom, entry, port=0x36):
        a = Asm(org)
        a.e("sei").i("lda", 0x37).z("sta", 1).i("lda", 0).a("sta", 0xDE00).i("lda", 7)
        a.a("sta", 0xDE02).call(rom).i("lda", 4).a("sta", 0xDE02).i("lda", 8)
        a.a("sta", 0xDE00).i("lda", port).z("sta", 1).go(entry)
        return a.bytes()

    # Relocate the Summer Games I/O2 routine and append the launcher at $DF13.
    stub = launcher(0xDF13, sg1, 0xC00)
    old = cart.read(42, 0x894C, 19)
    ram_patch(42, 0x8800, 0xC000, 0xC4A8, old + stub, b"\0" * (19 + len(stub)))
    ram_patch(42, 0x8800, 0xC000, 0xC028, u16(0xC4A8), u16(0xC14C))
    ram_patch(42, 0x8800, 0xC000, 0xC02F, bytes([19 + len(stub)]), b"\x13")
    # The loader moves from $C17B to $0900.
    for addr, val, oldb in [(0xAD6, 0x12, 0xFF), (0xAE2, 0xDF, 0x0B)]:
        ram_patch(42, 0x8800, 0xC000, 0xC17B + addr - 0x900, bytes([val]), bytes([oldb]))
    # Summer Games II never indexes the loader table past $0C8F.
    stub = launcher(0x0C90, sg2, 0xF00)
    ram_patch(42, 0x8D00, 0xC000, 0xC100 + (0xC90 - 0x900), stub, cart.read(42, 0x9190, len(stub)))
    ram_patch(42, 0x8D00, 0xC000, 0xC407, u16(0xC90), u16(0xF00))
    # Winter Games leaves a gap at $0A30.
    stub = launcher(0xA30, wg, 0xF00)
    ram_patch(42, 0x9300, 0xC000, 0xC10B + 0xA30 - 0x900, stub, b"\0" * len(stub))
    ram_patch(42, 0x9300, 0xC000, 0xC10B + 0xC07 - 0x900, u16(0xA30), u16(0xF00))
    # World Games loads directly into RAM.
    stub = launcher(0xBCC, wog, 0x1000)
    ram_patch(42, 0x9900, 0x900, 0xBCC, stub, b"\0" * len(stub))
    ram_patch(42, 0x9900, 0x900, 0xCFC, u16(0xBCC), u16(0x1000))
    # California Games dispatches after decompression. Only module zero needs player input.
    a = Asm(0x06AE)
    a.i("lda", 0x37).z("sta", 1).i("lda", 0).a("sta", 0xDE00).i("lda", 7)
    a.a("sta", 0xDE02).go(cg)
    assert len(a.bytes()) == 17
    ram_patch(42, 0x9E00, 0x1000, 0x1100 + 0x6AE - 0x400, a.bytes(), cart.read(42, 0xA1AE, 17))
    a = Asm(0x06F8)
    a.i("lda", 4).a("sta", 0xDE02).i("lda", 0x35).z("sta", 1).go(0x0A00)
    assert len(a.bytes()) == 12
    ram_patch(42, 0x9E00, 0x1000, 0x1100 + 0x6F8 - 0x400, a.bytes(), b"\0" * 12)
    # Map ROM for the reader. The original loader restores $01 at $C7A5.
    a = Asm(0xC6E4)
    a.call(0xCE00).i("lda", 0x37).z("sta", 1).i("lda", 0).a("sta", 0xDE00).i("lda", 7)
    a.a("sta", 0xDE02).call(doc).i("lda", 4).a("sta", 0xDE02).z("dec", 1).ret()
    assert len(a.bytes()) <= 28, len(a.bytes())
    ram_patch(46, 0x8000, 0xC000, 0xC6E4, a.bytes(), b"\0" * len(a.bytes()))
    ram_patch(46, 0x8000, 0xC000, 0xC7A2, jsr(0xC6E4), jsr(0xCE00))

    def title(b, src, hook, slot, txt, default, other, first, second, maxsize, txtaddr):
        a = title_code(slot, default, other, 0x0400 + first, 0x0400 + second)
        code = a.bytes()
        assert len(code) <= maxsize, (len(code), maxsize)
        ram_patch(b, src, 0xC000, slot, code, b"\0" * len(code))
        ram_patch(b, src, 0xC000, hook, jsr(slot), jsr(0xFFE4))
        # A prompt must occupy exactly one screen row.
        t = txt.encode("ascii").ljust(40, b" ")
        assert len(t) == 40
        ram_patch(b, src, 0xC000, txtaddr, t)

    title(
        42,
        0x8800,
        0xC437,
        0xC37B,
        " STANDARD (S)    ALTERNATE (A)  FIRE=OK",
        0x53,
        0x41,
        0,
        16,
        133,
        0xC480,
    )
    title(
        46,
        0x8000,
        0xC637,
        0xC56C,
        "READ DOCS?   NO (N)  YES (Y)  FIRE=OK",
        0x4E,
        0x59,
        12,
        20,
        148,
        0xC7D0,
    )

    # Copy READ DOCS before disabling EasyFlash.
    stub = Asm(0x40C9)
    stub.i("ldx", 0).label("copy").x("lda", 0x856C).x("sta", 0xC56C)
    stub.e("inx").i("cpx", 0x83).br("bne", "copy")
    stub.i("lda", 4).a("sta", 0xDE02).e("cli").go(0xC603)
    patch(0, 0x88C9, stub.bytes(), b"\x00" * 22)
    patch(0, 0x891C, jmp(0x40C9), b"\xa9\x04\x8d")
