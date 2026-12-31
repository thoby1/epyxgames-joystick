"""Shared VICE monitor client, event fingerprints and joystick navigation."""

if not __debug__:
    raise RuntimeError("Run tests without -O or PYTHONOPTIMIZE")
import hashlib
import sys
from functools import lru_cache
import os
from pathlib import Path
import re
import select
import socket
import struct
import subprocess
import tempfile
import time
import zlib
from collections import deque
from contextlib import contextmanager

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from patch import TARGET
from source import cg_overlay, exit_control as control, overlay


CASES = [
    {
        "id": 1,
        "game": "SG1",
        "index": 3,
        "name": "Pole Vault",
        "entry": 28640,
        "digest": "1d58d2c753f94101",
        "probes": [47106, 47526, 49117, 49136],
    },
    {
        "id": 2,
        "game": "SG1",
        "index": 4,
        "name": "Platform Diving",
        "entry": 32736,
        "digest": "4aed741e39aae11e",
        "probes": [45233, 45257],
    },
    {
        "id": 3,
        "game": "SG1",
        "index": 5,
        "name": "4 x 400 m Relay",
        "entry": 22272,
        "digest": "38cf480e60c66567",
        "probes": [26440, 27022, 27033, 27054, 27064],
    },
    {
        "id": 4,
        "game": "SG1",
        "index": 6,
        "name": "100 m Dash",
        "entry": 28021,
        "digest": "1300b17a7b1d2ed0",
        "probes": [26440, 27022, 27033, 27054, 27064],
    },
    {
        "id": 5,
        "game": "SG1",
        "index": 7,
        "name": "Gymnastics",
        "entry": 16384,
        "digest": "80407c31b39b334c",
        "probes": [
            16898,
            17006,
            17042,
            17053,
            17189,
            17243,
            17470,
            17575,
            17662,
            17695,
            17859,
            18098,
            18222,
            18229,
            18333,
            19571,
        ],
    },
    {
        "id": 6,
        "game": "SG1",
        "index": 8,
        "name": "Freestyle Relay",
        "entry": 6096,
        "digest": "648ba665d343ac9d",
        "probes": [6218, 57876, 57890, 57902, 58842, 58921, 62573, 62583, 62603, 62659],
    },
    {
        "id": 7,
        "game": "SG1",
        "index": 9,
        "name": "100 m Freestyle",
        "entry": 6099,
        "digest": "9d0617e92575cc5c",
        "probes": [6218, 57876, 57890, 57902, 58842, 58921, 62573, 62583, 62603, 62659],
    },
    {
        "id": 8,
        "game": "SG1",
        "index": 10,
        "name": "Skeet Shooting",
        "entry": 28672,
        "digest": "2dfb5475d1652ba3",
        "probes": [29399, 29432],
    },
    {
        "id": 9,
        "game": "SG2",
        "index": 4,
        "name": "Triple Jump",
        "entry": 40448,
        "digest": "c749060d128899f6",
        "probes": [40659, 41992, 42018, 42136, 42149, 42166, 45434, 45450, 45460],
    },
    {
        "id": 10,
        "game": "SG2",
        "index": 5,
        "name": "Rowing",
        "entry": 37888,
        "digest": "c749060d128899f6",
        "probes": [38114, 38269, 38902, 40697, 41735, 42261, 42271],
    },
    {
        "id": 11,
        "game": "SG2",
        "index": 6,
        "name": "Javelin",
        "entry": 31488,
        "digest": "b27ad9699a3487e2",
        "probes": [34826, 34831, 35194, 35238],
    },
    {
        "id": 12,
        "game": "SG2",
        "index": 7,
        "name": "Equestrian",
        "entry": 7168,
        "digest": "8d4c8bf01ecf9e1f",
        "probes": [7872],
    },
    {
        "id": 13,
        "game": "SG2",
        "index": 8,
        "name": "High Jump",
        "entry": 25856,
        "digest": "d234cae27bdc0a43",
        "probes": [26479],
    },
    {
        "id": 14,
        "game": "SG2",
        "index": 9,
        "name": "Fencing",
        "entry": 4096,
        "digest": "db16831d7a28e744",
        "probes": [4356, 4368, 4467, 4476, 8521, 8528, 8553, 11013, 11854, 11889],
    },
    {
        "id": 15,
        "game": "SG2",
        "index": 10,
        "name": "Cycling",
        "entry": 37888,
        "digest": "c749060d128899f6",
        "probes": [38104, 38235, 38261, 39582, 42163, 42958, 44107, 44117],
    },
    {
        "id": 16,
        "game": "SG2",
        "index": 11,
        "name": "Kayaking",
        "entry": 28672,
        "digest": "51f68a64ddb7dd08",
        "probes": [31478, 31524],
    },
    {
        "id": 17,
        "game": "WG",
        "index": 4,
        "name": "Hot Dog",
        "entry": 4096,
        "digest": "0921bdbc9fe15c7c",
        "probes": [4304, 4312, 25522],
    },
    {
        "id": 18,
        "game": "WG",
        "index": 5,
        "name": "Biathlon",
        "entry": 4096,
        "digest": "0921bdbc9fe15c7c",
        "probes": [4319, 4327, 30980],
    },
    {
        "id": 19,
        "game": "WG",
        "index": 6,
        "name": "Speed Skating",
        "entry": 37888,
        "digest": "bb7c8d159a0cfee2",
        "probes": [38132, 38319, 38327, 38379, 39051, 40868, 41915, 42083, 42093],
    },
    {
        "id": 20,
        "game": "WG",
        "index": 7,
        "name": "Figure Skating",
        "entry": 4096,
        "digest": "2bfb5e3ff91c28cd",
        "probes": [4378, 4386, 20172],
    },
    {
        "id": 21,
        "game": "WG",
        "index": 8,
        "name": "Ski Jump",
        "entry": 4096,
        "digest": "0921bdbc9fe15c7c",
        "probes": [4349, 4357, 27830],
    },
    {
        "id": 22,
        "game": "WG",
        "index": 9,
        "name": "Free Skating",
        "entry": 4101,
        "digest": "995d89ad98e3c14e",
        "probes": [4378, 4386, 20172],
    },
    {
        "id": 23,
        "game": "WG",
        "index": 10,
        "name": "Bobsled",
        "entry": 4096,
        "digest": "0921bdbc9fe15c7c",
        "probes": [4336, 4344, 40624],
    },
    {
        "id": 24,
        "game": "WOG",
        "index": 3,
        "name": "Weight Lifting",
        "entry": 4096,
        "digest": "050df4807b1c6451",
        "probes": [4815, 6161, 6193],
    },
    {
        "id": 25,
        "game": "WOG",
        "index": 4,
        "name": "Barrel Jumping",
        "entry": 4096,
        "digest": "d834f219baf0bbe4",
        "probes": [
            5459,
            5516,
            6069,
            6081,
            6845,
            8218,
            8227,
            8239,
            8575,
            8601,
            8792,
            8812,
            8906,
            8913,
            10550,
        ],
    },
    {
        "id": 26,
        "game": "WOG",
        "index": 5,
        "name": "Cliff Diving",
        "entry": 4096,
        "digest": "ffd1c7617d70c0d1",
        "probes": [5458, 5487, 5661, 5681, 5705, 6667, 6782, 8069, 8392],
    },
    {
        "id": 27,
        "game": "WOG",
        "index": 6,
        "name": "Slalom Skiing",
        "entry": 32768,
        "digest": "13d880ba025ca14e",
        "probes": [61724, 61741, 61758, 61764],
    },
    {
        "id": 28,
        "game": "WOG",
        "index": 7,
        "name": "Log Rolling",
        "entry": 4096,
        "digest": "050df4807b1c6451",
        "probes": [4183, 11307, 11715, 12210, 12217, 12363, 12370, 12523, 12541, 12833],
    },
    {
        "id": 29,
        "game": "WOG",
        "index": 8,
        "name": "Bull Riding",
        "entry": 4096,
        "digest": "198d2f21f24b9297",
        "probes": [5580, 5631, 5811, 5862, 6006, 6034, 6553, 6562, 6592, 6831, 6857, 8931, 12215],
    },
    {
        "id": 30,
        "game": "WOG",
        "index": 9,
        "name": "Caber Toss",
        "entry": 4096,
        "digest": "c9c426e26838a225",
        "probes": [5624, 5645, 5666, 5672],
    },
    {
        "id": 31,
        "game": "WOG",
        "index": 10,
        "name": "Sumo Wrestling",
        "entry": 4096,
        "digest": "e6cadb31cc6bfd3f",
        "probes": [7236, 7245, 7759, 7778, 7792, 7810],
    },
    {
        "id": 32,
        "game": "CG",
        "index": 1,
        "name": "Half Pipe",
        "entry": 2560,
        "digest": "890edf52664419eb",
        "probes": [5639, 5661, 9874],
    },
    {
        "id": 33,
        "game": "CG",
        "index": 2,
        "name": "Foot Bag",
        "entry": 2560,
        "digest": "4f8efa8ceea50f21",
        "probes": [8425, 9070, 9178, 9531, 9647, 9677],
    },
    {
        "id": 34,
        "game": "CG",
        "index": 3,
        "name": "Surfing",
        "entry": 2560,
        "digest": "e3f243f0981de383",
        "probes": [3553, 3565, 4221, 4265],
    },
    {
        "id": 35,
        "game": "CG",
        "index": 4,
        "name": "Skating",
        "entry": 2560,
        "digest": "aae15c3bb22735cf",
        "probes": [4131, 4153, 7393, 7415],
    },
    {
        "id": 36,
        "game": "CG",
        "index": 5,
        "name": "BMX",
        "entry": 2560,
        "digest": "fd9f026d82869aea",
        "probes": [4986],
    },
    {
        "id": 37,
        "game": "CG",
        "index": 6,
        "name": "Flying Disk",
        "entry": 2560,
        "digest": "1b870c818b7836d3",
        "probes": [3671, 3693, 7437, 7459],
    },
]

# Menu checkpoints: stable poll loop, return instruction, practice/compete
# selection, per-event module offset, registration + confirmation addresses.
GAMES = {
    "SG1": dict(
        name="Summer Games I",
        f=0,
        loop=0x1693,
        ret=0x16EF,
        practice=2,
        compete=1,
        first=3,
        hook=0x3488,
        confirm=0x34BE,
        flag=0x37A2,
        yes=0x16EF,
    ),
    "SG2": dict(
        name="Summer Games II",
        f=1,
        loop=0x1AA5,
        ret=0x1AFB,
        practice=3,
        compete=2,
        first=4,
        hook=0x3BE2,
        confirm=0x3C18,
        flag=0x3EFF,
        yes=0x1AFB,
    ),
    "WG": dict(
        name="Winter Games",
        f=2,
        loop=0x1A84,
        ret=0x1ADA,
        practice=3,
        compete=2,
        first=4,
        hook=0x3BE2,
        confirm=0x3C18,
        flag=0x3EFF,
        yes=0x1ADA,
    ),
    "WOG": dict(
        name="World Games",
        f=3,
        loop=0x1B15,
        ret=0x1B6B,
        practice=3,
        compete=2,
        first=3,
        hook=0x3C22,
        confirm=0x3C58,
        flag=0x3F3F,
        yes=0x1B6B,
    ),
    "CG": dict(
        name="California Games",
        f=4,
        loop=0x1DBF,
        ret=0x1E06,
        practice=3,
        compete=2,
        first=1,
        hook=0x1B34,
        confirm=0x135A,
        flag=0x13A2,
        yes=0x1E06,
    ),
}
POLL, RET = 0x4082, 0x4085
UP, DOWN, LEFT, RIGHT, FIRE = 1, 2, 4, 8, 16
KEYS = (0x85, 0x89, 0x86, 0x8A, 0x87)


@lru_cache(maxsize=1)
def manifest():
    """Resolve VICE breakpoints from the same assembler labels as the patch."""
    io = control.io_helper()
    hold = control.hold_code(io.labels["opad01dc_known_pa"] + 2)
    cg = [control.cg_io_helper(menu) for menu in (True, False)]
    ram = cg_overlay.tramp(cg_overlay.code(), cg[1].labels["check"], cg[1].labels["opad01dc"] + 3)
    common = [cg_overlay.common(helper, control.CG_ACCEPT, ram) for helper in cg]
    return {
        "sha256": TARGET,
        "vars": {"state": control.STATE, "count": control.COUNT, "limit": control.LIMIT},
        "hold_labels": hold.labels,
        "guard_labels": control.guard_code(hold).labels,
        "io_labels": io.labels,
        "mux_labels": control.io_helper(mux=True).labels,
        "raster_labels": control.io_helper(mux=True, raster=True).labels,
        "overlay_labels": control.OVERLAY_CODE.labels,
        "overlay_flag": overlay.FLAG,
        "menu_labels": {key: control.menu_helper(key).labels for key in control.GAME[:4]},
        "cg_labels": {str(i): helper.labels for i, helper in enumerate(cg)},
        "cg_menu_limit": cg[0].labels["start_hold"] + 1,
        "cg_limit": cg[1].labels["start_hold"] + 1,
        "cg_fast": {"copy": cg[1].org, "install": 0x06AE},
        "cg_known_pa": ram.labels["known_pa"],
        "cg_accept_labels": control.cg_accepted(hold).labels,
        "cg_overlay_common": {str(i): common[int(i != 0)].labels for i in range(7)},
    }


class TestError(Exception):
    pass


class MonitorError(TestError):
    pass


class MonitorStatus(MonitorError):
    def __init__(self, cmd, status):
        self.cmd, self.status = cmd, status
        super().__init__("VICE command $%02X: status $%02X" % (cmd, status))


class Timeout(TestError):
    pass


class Jam(TestError):
    pass


def check(cond, msg):
    if not cond:
        raise TestError(msg)


def sha(b):
    return hashlib.sha256(b).hexdigest()


class TextMonitor:
    """Use the text monitor only for input; checkpoints remain binary."""

    prompt = re.compile(rb"\([A-Za-z0-9]+:\$[0-9a-fA-F]{4,8}\)\s*$")
    errors = re.compile(
        r"\b(error|unknown|illegal|invalid|not supported|not available|unrecognized|syntax|failed|cannot)\b|\^",
        re.I,
    )

    def __init__(self, port, timeout):
        self.sock = socket.create_connection(("127.0.0.1", port), timeout=min(timeout, 5))
        self.timeout = min(timeout, 5)
        self.sock.settimeout(self.timeout)

    def close(self):
        self.sock.close()

    def command(self, line):
        # Clear any stale prompt sent on a previous breakpoint; the new
        # prompt must arrive after this command.
        for _ in range(64):
            if not select.select([self.sock], [], [], 0)[0]:
                break
            if not self.sock.recv(65536):
                raise MonitorError("Text monitor closed the connection")
        self.sock.sendall(line.encode("ascii") + b"\n")
        output = bytearray()
        deadline = time.monotonic() + self.timeout
        while time.monotonic() < deadline:
            ready, _, _ = select.select([self.sock], [], [], max(0, deadline - time.monotonic()))
            if not ready:
                break
            b = self.sock.recv(65536)
            if not b:
                raise MonitorError("Text monitor closed the connection")
            output.extend(b)
            if len(output) > 262144:
                raise MonitorError("Unexpectedly long text monitor reply")
            if self.prompt.search(output):
                # A command can race an initial prompt. Drain a short
                # burst of additional output before checking the final reply.
                if select.select([self.sock], [], [], 0.035)[0]:
                    continue
                reply = output.decode("ascii", "replace").strip()
                if self.errors.search(reply):
                    raise MonitorError("Text monitor %s: %s" % (line, reply))
                return reply
        raise MonitorError("Text monitor did not respond to %s: %r" % (line, bytes(output[-300:])))


class Monitor:
    def __init__(self, sock, timeout):
        self.sock = sock
        self.timeout = timeout
        sock.settimeout(timeout)
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.rid = 0
        self.events = deque(maxlen=256)
        self.reg_ids = {}
        self.bank = 0
        self.joy_mode = None
        self.version = ()
        self.last_pc = None
        self.running = False
        self.io_inverted = True
        self.port_base = 1
        self.text = None
        self.text_cmd = None
        self.joy_probe = []

    def exact(self, n):
        out = bytearray()
        try:
            while len(out) < n:
                b = self.sock.recv(n - len(out))
                if not b:
                    raise MonitorError("VICE closed the connection")
                out.extend(b)
        except socket.timeout as exc:
            raise Timeout("VICE response timed out") from exc
        return bytes(out)

    def recv(self):
        stx, api, n, kind, err, rid = struct.unpack("<BBIBBI", self.exact(12))
        check(stx == 2 and api == 2 and n <= 8_000_000, "Invalid monitor response")
        return kind, err, rid, self.exact(n)

    def request(self, cmd, body=b"", response=None):
        self.rid += 1
        rid = self.rid
        self.sock.sendall(struct.pack("<BBIIB", 2, 2, len(body), rid, cmd) + body)
        while True:
            kind, err, got, data = self.recv()
            if got == 0xFFFFFFFF:
                if kind == 0x61:
                    raise Jam("CPU JAM at $%04X" % int.from_bytes(data[:2], "little"))
                self.events.append((kind, err, got, data))
                continue
            check(got == rid, "Unexpected monitor request ID")
            if err:
                raise MonitorStatus(cmd, err)
            check(
                kind == (cmd if response is None else response), "Unexpected monitor response type"
            )
            return data

    @staticmethod
    def table(data):
        check(len(data) >= 2, "Truncated table")
        count = int.from_bytes(data[:2], "little")
        i = 2
        for _ in range(count):
            check(i < len(data), "Truncated table")
            n = data[i]
            i += 1
            check(i + n <= len(data), "Truncated element")
            yield data[i : i + n]
            i += n

    def initialise(self, text_port, preferred="auto"):
        self.request(0x81)
        v = self.request(0x85)
        check(len(v) > 2 and v[0] >= 2 and len(v) >= v[0] + 1, "Invalid VICE version")
        self.version = tuple(v[1 : 1 + v[0]])
        print("   VICE version:", ".".join(map(str, self.version)), flush=True)
        check(self.version >= (3, 6), "VICE 3.6 or later required")
        banks = {
            b[3 : 3 + b[2]].decode("ascii", "replace").lower(): int.from_bytes(b[:2], "little")
            for b in self.table(self.request(0x82))
            if len(b) >= 3
        }
        check("ram" in banks, "VICE reported no RAM bank")
        self.bank = banks["ram"]
        self.io_bank = banks["io"]
        for b in self.table(self.request(0x83, b"\x00")):
            if len(b) >= 3:
                self.reg_ids[b[3 : 3 + b[2]].decode("ascii", "replace").upper()] = b[0]
        check(all(x in self.reg_ids for x in ("PC", "A", "X", "Y")), "Missing CPU registers")

        # Probe actual command support, regardless of reported version:
        # distribution builds can backport commands. Require both ports.
        def attempt(name, device, mode, base=1, text_cmd=None):
            self.joy_mode = mode
            self.port_base = base
            self.text_cmd = text_cmd
            try:
                for port in (1, 2):
                    self.resource_int("JoyPort%dDevice" % port, device)
                self.clear()
            except (MonitorError, OSError) as exc:
                self.joy_probe.append("%s: %s" % (name, exc))
                print("   Unavailable:", self.joy_probe[-1], flush=True)
                self.joy_mode = None
                return False
            print("   Joystick command available:", name, flush=True)
            self.joy_mode = mode
            return True

        if preferred in ("auto", "joystick"):
            if attempt("binary $A3", 1, "joystick"):
                return ".".join(map(str, self.version)), self.joy_mode
        if preferred in ("auto", "binary"):
            for base in (0, 1) if self.version[:2] == (3, 10) else (1, 0):
                if attempt("binary $A2 (port base %d)" % base, 37, "io-simulation", base):
                    return ".".join(map(str, self.version)), self.joy_mode + "-base" + str(base)
        if preferred in ("auto", "text"):
            try:
                self.text = TextMonitor(text_port, self.timeout)
                for command in ("joyport", "jpdb"):
                    # Verify that the text monitor recognizes this command.
                    # No state-changing CPU/debug commands are used here.
                    try:
                        reply = self.text.command("help " + command)
                        if command.lower() not in reply.lower():
                            raise MonitorError("No confirmed help for " + command)
                    except MonitorError as exc:
                        self.joy_probe.append(str(exc))
                        continue
                    if attempt("text " + command, 37, "io-text", 1, command):
                        return ".".join(map(str, self.version)), "io-text-" + command
            except (MonitorError, OSError) as exc:
                self.joy_probe.append("text monitor: " + str(exc))
        raise MonitorError("No joystick input method available. " + " | ".join(self.joy_probe))

    def resource_int(self, name, value):
        n = name.encode("ascii")
        self.request(0x52, bytes([1, len(n)]) + n + b"\x04" + struct.pack("<I", value))
        v = self.request(0x51, bytes([len(n)]) + n)
        check(
            len(v) >= 2 and v[0] == 1 and int.from_bytes(v[2 : 2 + v[1]], "little") == value,
            "Could not set " + name,
        )

    def registers(self):
        vals = {
            b[0]: int.from_bytes(b[1:3], "little")
            for b in self.table(self.request(0x31, b"\x00"))
            if len(b) >= 3
        }
        r = {k: vals.get(v) for k, v in self.reg_ids.items()}
        self.last_pc = r["PC"]
        return r

    def read(self, start, end=None):
        end = start if end is None else end
        v = self.request(0x01, struct.pack("<BHHBH", 0, start, end, 0, self.bank))
        check(
            len(v) == end - start + 3 and int.from_bytes(v[:2], "little") == end - start + 1,
            "Invalid RAM read at $%04X" % start,
        )
        return v[2:]

    def byte(self, a):
        return self.read(a)[0]

    def joy(self, mask, port=2):
        check(0 <= mask < 32 and port in (1, 2), "Invalid joystick input")
        if self.joy_mode == "joystick":
            self.request(0xA3, struct.pack("<BHH", port, mask, 0))
        elif self.joy_mode == "io-simulation":
            self.request(0xA2, struct.pack("<HH", port - 1 + self.port_base, 31 ^ mask))
        elif self.joy_mode == "io-text":
            self.text.command("%s %d $%02x" % (self.text_cmd, port, 31 ^ mask))
        else:
            raise MonitorError("No active joystick input method")

    def clear(self):
        self.joy(0, 1)
        self.joy(0, 2)

    def breakpoint(self, a):
        # Persistent until explicitly deleted, to make multi-target cleanup safe.
        b = self.request(0x12, struct.pack("<HHBBBBB", a, a, 1, 1, 4, 0, 0), response=0x11)
        check(len(b) >= 4, "Truncated checkpoint response")
        return int.from_bytes(b[:4], "little")

    def remove(self, n):
        self.request(0x13, struct.pack("<I", n))

    def wait_stop(self):
        deadline = time.monotonic() + self.timeout
        while time.monotonic() < deadline:
            kind, err, rid, b = self.events.popleft() if self.events else self.recv()
            if rid != 0xFFFFFFFF:
                raise MonitorError("Unexpected response while running")
            if kind == 0x61:
                raise Jam("CPU JAM at $%04X" % int.from_bytes(b[:2], "little"))
            if kind == 0x62:
                self.running = False
                self.last_pc = int.from_bytes(b[:2], "little")
                return self.last_pc
        raise Timeout("No stopped event from VICE")

    def advance(self, n):
        check(1 <= n <= 65535, "Invalid instruction count")
        self.events.clear()
        self.running = True
        self.request(0x71, struct.pack("<BH", 0, n))
        return self.wait_stop()

    def resume(self):
        self.events.clear()
        self.running = True
        self.request(0xAA)
        return self.wait_stop()

    def goto(self, *targets, repeat=False):
        targets = tuple(dict.fromkeys(targets))
        if not repeat and self.last_pc in targets:
            return self.last_pc
        if self.last_pc in targets:
            self.advance(1)
        ids = []
        try:
            for a in targets:
                ids.append(self.breakpoint(a))
            try:
                for _ in range(8):
                    hit = self.resume()
                    if hit in targets:
                        break
            except Timeout as exc:
                raise Timeout(
                    str(exc) + "; expected stop " + ", ".join("$%04X" % a for a in targets)
                ) from exc
            check(
                hit in targets,
                "Stopped at $%04X, expected %s" % (hit, ", ".join("$%04X" % a for a in targets)),
            )
            return hit
        finally:
            if not self.running:
                for n in ids:
                    self.remove(n)

    def bounded(self, targets, bursts, pattern=(0,), count=60000, port=2, clear_after=True):
        """Run fixed instruction batches; return actual checkpoint or None."""
        targets = tuple(dict.fromkeys(targets))
        if self.last_pc in targets:
            if clear_after:
                self.clear()
            return self.last_pc
        ids = []
        try:
            for a in targets:
                ids.append(self.breakpoint(a))
            for i in range(bursts):
                self.joy(pattern[i % len(pattern)], port)
                hit = self.advance(count)
                if hit in targets:
                    return hit
            return None
        finally:
            if not self.running:
                for n in ids:
                    self.remove(n)
                if clear_after:
                    self.clear()

    def screenshot(self, path):
        # Indexed 8-bit screen + VICE palette. PNG using stdlib only.
        if self.running:
            return False
        try:
            data = self.request(0x84, b"\x01\x00")
            pal = self.request(0x91, b"\x01")
            path.write_bytes(make_png(data, pal))
            return True
        except (OSError, TestError, ValueError, struct.error) as exc:
            print("   Screenshot unavailable:", exc, flush=True)
            return False


def make_png(data, pal):
    check(len(data) >= 21, "Truncated Display Get response")
    field_len, w, h, x, y, iw, ih, bpp = struct.unpack_from("<IHHHHHHB", data)
    pos = 4 + field_len
    check(
        bpp == 8 and 0 < w <= 2048 and 0 < h <= 2048 and pos + 4 <= len(data),
        "Invalid display format",
    )
    n = int.from_bytes(data[pos : pos + 4], "little")
    pixels = data[pos + 4 : pos + 4 + n]
    check(len(pixels) == n, "Truncated image: declared %d, received %d" % (n, len(pixels)))
    if n != w * h:
        if 0 < iw <= w and 0 < ih <= h and n == iw * ih:
            w, h = iw, ih
        elif h and n % h == 0 and w <= n // h <= w + 256:
            stride = n // h
            pixels = b"".join(pixels[i * stride : i * stride + w] for i in range(h))
        else:
            raise TestError(
                "Unexpected image buffer: debug %dx%d, inner %dx%d, offset %d/%d, %d bytes"
                % (w, h, iw, ih, x, y, n)
            )
    colors = [x[:3] for x in Monitor.table(pal) if len(x) >= 3]
    check(0 < len(colors) <= 256 and max(pixels) < len(colors), "Invalid palette")

    def chunk(typ, payload):
        return (
            struct.pack(">I", len(payload))
            + typ
            + payload
            + struct.pack(">I", zlib.crc32(typ + payload) & 0xFFFFFFFF)
        )

    raw = b"".join(b"\x00" + pixels[i * w : (i + 1) * w] for i in range(h))
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 3, 0, 0, 0))
        + chunk(b"PLTE", b"".join(colors))
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def video_candidates(args):
    if args.video_driver != "auto":
        return [None if args.video_driver == "system" else args.video_driver]
    # Batocera SDL builds may lack "dummy". First try the actual display:
    # never assume the dummy driver exists. If DISPLAY is unset, try :0
    # when the X socket exists; also allow SDL to choose KMSDRM itself.
    if args.display or os.environ.get("DISPLAY") or Path("/tmp/.X11-unix/X0").exists():
        return [None, "dummy"]
    return ["dummy", None]


def terminate(proc):
    if proc is None or proc.poll() is not None:
        return
    proc.terminate()
    try:
        proc.wait(timeout=4)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()


@contextmanager
def session(rom, args, case_dir, *, patched=True):
    # Isolate the cartridge and configuration for every VICE session.
    with tempfile.TemporaryDirectory(prefix="epyx-test-") as tmp:
        scratch = Path(tmp)
        cart = scratch / "private.crt"
        cart.write_bytes(rom)
        config = scratch / "vicerc"
        config.write_text("")
        proc = sock = lf = m = None
        errors = []
        try:
            for i, driver in enumerate(video_candidates(args)):
                port = free_port()
                text_port = free_port()
                while text_port == port:
                    text_port = free_port()
                log = case_dir / ("vice-%d.log" % (i + 1))
                env = os.environ.copy()
                env.update(HOME=str(scratch), XDG_CONFIG_HOME=str(scratch))
                # Do not force dummy audio: SDL may lack it too. Sound disabled.
                env.pop("SDL_AUDIODRIVER", None)
                if driver:
                    env["SDL_VIDEODRIVER"] = driver
                else:
                    env.pop("SDL_VIDEODRIVER", None)
                    if not env.get("DISPLAY") and Path("/tmp/.X11-unix/X0").exists():
                        env["DISPLAY"] = ":0"
                cmd = [
                    args.vice,
                    "-config",
                    str(config),
                    "-default",
                    "-console",
                    "+sound",
                    "-warp",
                    "+easyflashcrtwrite",
                    "-cartcrt",
                    str(cart),
                    "-initbreak",
                    "0x4082",
                    "-binarymonitor",
                    "-binarymonitoraddress",
                    "ip4://127.0.0.1:%d" % port,
                    "-remotemonitor",
                    "-remotemonitoraddress",
                    "ip4://127.0.0.1:%d" % text_port,
                ]
                cmd.append("-ntsc" if getattr(args, "region", "pal") == "ntsc" else "-pal")
                lf = log.open("wb")
                proc = subprocess.Popen(
                    cmd,
                    cwd=scratch,
                    env=env,
                    stdin=subprocess.PIPE,
                    stdout=lf,
                    stderr=subprocess.STDOUT,
                )
                until = time.monotonic() + args.timeout
                while time.monotonic() < until:
                    if proc.poll() is not None:
                        break
                    try:
                        sock = socket.create_connection(("127.0.0.1", port), timeout=0.5)
                        break
                    except OSError:
                        time.sleep(0.04)
                if sock is not None:
                    args.video_driver = (
                        driver or "system"
                    )  # subsequent sessions reuse working driver
                    break
                terminate(proc)
                lf.close()
                lf = None
                errors.append(
                    "%s: %s"
                    % (
                        driver or "system",
                        " | ".join(log.read_text(errors="replace").splitlines()[-5:]),
                    )
                )
            if not sock:
                raise MonitorError("VICE could not start: " + "; ".join(errors))
            m = Monitor(sock, args.timeout)
            m.text_port = text_port
            version, mode = m.initialise(text_port, args.joy_driver)
            m.registers()
            if patched:
                calibrate(m)
                print(
                    "   Joystick: NEUTRAL / DOWN / UP / NEUTRAL confirmed in C64 code", flush=True
                )
            yield m, version, mode
        finally:
            if m and m.text:
                m.text.close()
            if sock:
                sock.close()
            terminate(proc)
            if proc and proc.stdin:
                proc.stdin.close()
            if lf:
                lf.close()


def cassette_frame(m, mask):
    """One full cartridge input callback, then observe its actual return."""
    m.goto(POLL)
    m.joy(mask)
    m.goto(RET)
    a = m.registers()["A"]
    state = m.read(0x42EC, 0x42F0)
    return a, state[4], state[0], state[2]  # A, joystick sample, selection, armed


def wait_cassette_neutral(m):
    """The original GETIN can return a pending key at boot (e.g. $03).
    The joystick is armed only after the patched routine processes neutral.
    Do not move until that state has actually been observed.
    """
    m.clear()
    m.goto(POLL)
    check(
        m.read(POLL, POLL + 2) == b"\x20\xd3\x41", "Cartridge menu hook missing during calibration"
    )
    check(m.byte(0x42EC) == 0, "Cartridge menu is not on the first game at startup")
    for _ in range(16):
        a, s, index, armed = cassette_frame(m, 0)
        print(
            "   Startup | GETIN/return $%02X | joystick $%02X | cursor %d | armed %d"
            % (a, s, index, armed),
            flush=True,
        )
        check(index == 0, "Startup cursor changed without joystick input")
        # Never let a buffered function key select a different game.
        check(
            a not in KEYS + (0x8B, 0x88),
            "Pending keyboard choice $%02X; stopping before game selection" % a,
        )
        if a == 0 and s == 0 and armed == 1:
            return
    raise MonitorError("Cartridge menu did not arm on neutral joystick (16 polls)")


def calibrate(m):
    """Prove physical port 2 down/release/up/release and restore selection."""
    wait_cassette_neutral(m)
    for mask, wanted in ((DOWN, 1), (0, 1), (UP, 0), (0, 0)):
        a, s, index, armed = cassette_frame(m, mask)
        print(
            "   Input $%02X -> read $%02X | return $%02X | cursor %d | armed %d"
            % (mask, s, a, index, armed),
            flush=True,
        )
        check(
            s == mask and a == 0 and index == wanted and armed == 1,
            "Joystick calibration failed: input $%02X, read $%02X, return $%02X, cursor %d (expected %d), armed %d"
            % (mask, s, a, index, wanted, armed),
        )
    m.clear()


def confirm_title(m, hook, ret, armed_addr, expected, other, label):
    """Confirm default title option with real Fire, only after neutral arms it."""
    m.clear()
    m.goto(hook)
    helper = int.from_bytes(m.read(hook + 1, hook + 2), "little")
    check(
        m.byte(hook) == 0x20 and helper in ((0xC656, 0xC56C) if hook == 0xC637 else (0xC460,)),
        "%s: wrong hook at $%04X" % (label, hook),
    )
    if helper != 0xC56C:
        check(
            m.read(helper, helper + 2) == b"\xad\xfa\xdf",
            "%s: helper code missing at $%04X" % (label, helper),
        )
    print("   Helper code loaded:", label, flush=True)
    for _ in range(16):
        m.goto(hook)
        m.goto(ret)
        a = m.registers()["A"]
        check(a not in (expected, other), "%s: pending keyboard choice $%02X" % (label, a))
        if a == 0 and m.byte(armed_addr) == 1:
            break
    else:
        raise TestError("%s: joystick not armed" % label)
    m.goto(hook)
    m.joy(FIRE)
    m.goto(ret)
    a = m.registers()["A"]
    sample = m.byte(armed_addr + 1)
    check(
        a == expected and sample == FIRE,
        "%s: Fire returned $%02X, joystick $%02X (expected $%02X/$10)"
        % (label, a, sample, expected),
    )
    m.clear()
    print("   OK:", label, flush=True)


def cassette(m, g):
    m.goto(POLL)
    check(m.read(POLL, POLL + 2) == b"\x20\xd3\x41", "Cartridge menu hook missing")
    a, s, index, armed = cassette_frame(m, 0)
    check(
        s == 0 and a == 0 and index == 0 and armed == 1,
        "Cartridge menu: neutral gave sample $%02X, return $%02X, cursor %d, armed %d"
        % (s, a, index, armed),
    )
    for i in range(g["f"]):
        a, s, index, armed = cassette_frame(m, DOWN)
        check(
            s == DOWN and a == 0 and index == i + 1 and armed == 1,
            "Cursor did not move: sample $%02X, return $%02X, cursor %d (expected %d)"
            % (s, a, index, i + 1),
        )
        a, s, index, armed = cassette_frame(m, 0)
        check(s == 0 and a == 0 and index == i + 1, "Joystick was not released correctly")
    a, s, index, armed = cassette_frame(m, FIRE)
    check(
        s == FIRE and a == KEYS[g["f"]] and index == g["f"],
        "Fire selected the wrong game: sample $%02X, return $%02X, cursor %d (expected $%02X, %d)"
        % (s, a, index, KEYS[g["f"]], g["f"]),
    )
    m.goto(0x4100)
    check(m.byte(0xFC) == g["f"], "Wrong game index from cartridge menu")
    m.clear()
    print("   OK: cartridge menu selected " + g["name"], flush=True)
    confirm_title(m, 0xC637, 0xC63A, 0xC5ED, 0x4E, 0x59, "READ DOCS? NO")


def boot_game(m, key, g, *, patched=True):
    if key == "SG1":
        confirm_title(m, 0xC437, 0xC43A, 0xC3FC, 0x53, 0x41, "STANDARD")
        m.goto(0xC10E)
        m.joy(FIRE)
        m.goto(0xC120)
        m.clear()
    elif key == "SG2":
        p = m.goto(0x5F91, 0x9FAE)
        m.joy(FIRE)
        m.goto(0x5FA3 if p == 0x5F91 else 0x9FC0)
        m.clear()
        p = m.goto(0x7624, g["loop"])
        if p == 0x7624:
            # Opening animation requires release before next Fire.
            m.goto(0x7624, repeat=True)
            m.joy(FIRE)
            m.goto(0x763E)
            m.clear()
    elif key == "WG":
        m.goto(0x3F75)
        m.joy(FIRE)
        m.goto(0x3F92)
        m.clear()
        p = m.goto(0x85DF, g["loop"])
        if p == 0x85DF:
            m.joy(FIRE)
            m.goto(0x85DC)
            m.clear()
    elif key == "WOG":
        m.goto(0x1099)
        m.joy(FIRE)
        m.goto(0x10B1)
        m.clear()
    else:
        m.goto(0x0D70)
        m.joy(FIRE)
        m.goto(0x0AF9)
        m.clear()
    m.goto(g["loop"])
    if not patched:
        return
    addr = 0x3E00 if key == "CG" else 0xC900
    check(
        m.read(g["hook"], g["hook"] + 2) == b"\x20" + struct.pack("<H", addr),
        "Game's name-entry overlay is not installed",
    )


def choose(m, key, g, choice):
    loop, ret = g["loop"], g["ret"]
    m.clear()
    m.goto(loop)
    if key == "CG":
        # Wait on input latch, not tight polling loop; IRQ samples actual pins.
        for _ in range(12):
            pos = m.byte(0x27)
            if pos == choice:
                break
            m.joy(DOWN)
            m.goto(0x1DC6)
            m.clear()
            m.goto(loop)
            # release must settle over IRQ frames; no writes to input latch.
            m.advance(60000)
            m.goto(loop)
        check(m.byte(0x27) == choice, "CG: cursor did not reach the selected row")
        m.joy(FIRE)
        m.goto(ret)
        check(m.byte(0x27) == choice, "CG: Fire confirmed the wrong row")
        m.clear()
        return
    check(choice <= m.byte(0x31), "Menu choice outside the list")
    # Poll loop executes once per raster frame; release before next move.
    for _ in range(12):
        if m.byte(0x30) == choice:
            break
        m.joy(DOWN)
        current = m.byte(0x30)
        for _ in range(30):
            m.goto(loop, repeat=True)
            if m.byte(0x30) != current:
                break
        check(m.byte(0x30) != current, "Menu cursor did not respond to Down")
        m.clear()
        for _ in range(3):
            m.goto(loop, repeat=True)
    check(m.byte(0x30) == choice, "Menu cursor did not reach row %d" % choice)
    m.joy(FIRE)
    m.goto(ret)
    check(m.registers()["X"] == choice, "Fire confirmed the wrong row")
    m.clear()


# Read-only checkpoints belonging to the selected-name overlays.
NAME_STATE = {"SG1": 0x3D9F, "SG2": 0x406B, "WG": 0x5E5F, "WOG": 0x429F, "CG": 0x3F27}


def name_length(m, key):
    return m.byte(0x24 if key == "CG" else 0x25)


def name_address(m, key):
    return int.from_bytes(m.read(0x11, 0x12), "little") if key == "CG" else 0x0417


def check_suggestion(m, key, index):
    check(m.byte(NAME_STATE[key]) == 1, "Default name not selected")
    check(name_length(m, key) == 0, "Suggested name was committed too early")
    if key == "CG":
        check(m.byte(0x1168) == 0x42, "Bitmap raster split did not include both help rows")
        font = m.read(0x9500, 0x96FF)
        for addr, phrase in [
            (0xE008, b"PRESS FIRE TO ACCEPT"),
            (0xE148, b"DOWN AND FIRE TO FINISH"),
        ]:
            expected = b"".join(font[(c & 63) * 8 : (c & 63) * 8 + 8] for c in phrase)
            check(
                m.read(addr, addr + len(expected) - 1) == expected,
                "Bitmap instruction glyphs incorrect",
            )
        check(m.read(0xCC1B, 0xCC22) == bytes([1]) * 8, "Bitmap selection colors incorrect")
        addr = name_address(m, key)
        check(
            m.read(addr, addr + 7) == b" " * 8,
            "Suggested name leaked into the native player record",
        )
    else:
        check(m.read(0x0400, 0x0413) == b"PRESS FIRE TO ACCEPT", "Accept instruction missing")
        check(m.read(0x0428, 0x043E) == b"DOWN AND FIRE TO FINISH", "Finish instruction missing")
        check(
            m.byte({"SG1": 0x3339, "SG2": 0x3A93, "WG": 0x3A93, "WOG": 0x3AD3}[key]) == 0x42,
            "Character raster split not adjusted",
        )
        check(
            m.read(0x0417, 0x041E) == ("PLAYER %d" % (index + 1)).encode(),
            "Wrong selected suggestion",
        )
        # VICE's I/O bank exposes current color RAM (only the low nibble is meaningful).
        old = m.bank
        m.bank = m.io_bank
        try:
            check(
                all(c & 15 == 3 for c in m.read(0xD817, 0xD81E)), "Selected name colors incorrect"
            )
        finally:
            m.bank = old


def ready_name(m, key, g, index):
    # The character-mode games perform one native row redraw before editing.
    # Wait for the legitimate ready/neutral poll instead of assuming its timing.
    m.clear()
    m.goto(g["hook"])
    for _ in range(12):
        m.goto(g["hook"], repeat=True)
        if m.byte(NAME_STATE[key]) == 1 and m.byte(NAME_STATE[key] + 1) == 1:
            break
    else:
        raise TestError("Name field did not become ready")
    check_suggestion(m, key, index)


def confirm_flag(m, key, g):
    m.goto(g["flag"])
    m.joy(FIRE)
    m.goto(
        0x13A6 if key == "CG" else {"SG1": 0x37AB, "SG2": 0x3F0B, "WG": 0x3F0B, "WOG": 0x3F4B}[key]
    )
    m.clear()


def name_registration(m, key, g):
    hook = g["hook"]
    confirm = g["confirm"]
    ready_name(m, key, g, 0)
    m.joy(FIRE)
    m.goto(hook, repeat=True)
    m.clear()
    m.goto(confirm)
    if key == "CG":
        check(m.byte(0x24) == 8, "v1.0 CG default name has incorrect length")
        check(m.read(0x0800, 0x0807) == b"PLAYER 1", "CG: automatic name was not saved")
    else:
        check(m.read(0x0428, 0x044F) == bytes([0x5E]) * 40, "Flag stripe not restored")
        check(
            m.byte({"SG1": 0x3339, "SG2": 0x3A93, "WG": 0x3A93, "WOG": 0x3AD3}[key]) == 0x40,
            "Character raster split not restored",
        )
        check(m.read(0x0417, 0x041E) == b"PLAYER 1", "Automatic name was not PLAYER 1")
    # Wait for original flag/sponsor prompt then confirm by Fire.
    m.goto(g["flag"])
    m.joy(FIRE)
    # For CG sponsor polling is interrupt driven; for all four other games
    # player count is incremented after the original flag confirmation.
    if key == "CG":
        m.goto(0x13A6)
        m.clear()
    else:
        after = {"SG1": 0x37AB, "SG2": 0x3F0B, "WG": 0x3F0B, "WOG": 0x3F4B}[key]
        m.goto(after)
        m.clear()
    ready_name(m, key, g, 1)
    count = m.byte(0x10 if key == "CG" else 0x081E)
    check(count == 1, "Expected one registered player, got %d" % count)
    m.joy(DOWN | FIRE)
    m.goto(hook, repeat=True)
    m.clear()
    m.goto(confirm)
    check(name_length(m, key) == 0, "Finish committed the unaccepted suggestion")
    # Existing 'Is this correct?' prompt – confirm Yes (first entry).
    m.goto(g["loop"])
    choose(m, key, g, 0)
    check(m.byte(0x081D if key == "CG" else 0x081E) == 1, "Player count was not preserved")


def dispatch_event(m, key, g, event, mode, players=1):
    # WOG native travelogue toggle: disable travelogue to isolate sport
    # launch. This is a normal menu action, not a loader patch.
    if key == "WOG" and m.byte(0x087F) == 0:
        choose(m, key, g, 6)
        m.goto(g["loop"])
        check(m.byte(0x087F) != 0, "Travelogue choice did not change")
    choose(m, key, g, g["practice" if mode == "practice" else "compete"])
    if mode == "competition":
        if players == 1:
            name_registration(m, key, g)
        else:
            from tournament_driver import register_players

            register_players(m, key, g, players)
    m.goto(g["loop"])
    choice = event["index"] - g["first"]
    choose(m, key, g, choice)
    if key == "CG":
        m.goto(0x2255)
        check(m.registers()["X"] == event["index"], "Wrong CG loader index")
        m.goto(0x06AE)
        check(m.byte(0x05A0) == event["index"], "Wrong CG module loaded")
    else:
        m.goto(0x0903)
        expected = event["index"] + (1 if key == "WOG" else 0)
        check(m.registers()["X"] == expected, "Wrong native loader index")
    m.goto(event["entry"])
    check(
        sha(m.read(event["entry"], event["entry"] + 7))[:16] == event["digest"],
        "Event module entry fingerprint mismatch",
    )
    return "PASS"
