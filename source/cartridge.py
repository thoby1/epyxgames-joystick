"""Address the 8 KiB CHIP packets of an EasyFlash cartridge."""

import struct


def u16(value):
    return value.to_bytes(2, "little")


def jsr(address):
    return b"\x20" + u16(address)


def jmp(address):
    return b"\x4c" + u16(address)


class Cartridge:
    def __init__(self, original):
        self.data = bytearray(original)
        self.offsets = {}
        self.written = set()
        pos = int.from_bytes(original[16:20], "big")
        while pos < len(original):
            tag, size, _, bank, address, length = struct.unpack_from(">4sIHHHH", original, pos)
            if (
                tag != b"CHIP"
                or size != length + 16
                or length != 8192
                or pos + size > len(original)
                or (bank, address) in self.offsets
            ):
                raise ValueError("Invalid EasyFlash packet.")
            self.offsets[bank, address] = pos + 16
            pos += size

    def offset(self, bank, address):
        return self.offsets[bank, address & 0xE000] + (address & 0x1FFF)

    def read(self, bank, address, size):
        start = self.offset(bank, address)
        return bytes(self.data[start : start + size])

    def write(self, bank, address, data, expected=None):
        start = self.offset(bank, address)
        end = start + len(data)
        span = range(start, end)
        if (address & 0x1FFF) + len(data) > 8192:
            raise ValueError(f"Write crosses CHIP boundary at {bank}:${address:04X}")
        if expected is not None and self.data[start:end] != expected:
            raise ValueError(f"Unexpected data at {bank}:${address:04X}")
        if not self.written.isdisjoint(span) and expected is None:
            raise ValueError(f"Unchecked overlapping write at {bank}:${address:04X}")
        self.written.update(span)
        self.data[start:end] = data

    def fill(self, bank, address, data, byte=0xFF):
        self.write(bank, address, data, bytes([byte]) * len(data))

    def cache_menu(self):
        """Keep the decoded California Games menu in banks 49–52 for a fast return."""
        packed = (
            self.read(41, 0x8700, 0x1900)
            + self.read(41, 0xA000, 0x2000)
            + self.read(42, 0x8000, 0x7FE)
        )
        menu = unpack_menu(packed)
        for i in range(0, len(menu), 8192):
            self.fill(49 + i // 16384, 0x8000 + i % 16384, menu[i : i + 8192])


def unpack_menu(data):
    """Decode the menu backwards, starting at the stored end address."""
    packed = bytearray([128, 0]) + data
    end = packed.pop() * 256 + packed.pop()
    buf = packed.pop()

    def bits(n):
        nonlocal buf
        value = 0
        for _ in range(n):
            if buf == 1:
                buf = 256 + packed.pop()
            value = 2 * value + (buf & 1)
            buf >>= 1
        return value

    widths, bases = [], []
    for i in range(52):
        if i % 16 == 0:
            base = 1
        bases.append(base)
        width = bits(4)
        widths.append(width)
        base += 1 << width

    def number(i):
        return bases[i] + bits(widths[i])

    output = bytearray()
    while True:
        if bits(1):
            output.append(packed.pop())
            continue
        i = 0
        while not bits(1):
            i += 1
        if i == 16:
            break
        if i == 17:
            for _ in range(bits(16)):
                output.append(packed.pop())
            continue
        length = number(i)
        offset = number(48 + bits(2) if length == 1 else (32 if length == 2 else 16) + bits(4))
        for _ in range(length):
            output.append(output[-offset])
    if packed or end != 0xCBF5 or len(output) != 0xC1F5:
        raise ValueError("Unexpected California Games menu layout")
    output.reverse()
    return output
