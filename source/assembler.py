"""Small, dependency-free MOS 6502 two-pass assembler."""

OPS = {}
modes = ("izx", "zp", "imm", "abs", "izy", "zpx", "aby", "abx")
for j, name in enumerate(("ora", "and", "eor", "adc", "sta", "lda", "cmp", "sbc")):
    for k, op in enumerate((1, 5, 9, 13, 17, 21, 25, 29)):
        if not (name == "sta" and k == 2):
            OPS[j * 32 + op] = (name, modes[k])
for j, name in enumerate(("asl", "rol", "lsr", "ror")):
    for k, op in enumerate((6, 10, 14, 22, 30)):
        OPS[j * 32 + op] = (name, ("zp", "acc", "abs", "zpx", "abx")[k])
for name, ops, m in [
    ("ldx", [0xA2, 0xA6, 0xAE, 0xB6, 0xBE], ["imm", "zp", "abs", "zpy", "aby"]),
    ("ldy", [0xA0, 0xA4, 0xAC, 0xB4, 0xBC], ["imm", "zp", "abs", "zpx", "abx"]),
    ("stx", [0x86, 0x8E, 0x96], ["zp", "abs", "zpy"]),
    ("sty", [0x84, 0x8C, 0x94], ["zp", "abs", "zpx"]),
    ("cpx", [0xE0, 0xE4, 0xEC], ["imm", "zp", "abs"]),
    ("cpy", [0xC0, 0xC4, 0xCC], ["imm", "zp", "abs"]),
    ("inc", [0xE6, 0xEE, 0xF6, 0xFE], ["zp", "abs", "zpx", "abx"]),
    ("dec", [0xC6, 0xCE, 0xD6, 0xDE], ["zp", "abs", "zpx", "abx"]),
    ("bit", [0x24, 0x2C], ["zp", "abs"]),
]:
    for index, op in enumerate(ops):
        OPS[op] = (name, m[index])

for op, name in {
    0x00: "brk",
    0x08: "php",
    0x18: "clc",
    0x28: "plp",
    0x38: "sec",
    0x40: "rti",
    0x48: "pha",
    0x58: "cli",
    0x60: "rts",
    0x68: "pla",
    0x78: "sei",
    0x88: "dey",
    0x8A: "txa",
    0x98: "tya",
    0x9A: "txs",
    0xA8: "tay",
    0xAA: "tax",
    0xB8: "clv",
    0xBA: "tsx",
    0xC8: "iny",
    0xCA: "dex",
    0xD8: "cld",
    0xE8: "inx",
    0xEA: "nop",
    0xF8: "sed",
}.items():
    OPS[op] = (name, "imp")
for op, name in {
    0x10: "bpl",
    0x30: "bmi",
    0x50: "bvc",
    0x70: "bvs",
    0x90: "bcc",
    0xB0: "bcs",
    0xD0: "bne",
    0xF0: "beq",
}.items():
    OPS[op] = (name, "rel")
OPS.update({0x20: ("jsr", "abs"), 0x4C: ("jmp", "abs"), 0x6C: ("jmp", "ind")})
LENGTH = {
    "imp": 1,
    "acc": 1,
    "rel": 2,
    "zp": 2,
    "zpx": 2,
    "zpy": 2,
    "imm": 2,
    "izx": 2,
    "izy": 2,
    "abs": 3,
    "abx": 3,
    "aby": 3,
    "ind": 3,
}

OPCODES = {(n, md): k for k, (n, md) in OPS.items()}


class Asm:
    """Emit 6502 code. Resolve labels and check branch ranges in bytes()."""

    def __init__(self, org):
        self.org = self.pc = org
        self.labels = {}
        self.records = []

    def label(self, n):
        if n in self.labels:
            raise ValueError(f"Duplicate label {n}")
        self.labels[n] = self.pc
        return self

    def e(self, n, md="imp", v=None):
        if self.pc < 0 or self.pc + LENGTH[md] > 65536:
            raise ValueError("Instruction outside address space")
        if (v is None) != (LENGTH[md] == 1):
            raise ValueError(f"Invalid operand for {n} {md}")
        self.records.append((self.pc, OPCODES[n, md], md, v))
        self.pc += LENGTH[md]
        return self

    def d(self, bs):
        if self.pc < 0 or self.pc + len(bs) > 65536:
            raise ValueError("Data outside address space")
        self.records.append((self.pc, None, "data", bytes(bs)))
        self.pc += len(bs)

    def resolve(self, v):
        return self.labels[v] if isinstance(v, str) else v

    def bytes(self):
        out = bytearray()
        for pc, opcode, md, v in self.records:
            if md == "data":
                out += v
                continue
            out.append(opcode)
            if LENGTH[md] > 1:
                v = self.resolve(v)
                if md == "rel":
                    v -= pc + 2
                    if not -128 <= v <= 127:
                        raise ValueError(f"Branch out of range at ${pc:04X}")
                    v &= 255
                out += v.to_bytes(LENGTH[md] - 1, "little")
        return bytes(out)

    def i(self, n, v):
        return self.e(n, "imm", v)

    def a(self, n, v):
        return self.e(n, "abs", v)

    def z(self, n, v):
        return self.e(n, "zp", v)

    def x(self, n, v):
        return self.e(n, "abx", v)

    def y(self, n, v):
        return self.e(n, "aby", v)

    def br(self, n, v):
        return self.e(n, "rel", v)

    def call(self, a):
        return self.a("jsr", a)

    def go(self, a):
        return self.a("jmp", a)

    def ret(self):
        return self.e("rts")
