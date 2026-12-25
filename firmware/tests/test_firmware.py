"""Run the Gallery Box firmware under CPython with simulated hardware.

    python3 firmware/tests/test_firmware.py

No Pico needed: machine, framebuf, sdcard and vfs are replaced by small fakes.
The "microSD card" is a temporary folder, the "panel" decodes the SSD1680
commands the firmware sends over SPI, time is simulated, and a rising edge on
DONE while on battery stops the run like a real power cut. The converter tests
run only when Pillow is installed. This checks logic, not hardware.
"""

import importlib
import importlib.util
import math
import os
import random
import shutil
import struct
import sys
import tempfile
import types
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
FIRMWARE = os.path.dirname(HERE)
W, H, ROW, SIZE = 128, 296, 16, 4736


class PowerCut(BaseException):
    """DONE went high on battery: the TPL5110 switched the power off."""


# ---------------------------------------------------------------------------
# Simulated board
# ---------------------------------------------------------------------------
class Panel:
    def __init__(self):
        self.connected = True
        self.used = False
        self.asleep = False
        self.lost = ()          # commands that never reach the panel
        self.busy_delay = 0     # ms from the refresh command to BUSY going high
        self.busy_from = 0
        self.busy_until = 0
        self.ram = bytearray(SIZE)
        self.commands = []      # [command, bytearray(data)]
        self.shown = []         # RAM contents at each refresh
        self.shown_at = []      # and when it started (ms)
        self.border = []        # 0x3C value at each refresh

    def write(self, dc, data):
        self.used = True
        if dc == 0:
            for c in data:
                if c in self.lost:
                    continue
                self.commands.append([c, bytearray()])
                board.log.append(("cmd", c))
                if c == 0x12:
                    self.busy_from, self.busy_until = board.now, board.now + 3
                elif c == 0x20:
                    assert not self.asleep, "refresh while in deep sleep"
                    self.shown.append(bytes(self.ram))
                    self.shown_at.append(board.now)
                    self.border.append(self.last(0x3C))
                    self.busy_from = board.now + self.busy_delay
                    self.busy_until = self.busy_from + 2000
                elif c == 0x10:
                    assert board.now >= self.busy_until, "deep sleep during a refresh"
        else:
            cmd = self.commands[-1]
            cmd[1] += data
            if cmd[0] == 0x24:
                self.ram[:] = cmd[1][:SIZE] + self.ram[len(cmd[1]):]
            elif cmd[0] == 0x10 and cmd[1][:1] == b"\x01":
                self.asleep = True

    def last(self, command):
        for c, data in reversed(self.commands):
            if c == command:
                return bytes(data)
        return None

    def busy(self):
        return (not self.connected) or self.asleep or self.busy_from <= board.now < self.busy_until


class Board:
    def reset(self):
        self.irqs = {}             # pin -> interrupt handler
        self._card_detect = 0
        self.now = 0.0
        self.usb = False
        self.wireless = False
        self.vbat = 3.9
        self.card = "ok"           # ok | absent | broken | not-fat
        self.levels = {}
        self.log = []              # ("pin", id, value) / ("spi", bus) / ("mount"|"umount",)
        self.mounted = False
        self.panel = Panel()
        self.on_sleep = None

    @property
    def card_detect(self):
        return self._card_detect

    @card_detect.setter
    def card_detect(self, level):
        changed = level != self._card_detect
        self._card_detect = level
        if changed:
            self.interrupt(22)

    def interrupt(self, pid):
        if self.irqs.get(pid):
            self.irqs[pid]()

    def read_pin(self, pid):
        if pid == 13:
            return 1 if self.panel.busy() else 0
        if pid == 22:
            return self.card_detect
        if pid == 24:
            return 0 if self.wireless else int(self.usb)
        if pid == "WL_GPIO2":
            return int(self.usb)
        return self.levels.get(pid, 0)

    def write_pin(self, pid, value):
        value = 1 if value else 0
        old = self.levels.get(pid, 0)
        self.levels[pid] = value
        self.log.append(("pin", pid, value))
        if pid == 12 and old == 0 and value == 1:   # reset released: panel wakes
            self.panel.asleep = False
            self.panel.busy_from, self.panel.busy_until = self.now, self.now + 2
        if pid == 15 and old == 0 and value == 1 and not self.usb:
            raise PowerCut()

    def done_edges(self):
        return [e for e in self.log if e[:2] == ("pin", 15) and e[2] == 1]


board = Board()
board.reset()


# --- fake MicroPython modules ------------------------------------------------
class Pin:
    IN, OUT, PULL_UP, PULL_DOWN = 0, 1, 1, 2
    IRQ_FALLING, IRQ_RISING = 4, 8

    def __init__(self, pid, mode=-1, pull=-1, value=None):
        if isinstance(pid, str) and not (pid == "WL_GPIO2" and board.wireless):
            raise ValueError("unknown named pin")
        self.id = pid
        board.log.append(("new-pin", pid, mode))
        if value is not None:
            self.value(value)

    def init(self, mode=-1, pull=-1, value=None):
        if value is not None:
            self.value(value)

    def value(self, v=None):
        if v is None:
            return board.read_pin(self.id)
        board.write_pin(self.id, v)

    __call__ = value

    def irq(self, handler=None, trigger=IRQ_FALLING | IRQ_RISING, hard=False):
        board.irqs[self.id] = handler and (lambda: handler(self))


class SPI:
    def __init__(self, bus, baudrate=1_000_000, polarity=0, phase=0, sck=None, mosi=None, miso=-1):
        self.bus = bus
        board.log.append(("spi", bus))

    def init(self, **kwargs):
        pass

    def write(self, data):
        if self.bus == 1 and board.levels.get(9, 1) == 0:
            board.panel.write(board.levels.get(8, 0), bytes(data))


class ADC:
    """GP26 behind the 100k/100k divider and C5 (100 nF). Like MicroPython 1.22 and
    1.23, ADC(26) with a plain number leaves the pad's pull-down (about 60k) on, which
    loads the divider; ADC(Pin(26)) switches it off, and the pin then recovers to
    VBAT / 2 with a 5 ms time constant."""

    def __init__(self, source):
        self.pin = isinstance(source, Pin)
        assert (source.id if self.pin else source) == 26
        self.since = board.now

    def read_u16(self):
        low_r7 = 100e3 * 60e3 / (100e3 + 60e3)          # R7 with the pull-down across it
        volts = board.vbat * low_r7 / (100e3 + low_r7)
        if self.pin:
            settled = board.vbat / 2
            volts = settled - (settled - volts) * math.exp(-(board.now - self.since) / 5.0)
        return max(0, min(65535, int(volts / 3.3 * 65535)))


machine = types.ModuleType("machine")
machine.Pin, machine.SPI, machine.ADC = Pin, SPI, ADC


class FrameBuffer:
    """MONO_HLSB only (bit 7 = leftmost pixel); text() draws a block per character."""

    def __init__(self, buf, width, height, fmt):
        self.buf, self.w, self.h = buf, width, height

    def pixel(self, x, y, c=None):
        if not (0 <= x < self.w and 0 <= y < self.h):
            return None
        i, bit = (y * self.w + x) >> 3, 0x80 >> (x & 7)
        if c is None:
            return 1 if self.buf[i] & bit else 0
        self.buf[i] = (self.buf[i] | bit) if c else (self.buf[i] & ~bit)

    def fill_rect(self, x, y, w, h, c):
        for yy in range(y, y + h):
            for xx in range(x, x + w):
                self.pixel(xx, yy, c)

    def fill(self, c):
        self.buf[:] = bytes([0xFF if c else 0]) * len(self.buf)

    def rect(self, x, y, w, h, c):
        self.fill_rect(x, y, w, 1, c)
        self.fill_rect(x, y + h - 1, w, 1, c)
        self.fill_rect(x, y, 1, h, c)
        self.fill_rect(x + w - 1, y, 1, h, c)

    def hline(self, x, y, w, c):
        self.fill_rect(x, y, w, 1, c)

    def text(self, s, x, y, c):
        for n, ch in enumerate(s):
            assert 0 <= x + 8 * n and x + 8 * n + 8 <= self.w, "text outside the panel: %r" % s
            if ch != " ":
                self.fill_rect(x + 8 * n + 1, y, 6, 7, c)


framebuf = types.ModuleType("framebuf")
framebuf.FrameBuffer, framebuf.MONO_HLSB = FrameBuffer, 0


class SDCard:
    def __init__(self, spi, cs, baudrate=0):
        if board.card == "absent":
            raise OSError("no SD card")
        if board.card == "broken":
            raise OSError("timeout waiting for v2 card")


sdcard = types.ModuleType("sdcard")
sdcard.SDCard = SDCard


def _vfs_fat(card):
    if board.card == "not-fat":
        raise OSError(19, "ENODEV")
    return ("fat", card)


def _vfs_mount(fs, path):
    # The card's files are only reachable while it is mounted, like on the Pico.
    assert not board.mounted
    os.symlink(board.card_dir, path)
    board.mounted = True
    board.log.append(("mount",))


def _vfs_umount(path):
    if not board.mounted:
        raise OSError(22, "EINVAL")
    os.remove(path)
    board.mounted = False
    board.log.append(("umount",))


vfs = types.ModuleType("vfs")
vfs.VfsFat, vfs.mount, vfs.umount = _vfs_fat, _vfs_mount, _vfs_umount

utime = types.ModuleType("time")


def _sleep_ms(ms):
    board.now += ms
    if board.on_sleep:
        board.on_sleep()


utime.ticks_ms = lambda: int(board.now)
utime.ticks_diff = lambda a, b: a - b
utime.ticks_add = lambda a, b: a + b
utime.sleep_ms = _sleep_ms
utime.sleep_us = lambda us: _sleep_ms(us / 1000)

micropython = types.ModuleType("micropython")
micropython.const = lambda x: x

sys.modules.update(machine=machine, framebuf=framebuf, sdcard=sdcard, vfs=vfs,
                   micropython=micropython)
sys.path.insert(0, FIRMWARE)
import epd2in9  # noqa: E402
import gallery  # noqa: E402

epd2in9.time = utime


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def write_bmp(path, white, top_down=False, white_first=False, width=W, height=H, bpp=1):
    """Independent little BMP writer; white(x, y) -> True for a white pixel."""
    stride = (width * bpp + 31) // 32 * 4
    rows = []
    for y in range(height):
        row = bytearray(stride)
        if bpp == 1:
            for x in range(width):
                if bool(white(x, y)) != white_first:
                    row[x >> 3] |= 0x80 >> (x & 7)
        rows.append(bytes(row))
    data = b"".join(rows if top_down else rows[::-1])
    palette = b"\xff\xff\xff\x00\x00\x00\x00\x00" if white_first else b"\x00\x00\x00\x00\xff\xff\xff\x00"
    offset = 14 + 40 + 8
    head = b"BM" + struct.pack("<IHHI", offset + len(data), 0, 0, offset)
    info = struct.pack("<IiiHHIIiiII", 40, width, -height if top_down else height, 1, bpp, 0,
                       len(data), 2835, 2835, 2, 0)
    with open(path, "wb") as f:
        f.write(head + info + palette + data)


def panel_image(white):
    buf = bytearray(SIZE)
    for y in range(H):
        for x in range(W):
            if white(x, y):
                buf[y * ROW + (x >> 3)] |= 0x80 >> (x & 7)
    return bytes(buf)


def pattern(seed):
    rnd = random.Random(seed)
    cells = [[rnd.random() < 0.5 for _ in range(W // 4)] for _ in range(H // 4)]
    return lambda x, y: cells[y // 4][x // 4]


class Base(unittest.TestCase):
    def setUp(self):
        board.reset()
        self.tmp = tempfile.mkdtemp()
        board.card_dir = os.path.join(self.tmp, "card")
        os.makedirs(os.path.join(board.card_dir, "images"))
        os.makedirs(os.path.join(self.tmp, "flash"))
        self.settings = {"FLIP_180": False, "BLACK_BORDER": True, "USB_INTERVAL_MIN": 60}
        self._streams = sys.stdout, sys.stderr
        sys.stdout = sys.stderr = open(os.devnull, "w")  # the firmware prints a lot
        self.boot()

    def tearDown(self):
        sys.stdout.close()
        sys.stdout, sys.stderr = self._streams
        shutil.rmtree(self.tmp)

    def boot(self):
        """Power-up: fresh module state, DONE low (pull-down), panel out of deep sleep."""
        board.levels[15] = 0
        board.panel.asleep = False
        board.panel.used = False
        importlib.reload(gallery)
        gallery.time = utime
        gallery.SD_MOUNT = os.path.join(self.tmp, "sd")
        gallery.SCREEN_FILE = os.path.join(self.tmp, "flash", "gallery-screen.txt")
        for name, value in self.settings.items():
            setattr(gallery, name, value)

    def add_picture(self, name, white, **kw):
        write_bmp(os.path.join(board.card_dir, "images", name), white, **kw)

    def wake(self):
        """One battery wake-up from power-on to power cut; returns the simulated ms it took."""
        self.boot()
        start = board.now
        with self.assertRaises(PowerCut):
            gallery.main()
        self.assertFalse(board.mounted, "card still mounted at power-off")
        if board.panel.used:
            self.assertTrue(board.panel.asleep, "panel not asleep at power-off")
        return board.now - start

    def state(self):
        with open(os.path.join(board.card_dir, "gallery-state.txt")) as f:
            return f.read().strip()


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------
class TestImages(Base):
    def test_bmp_variants_load_identically(self):
        img = pattern(1)
        want = panel_image(img)
        for i, kw in enumerate([{}, {"top_down": True}, {"white_first": True},
                                {"top_down": True, "white_first": True}]):
            path = os.path.join(self.tmp, "v%d.bmp" % i)
            write_bmp(path, img, **kw)
            buf = bytearray(SIZE)
            gallery.load_bmp(path, buf)
            self.assertEqual(bytes(buf), want, kw)

    def test_bmp_rejects_other_files(self):
        cases = [dict(width=296, height=128), dict(bpp=8), dict(height=200)]
        for i, kw in enumerate(cases):
            path = os.path.join(self.tmp, "bad%d.bmp" % i)
            write_bmp(path, lambda x, y: 1, **kw)
            with self.assertRaises(ValueError):
                gallery.load_bmp(path, bytearray(SIZE))
        path = os.path.join(self.tmp, "text.bmp")
        with open(path, "w") as f:
            f.write("hello")
        with self.assertRaises(ValueError):
            gallery.load_bmp(path, bytearray(SIZE))
        path = os.path.join(self.tmp, "short.bmp")
        write_bmp(path, lambda x, y: 1)
        with open(path, "r+b") as f:
            f.truncate(3000)
        with self.assertRaises(ValueError):
            gallery.load_bmp(path, bytearray(SIZE))

    def test_rotate180(self):
        img = pattern(2)
        buf = bytearray(panel_image(img))
        gallery.rotate180(buf)
        self.assertEqual(bytes(buf), panel_image(lambda x, y: img(W - 1 - x, H - 1 - y)))
        gallery.rotate180(buf)
        self.assertEqual(bytes(buf), panel_image(img))

    def test_next_name(self):
        names = ["b.bmp", "A.bmp", "c.BMP"]
        self.assertEqual(gallery.next_name(names, ""), "A.bmp")
        self.assertEqual(gallery.next_name(names, "a.bmp"), "b.bmp")
        self.assertEqual(gallery.next_name(names, "b.bmp"), "c.BMP")
        self.assertEqual(gallery.next_name(names, "c.bmp"), "A.bmp")       # wraps
        self.assertEqual(gallery.next_name(names, "bb.bmp"), "c.BMP")      # last one deleted
        self.assertIsNone(gallery.next_name([], "x"))

    def test_picture_filter(self):
        d = os.path.join(board.card_dir, "images")
        for name in ("a.bmp", "._a.bmp", ".hidden.bmp", "notes.txt", "B.BMP"):
            open(os.path.join(d, name), "w").close()
        self.assertEqual(sorted(gallery._pictures(d)), ["B.BMP", "a.bmp"])


class TestBattery(Base):
    def test_cycle_in_name_order_and_power_off(self):
        imgs = {"b.bmp": pattern(3), "a.bmp": pattern(4), "C.bmp": pattern(5)}
        for name, img in imgs.items():
            self.add_picture(name, img)
        times = []
        for expected in ("a.bmp", "b.bmp", "C.bmp", "a.bmp"):
            times.append(self.wake())
            self.assertEqual(board.panel.shown[-1], panel_image(imgs[expected]))
            self.assertEqual(self.state(), expected)
        self.assertEqual(len(board.done_edges()), 4)
        self.assertEqual(board.panel.border, [b"\x04"] * 4)  # black border
        self.assertLess(max(times), 2600)  # simulated waits: ~2 s refresh + resets
        # The panel is put to sleep, and the card unmounted, before DONE.
        last_sleep = max(i for i, e in enumerate(board.log) if e == ("cmd", 0x10))
        done = max(i for i, e in enumerate(board.log) if e == ("pin", 15, 1))
        umount = max(i for i, e in enumerate(board.log) if e == ("umount",))
        self.assertLess(last_sleep, done)
        self.assertLess(umount, done)
        self.assertEqual(board.panel.commands[-1], [0x10, bytearray(b"\x01")])

    def test_init_sequence(self):
        self.add_picture("a.bmp", pattern(6))
        self.wake()
        seq = [(c, bytes(d)) for c, d in board.panel.commands]
        self.assertEqual(seq[:10], [
            (0x12, b""), (0x01, b"\x27\x01\x00"), (0x11, b"\x03"), (0x44, b"\x00\x0f"),
            (0x45, b"\x00\x00\x27\x01"), (0x3C, b"\x04"), (0x21, b"\x00\x80"),
            (0x18, b"\x80"), (0x4E, b"\x00"), (0x4F, b"\x00\x00")])
        self.assertEqual([c for c, _ in seq[10:]], [0x24, 0x22, 0x20, 0x10])
        self.assertEqual(seq[11][1], b"\xf7")
        self.assertEqual(len(seq[10][1]), SIZE)

    def test_dc_pin_set_up_after_spi1(self):
        self.add_picture("a.bmp", pattern(7))
        self.wake()
        spi1 = board.log.index(("spi", 1))
        dc = [i for i, e in enumerate(board.log) if e[:2] == ("new-pin", 8)]
        self.assertTrue(dc and all(i > spi1 for i in dc))

    def test_flip_180(self):
        img = pattern(8)
        self.add_picture("a.bmp", img)
        self.settings["FLIP_180"] = True
        self.wake()
        self.assertEqual(board.panel.shown[-1], panel_image(lambda x, y: img(W - 1 - x, H - 1 - y)))

    def test_white_border_setting(self):
        self.add_picture("a.bmp", pattern(9))
        self.settings["BLACK_BORDER"] = False
        self.wake()
        self.assertEqual(board.panel.border, [b"\x05"])

    def test_low_battery_shown_once_then_recovers(self):
        self.add_picture("a.bmp", pattern(10))
        board.vbat = 3.30
        self.wake()
        self.assertEqual(len(board.panel.shown), 1)          # "Please charge"
        self.assertNotIn(("mount",), board.log)              # card left alone
        self.wake()
        self.assertEqual(len(board.panel.shown), 1)          # already on screen: no refresh
        board.vbat = 3.55                                    # above 3.45 but below 3.60
        self.wake()
        self.assertEqual(len(board.panel.shown), 1)
        board.vbat = 4.0                                     # charged
        self.wake()
        self.assertEqual(board.panel.shown[-1], panel_image(pattern(10)))
        board.vbat = 3.40
        self.wake()
        self.assertEqual(len(board.panel.shown), 3)          # charge screen again

    def test_battery_reading_is_accurate(self):
        for volts in (4.2, 3.7, 3.3, 2.2):
            board.vbat = volts
            self.assertAlmostEqual(gallery.battery_volts(), volts, delta=0.02)

    def test_deeply_discharged_battery_shows_charge_screen(self):
        self.add_picture("a.bmp", pattern(42))
        board.vbat = 2.2                      # nearly flat, but still running the Pico
        self.wake()
        self.assertIn("low-battery", gallery._screen())
        self.assertNotIn(("mount",), board.log)

    def test_unusable_battery_reading_is_ignored(self):
        self.add_picture("a.bmp", pattern(11))
        board.vbat = 0.2   # e.g. divider not fitted
        self.wake()
        self.assertEqual(board.panel.shown[-1], panel_image(pattern(11)))

    def test_no_card_message_once(self):
        board.card = "absent"
        self.wake()
        self.wake()
        self.assertEqual(len(board.panel.shown), 1)
        self.assertEqual(len(board.done_edges()), 2)
        board.card = "ok"
        self.add_picture("a.bmp", pattern(12))
        self.wake()
        self.assertEqual(board.panel.shown[-1], panel_image(pattern(12)))

    def test_card_errors(self):
        for problem in ("broken", "not-fat"):
            board.card = problem
            gallery._set_screen("")
            self.wake()
            self.assertIn("card-error", gallery._screen())
        self.assertEqual(len(board.panel.shown), 2)

    def test_empty_folder_and_bad_files(self):
        self.wake()
        self.assertIn("no-pictures", gallery._screen())
        write_bmp(os.path.join(board.card_dir, "images", "a.bmp"), lambda x, y: 1, bpp=8)
        self.add_picture("b.bmp", pattern(13))
        self.add_picture("c.bmp", pattern(14))
        self.wake()
        self.assertEqual(board.panel.shown[-1], panel_image(pattern(13)))  # a.bmp skipped
        self.wake()
        self.wake()
        self.assertEqual(board.panel.shown[-1], panel_image(pattern(13)))  # c, then a skipped -> b
        self.assertEqual(self.state(), "b.bmp")

    def test_failed_refresh_does_not_skip_a_picture(self):
        for n in "abc":
            self.add_picture(n + ".bmp", pattern(ord(n)))
        board.panel.connected = False          # this wake-up's refresh fails
        self.wake()
        board.panel.connected = True
        self.wake()
        self.assertEqual(board.panel.shown[-1], panel_image(pattern(ord("a"))))
        self.assertEqual(self.state(), "a.bmp")

    def test_refresh_that_never_starts_does_not_skip_a_picture(self):
        for n in "ab":
            self.add_picture(n + ".bmp", pattern(ord(n)))
        board.panel.lost = (0x20,)             # the refresh command gets lost: BUSY stays low
        self.assertLess(self.wake(), 2000)
        self.assertEqual(board.panel.shown, [])
        self.assertFalse(os.path.exists(os.path.join(board.card_dir, "gallery-state.txt")))
        self.assertEqual(gallery._screen(), "")  # no message was shown either
        board.panel.lost = ()
        self.wake()
        self.assertEqual(board.panel.shown, [panel_image(pattern(ord("a")))])
        self.assertEqual(self.state(), "a.bmp")

    def test_busy_that_rises_late_is_waited_for(self):
        self.add_picture("a.bmp", pattern(43))
        board.panel.busy_delay = 20            # Panel checks that no deep sleep comes too early
        self.assertGreater(self.wake(), 2000)
        self.assertEqual(self.state(), "a.bmp")

    def test_many_unusable_files_do_not_hide_photos(self):
        folder = os.path.join(board.card_dir, "images")
        for i in range(25):
            write_bmp(os.path.join(folder, "a%02d.bmp" % i), lambda x, y: 1, bpp=8)
        self.add_picture("z.bmp", pattern(30))
        self.wake()
        self.assertEqual(board.panel.shown[-1], panel_image(pattern(30)))
        # Even more in a row: a wake-up gives up, but the next one carries on after them.
        for i in range(25, 70):
            write_bmp(os.path.join(folder, "a%02d.bmp" % i), lambda x, y: 1, bpp=8)
        os.remove(os.path.join(board.card_dir, "gallery-state.txt"))
        self.wake()
        self.assertIn("no-pictures", gallery._screen())
        self.wake()
        self.assertEqual(board.panel.shown[-1], panel_image(pattern(30)))

    def test_state_write_failure_is_visible(self):
        self.add_picture("a.bmp", pattern(40))
        self.add_picture("b.bmp", pattern(41))
        os.mkdir(os.path.join(board.card_dir, "gallery-state.txt"))  # writing it fails
        self.wake()
        self.assertEqual(board.panel.shown[-2], panel_image(pattern(40)))  # the photo...
        self.assertIn("card-error", gallery._screen())                     # ...then the error

    def test_pictures_in_card_root(self):
        os.rmdir(os.path.join(board.card_dir, "images"))
        write_bmp(os.path.join(board.card_dir, "x.bmp"), pattern(15))
        self.wake()
        self.assertEqual(board.panel.shown[-1], panel_image(pattern(15)))

    def test_display_missing_still_powers_off(self):
        self.add_picture("a.bmp", pattern(16))
        board.panel.connected = False
        start = board.now
        with self.assertRaises(PowerCut):
            gallery.main()
        self.assertLess(board.now - start, 5000)
        self.assertFalse(board.mounted)

    def test_main_py_cuts_power_when_gallery_is_broken(self):
        broken = types.ModuleType("gallery")

        def fail():
            raise RuntimeError("bug")
        broken.main = fail
        saved = sys.modules["gallery"], sys.modules["time"]
        sys.modules["gallery"], sys.modules["time"] = broken, utime
        sys.print_exception = lambda e: None
        try:
            with open(os.path.join(FIRMWARE, "main.py")) as f:
                code = compile(f.read(), "main.py", "exec")
            with self.assertRaises(PowerCut):
                exec(code, {"__name__": "__main__"})
        finally:
            sys.modules["gallery"], sys.modules["time"] = saved
            del sys.print_exception


class TestUSB(Base):
    def setUp(self):
        super().setUp()
        board.usb = True
        for n in range(3):
            self.add_picture("p%d.bmp" % n, pattern(20 + n))

    def stop_at(self, t, action=KeyboardInterrupt):
        def hook():
            if board.now >= t and board.on_sleep:
                board.on_sleep = None
                if isinstance(action, type):
                    raise action()
                action()
        board.on_sleep = hook

    def test_slideshow_on_a_timer_and_ctrl_c(self):
        interval = gallery.USB_INTERVAL_MIN * 60_000
        self.stop_at(2.5 * interval)
        gallery.main()                                      # returns after Ctrl-C
        self.assertEqual(len(board.panel.shown), 3)         # t = 0, 1 and 2 intervals
        self.assertEqual(board.done_edges(), [])            # DONE never touched on USB
        self.assertFalse(board.mounted)
        self.assertTrue(board.panel.asleep)

    def test_ctrl_c_during_refresh_leaves_panel_asleep(self):
        self.stop_at(1000)                                  # in the middle of the first refresh
        gallery.main()
        self.assertTrue(board.panel.asleep)
        self.assertFalse(board.mounted)

    def test_card_swap_shows_a_picture_soon(self):
        def swap():
            board.card_detect = 1
            self.stop_at(10_000)
        self.stop_at(5000, swap)
        gallery.main()
        self.assertEqual(len(board.panel.shown), 2)         # boot + after the swap

    def slideshow(self, *events, until=12_000):
        """Run the slideshow; events are (ms, action), and Ctrl-C ends it at `until`."""
        def ctrl_c():
            raise KeyboardInterrupt()
        events = [e for e in events if e[0] < until] + [(until, ctrl_c)]

        def hook():
            while events and board.now >= events[0][0]:
                events.pop(0)[1]()
        board.on_sleep = hook
        gallery.main()

    def card_out(self):
        board.card, board.card_detect = "absent", 1
        if board.mounted:                                   # its files are out of reach now
            os.remove(gallery.SD_MOUNT)
            os.symlink(os.path.join(self.tmp, "no card"), gallery.SD_MOUNT)

    def card_in(self):
        board.card, board.card_detect = "ok", 0

    def test_quick_card_swap_is_noticed(self):
        self.slideshow((5000, self.card_out), (5600, self.card_in))
        self.assertEqual(board.panel.shown, [panel_image(pattern(20)), panel_image(pattern(21))])
        self.assertEqual(self.state(), "p1.bmp")

    def test_card_taken_out_during_a_refresh(self):
        writes = []
        write_text = gallery._write_text

        def record(path, text):
            writes.append(path)
            write_text(path, text)
        gallery._write_text = record
        self.slideshow((1000, self.card_out))
        # The picture, then "No SD card": no write to the missing card, no "Card error".
        self.assertEqual(writes, [gallery.SCREEN_FILE])
        self.assertEqual(len(board.panel.shown), 2)
        self.assertIn("no-card", gallery._screen())

    def test_card_swapped_during_a_refresh(self):
        self.slideshow((1000, self.card_out), (1500, self.card_in))
        self.assertEqual(len(board.panel.shown), 2)         # boot + from the card put in
        self.assertEqual(gallery._screen(), "")
        self.assertEqual(self.state(), "p0.bmp")

    def test_card_swap_when_a_picture_is_due_moves_on_once(self):
        # The same card goes out and back in at any time from well before the second picture
        # is due until its refresh is nearly over: one new picture, and no "No SD card".
        self.settings["USB_INTERVAL_MIN"] = 3
        self.boot()
        self.slideshow(until=190_000)
        due = int(board.panel.shown_at[1])
        for start in range(due - 1700, due + 1900, 100):
            self.tearDown()                                 # a fresh frame and card each time
            self.setUp()
            self.settings["USB_INTERVAL_MIN"] = 3
            self.boot()
            with self.subTest(ms_from_due=start - due):
                self.slideshow((start, self.card_out), (start + 600, self.card_in), until=200_000)
                self.assertEqual(board.panel.shown[0], panel_image(pattern(20)))
                self.assertEqual(set(board.panel.shown[1:]), {panel_image(pattern(21))})
                self.assertEqual(self.state(), "p1.bmp")

    def test_card_switch_that_never_settles_does_not_stop_the_slideshow(self):
        self.settings["USB_INTERVAL_MIN"] = 3
        self.boot()

        def flap():
            board.card_detect = 1 - board.card_detect
        self.slideshow(*[(t, flap) for t in range(170_000, 200_000, 500)], until=200_000)
        self.assertEqual(len(board.panel.shown), 2)

    def test_at_least_three_minutes_between_timed_pictures(self):
        self.settings["USB_INTERVAL_MIN"] = 0.1
        self.boot()
        self.slideshow(until=400_000)
        gaps = [b - a for a, b in zip(board.panel.shown_at, board.panel.shown_at[1:])]
        self.assertEqual(len(gaps), 2)
        self.assertGreaterEqual(min(gaps), 180_000)

    def test_card_switch_glitch_is_ignored(self):
        self.slideshow((5000, lambda: board.interrupt(22)))  # over before the handler ran
        self.assertEqual(len(board.panel.shown), 1)

    def test_unplugging_usb_powers_off(self):
        def unplug():
            board.usb = False
        self.stop_at(5000, unplug)
        with self.assertRaises(PowerCut):
            gallery.main()

    def test_pico_w_uses_wl_gpio2(self):
        board.wireless = True
        self.assertTrue(gallery.usb_power())
        self.assertIn(("new-pin", "WL_GPIO2", Pin.IN), board.log)
        board.usb = False
        self.assertFalse(gallery.usb_power())


class TestDrawing(Base):
    def test_message_screens_fit(self):
        buf = bytearray(SIZE)
        for title, lines in gallery._MESSAGES.values():
            self.assertTrue(all(len(t) <= 7 for t in title))
            self.assertTrue(all(len(t) <= 15 for t in lines))
            gallery.draw_message(buf, title, lines)
        gallery.draw_message(buf, ("Error",), gallery._wrap("OSError: " + "x" * 200, max_lines=12))
        gallery.draw_message(buf, ("Please", "charge"), ("Battery 3.40 V",), battery=True)
        self.assertNotEqual(bytes(buf), b"\xff" * SIZE)

    def test_wrap(self):
        self.assertEqual(gallery._wrap("one two three four five six", 9),
                         ["one two", "three", "four five", "six"])
        self.assertEqual(gallery._wrap("x" * 20, 8), ["xxxxxxxx", "xxxxxxxx", "xxxx"])
        self.assertTrue(all(len(t) <= 15 for t in gallery._wrap("OSError: e-paper busy for 1000 ms")))

    def test_test_pattern(self):
        gallery.test_pattern()
        img = board.panel.shown[-1]
        self.assertEqual(img[0], 0x00)                      # top-left corner pixel black (frame)
        self.assertEqual(gallery._screen(), "test-pattern")


class CardSPI:
    """A card that answers every command and gives `response` after each data block.
    Commands and tokens also go into board.log, next to the CS pin changes."""

    def __init__(self, response):
        self.response = response
        self.tokens = []
        self.commands = []

    def write(self, data):
        data = bytes(data)
        if len(data) == 6 and data[0] & 0xC0 == 0x40:  # a command frame
            self.commands.append(data[0] & 0x3F)
            board.log.append(("sdcmd", data[0] & 0x3F))

    def readinto(self, buf, write=0xFF):
        buf[0] = 0x00                          # R1: no error

    def read(self, n, token=0xFF):
        if token != 0xFF:
            self.tokens.append(token)          # start-block or stop-transmission token
            board.log.append(("sdtoken", token))
            return b"\xff"
        return bytes([self.response])


class TestSDCardDriver(unittest.TestCase):
    def real_driver(self):
        spec = importlib.util.spec_from_file_location("sdcard_real", os.path.join(FIRMWARE, "sdcard.py"))
        real = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(real)
        real.time = utime
        return real

    def card(self, response):
        real = self.real_driver()
        card = real.SDCard.__new__(real.SDCard)
        card.spi, card.cs = CardSPI(response), Pin(5, Pin.OUT, value=1)
        card.cdv, card.cmdbuf, card.tokenbuf = 1, bytearray(6), bytearray(1)
        return card

    def test_rejected_writes_raise(self):
        board.reset()
        card = self.card(0x0B)                 # data response "rejected, CRC error"
        with self.assertRaises(OSError):
            card.writeblocks(0, bytearray(512))
        card = self.card(0x0B)
        with self.assertRaises(OSError):
            card.writeblocks(0, bytearray(1024))
        # SD spec 7.3.3.1: after an error in a multiple-block write the host sends
        # CMD12, not the stop-transmission token.
        self.assertEqual(card.spi.commands, [25, 12])
        self.assertNotIn(0xFD, card.spi.tokens)
        card = self.card(0xE5)                 # data response "accepted"
        card.writeblocks(0, bytearray(1024))
        self.assertEqual(card.spi.tokens, [0xFC, 0xFC, 0xFD])
        self.assertEqual(card.spi.commands, [25])

    def test_single_block_write_keeps_the_card_selected(self):
        board.reset()
        card = self.card(0xE5)
        card.writeblocks(7, bytearray(512))
        start = board.log.index(("sdcmd", 24))
        data = board.log.index(("sdtoken", 0xFE), start)
        self.assertNotIn(("pin", 5, 1), board.log[start:data])  # CS stays low from CMD24 to the data

    def test_write_wait_gives_up(self):
        real = self.real_driver()
        board.reset()

        class StuckSPI:
            def read(self, n, token=0xFF):
                board.now += 0.01
                return b"\x00"

            def write(self, data):
                pass

        card = real.SDCard.__new__(real.SDCard)
        card.spi, card.cs = StuckSPI(), Pin(5, Pin.OUT, value=1)
        with self.assertRaises(OSError):
            card._wait_write()
        self.assertLess(board.now, 1100)


class TestConverter(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            import PIL  # noqa: F401
        except ImportError:
            raise unittest.SkipTest("Pillow not installed")
        sys.path.insert(0, os.path.join(FIRMWARE, "tools"))
        global convert
        import convert

    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def run_convert(self, *args):
        stdout = sys.stdout
        sys.stdout = open(os.devnull, "w")
        try:
            return convert.main(list(args))
        finally:
            sys.stdout.close()
            sys.stdout = stdout

    def test_output_is_read_by_the_firmware(self):
        from PIL import Image
        src = os.path.join(self.tmp, "Holiday photo!.jpg")
        im = Image.new("RGB", (900, 600))
        im.putdata([((x * 7) % 256, (y * 3) % 256, 128) for y in range(600) for x in range(900)])
        im.save(src)
        out = os.path.join(self.tmp, "out")
        self.assertEqual(self.run_convert(src, "-o", out), 0)
        path = os.path.join(out, "Holiday_photo.bmp")
        self.assertEqual(os.path.getsize(path), 4806)   # 62 header, 4736 pixels, 8 tag
        with open(path, "rb") as f:
            self.assertEqual(struct.unpack("<2sI", f.read(6)), (b"BM", 4806))
        buf = bytearray(SIZE)
        gallery.load_bmp(path, buf)
        ref = Image.open(path).convert("1")
        self.assertEqual(bytes(buf), panel_image(lambda x, y: ref.getpixel((x, y))))

    def test_dither_keeps_tone(self):
        from PIL import Image
        for level in (64, 128, 192):
            bw = convert.dither(Image.new("L", (W, H), level))
            white = sum(1 for v in bw.convert("L").tobytes() if v) / (W * H)
            self.assertAlmostEqual(white, level / 255, delta=0.02)
        flat = convert.dither(Image.new("L", (W, H), 100), "threshold")
        self.assertEqual(set(flat.convert("L").tobytes()), {0})   # below 128: all black

    def test_contain_adds_bars(self):
        from PIL import Image
        src = os.path.join(self.tmp, "wide.png")
        Image.new("L", (1000, 200), 255).save(src)
        out = os.path.join(self.tmp, "out")
        self.run_convert(src, "-o", out, "--fit", "contain", "--no-autocontrast")
        im = Image.open(os.path.join(out, "wide.bmp")).convert("L")
        self.assertEqual(im.getpixel((64, 5)), 0)       # black bar above
        self.assertEqual(im.getpixel((64, 148)), 255)   # white photo in the middle

    def test_never_overwrites_other_files(self):
        from PIL import Image
        out = os.path.join(self.tmp, "out")
        os.makedirs(out)
        original = os.path.join(out, "photo.bmp")
        Image.new("RGB", (64, 48), (200, 30, 30)).save(original)  # a colour photo, not frame output
        before = open(original, "rb").read()
        src = os.path.join(self.tmp, "photo.jpg")
        Image.new("RGB", (400, 300), (90, 90, 90)).save(src)
        self.run_convert(src, "-o", out)
        self.assertEqual(open(original, "rb").read(), before)
        self.assertTrue(os.path.exists(os.path.join(out, "photo-2.bmp")))
        first = open(os.path.join(out, "photo-2.bmp"), "rb").read()
        self.run_convert(original, "-o", out)                   # an input in the output folder
        self.assertEqual(open(original, "rb").read(), before)
        self.assertEqual(open(os.path.join(out, "photo-2.bmp"), "rb").read(), first)
        self.assertEqual(sorted(os.listdir(out)), ["photo-2.bmp", "photo-3.bmp", "photo.bmp"])

    def photo(self, name, level):
        from PIL import Image
        path = os.path.join(self.tmp, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        Image.new("L", (W, H), level).save(path)
        return path

    def content(self, *path):
        with open(os.path.join(self.tmp, *path), "rb") as f:
            return f.read()

    def test_never_overwrites_a_frame_picture_it_did_not_make(self):
        src, out = self.photo("art.png", 0), os.path.join(self.tmp, "out")
        os.makedirs(out)
        write_bmp(os.path.join(out, "art.bmp"), lambda x, y: 1)  # drawn by hand, in the frame's own format
        before = self.content("out", "art.bmp")
        for _ in range(2):                                       # the second run replaces art-2.bmp
            self.run_convert(src, "-o", out)
            self.assertEqual(self.content("out", "art.bmp"), before)
            self.assertEqual(sorted(os.listdir(out)), ["art-2.bmp", "art.bmp"])

    def test_only_replaces_output_of_the_same_photo(self):
        a, b = self.photo("a/photo.png", 0), self.photo("b/photo.png", 255)
        out = os.path.join(self.tmp, "out")
        self.run_convert(a, "-o", out, "--no-autocontrast")
        first = self.content("out", "photo.bmp")
        self.run_convert(b, "-o", out, "--no-autocontrast")      # another photo of the same name
        self.assertEqual(self.content("out", "photo.bmp"), first)
        self.run_convert(a, b, "-o", out, "--no-autocontrast")   # both again: nothing new
        self.assertEqual(sorted(os.listdir(out)), ["photo-2.bmp", "photo.bmp"])
        self.assertEqual(self.content("out", "photo.bmp"), first)
        with open(os.path.join(out, "photo.bmp"), "r+b") as f:   # touched up by hand since
            f.seek(-1, 2)
            f.write(b"\x0f")
        touched = self.content("out", "photo.bmp")
        self.run_convert(a, "-o", out, "--no-autocontrast")
        self.assertEqual(self.content("out", "photo.bmp"), touched)

    def test_rerun_replaces_its_own_output(self):
        from PIL import Image
        src = os.path.join(self.tmp, "photo.jpg")
        Image.new("RGB", (400, 300), (90, 90, 90)).save(src)
        out = os.path.join(self.tmp, "out")
        self.run_convert(src, "-o", out)
        self.run_convert(src, "-o", out)
        self.assertEqual(os.listdir(out), ["photo.bmp"])

    def test_names(self):
        used = set()
        self.assertEqual(convert.output_name("a/Été 2024!.jpg", 1, 5, False, used), "Ete_2024.bmp")
        self.assertEqual(convert.output_name("b/ete 2024.png", 2, 5, False, used), "ete_2024-2.bmp")
        self.assertEqual(convert.output_name("x.jpg", 7, 1200, True, used), "0007-x.bmp")


if __name__ == "__main__":
    unittest.main(verbosity=2)
