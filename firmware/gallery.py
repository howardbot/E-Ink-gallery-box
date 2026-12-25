"""E-Ink Gallery Box: show the next picture from the microSD card, then cut the power.

main.py calls main() at every power-up:

* On battery (the TPL5110 timer or the NEXT button switched the power on): show
  the next picture, put the panel into deep sleep, unmount the card and drive
  GP15 (DONE) high, which switches everything off until the next wake-up.
* On USB power: show a new picture every USB_INTERVAL_MIN minutes (config.py).
  Ctrl-C (Thonny's Stop button, mpremote) stops the slideshow and leaves the REPL.

microSD card (FAT32):
  /images/*.bmp        pictures made by tools/convert.py (128 x 296, 1 bit),
                       shown in name order; without an images folder the top
                       folder of the card is used
  /gallery-state.txt   name of the picture shown last (delete it to start over)

At the REPL:  import gallery, then
  gallery.show_next()   gallery.status()      gallery.test_pattern()
  gallery.mount_sd()    gallery.unmount_sd()  gallery.main()
"""

import os
import struct
import sys
import time

import framebuf
from machine import ADC, SPI, Pin

import epd2in9

try:
    import config
except Exception as e:  # missing file or a typo in it: run with the defaults
    print("config.py not loaded (%s), using defaults" % e)
    config = None

FLIP_180 = getattr(config, "FLIP_180", False)
USB_INTERVAL_MIN = getattr(config, "USB_INTERVAL_MIN", 60)
LOW_BATTERY_V = getattr(config, "LOW_BATTERY_V", 3.45)
BLACK_BORDER = getattr(config, "BLACK_BORDER", True)

MIN_USB_INTERVAL_MS = 180_000  # Waveshare asks for at least 3 minutes between refreshes
LOW_BATTERY_RESUME_V = 0.15  # extra volts needed to leave the "Please charge" screen
# The Pico needs VSYS >= 1.8 V, so a lower reading can't come from a battery that is
# running it. It means a measurement problem (no divider fitted, say) and is ignored.
MIN_BATTERY_READING_V = 1.8

WIDTH = epd2in9.WIDTH
HEIGHT = epd2in9.HEIGHT

# Pins (see the pin map in README.md)
DONE_PIN = 15                         # rising edge = "done", the TPL5110 cuts the power
VBAT_PIN = 26                         # ADC0, reads VBAT / 2
SD_SCK, SD_MOSI, SD_MISO, SD_CS = 6, 7, 4, 5   # SPI0, not MicroPython's default SPI0 pins
SD_DETECT_PIN = 22                    # card detect switch to GND, polarity unknown
SD_BAUDRATE = 8_000_000

SD_MOUNT = "/sd"
STATE_NAME = "gallery-state.txt"      # on the card: last picture shown
SCREEN_FILE = "/gallery-screen.txt"   # on the Pico's flash: message on the panel, if any

_done = Pin(DONE_PIN, Pin.OUT, value=0)  # low = keep the power on

try:
    import vfs as _vfs  # MicroPython 1.23 and newer
except ImportError:
    _vfs = os           # older versions keep mount(), umount() and VfsFat in os


class Problem(Exception):
    """Something to say on the panel instead of a picture: args = (screen, detail)."""


# --------------------------------------------------------------------------
# Power
# --------------------------------------------------------------------------
_vbus = None


def usb_power():
    """True while USB (VBUS) powers the Pico."""
    global _vbus
    if _vbus is None:
        try:
            _vbus = Pin("WL_GPIO2", Pin.IN)  # Pico W / Pico 2 W: VBUS sense on the radio chip
        except (ValueError, TypeError):
            _vbus = Pin(24, Pin.IN)          # Pico / Pico 2: GP24
    return _vbus.value() == 1


def battery_volts():
    """Battery voltage (ADC0 reads VBAT / 2). Only meaningful while running on battery."""
    # A Pin, not the number 26: MicroPython 1.22 and 1.23 turn ADC(26) into channel 0
    # without setting up the pin, so the pad's pull-down stays on and loads the
    # 100k/100k divider (a full battery then reads about 2.3 V).
    adc = ADC(Pin(VBAT_PIN))
    time.sleep_ms(40)  # C5 and the divider (5 ms time constant) recover from the pull-down
    readings = sorted([adc.read_u16() for _ in range(9)])
    return readings[4] * 2 * 3.3 / 65535


def power_off():
    """Rising edge on DONE: on battery the TPL5110 switches everything off."""
    _done(0)
    time.sleep_ms(1)
    _done(1)
    time.sleep_ms(200)
    # Still running: USB power (DONE only switched the battery path off),
    # or the NEXT button is being held down.


# --------------------------------------------------------------------------
# Small files
# --------------------------------------------------------------------------
def _read_text(path):
    try:
        with open(path) as f:
            return f.read(256).strip()
    except OSError:
        return ""


def _write_text(path, text):
    with open(path, "w") as f:
        f.write(text + "\n")


def _screen():
    return _read_text(SCREEN_FILE)


def _set_screen(tag):
    """Remember which message the panel shows ("" = a picture). Writes flash only on changes."""
    if tag == _screen():
        return
    try:
        if tag:
            _write_text(SCREEN_FILE, tag)
        else:
            os.remove(SCREEN_FILE)
    except OSError as e:  # costs at most one extra refresh later
        print("could not update %s: %s" % (SCREEN_FILE, e))


# --------------------------------------------------------------------------
# microSD card
# --------------------------------------------------------------------------
class _CardSwitch:
    """Counts changes of the socket's card detect switch. Its polarity is unknown, so the
    level alone says nothing. An interrupt does the counting, so that a card swapped
    quickly, or while the panel refreshes, is noticed too."""

    def __init__(self):
        self.moves = 0
        self.moved_at = 0  # ticks_ms() of the last change
        self._pin = Pin(SD_DETECT_PIN, Pin.IN, Pin.PULL_UP)
        time.sleep_ms(1)   # let the pull-up charge the line
        self._level = self._pin.value()
        self._pin.irq(self.check, Pin.IRQ_RISING | Pin.IRQ_FALLING)

    def check(self, _pin=None):
        """Interrupt handler, also called now and then in case an interrupt got lost.
        A glitch is over by the time this reads the pin, so it doesn't count."""
        level = self._pin.value()
        if level != self._level:
            self._level = level
            self.moves += 1
            self.moved_at = time.ticks_ms()


_switch = None        # set by usb_loop(); on battery nobody watches the switch
_moves_at_mount = 0


def _card_moved():
    """True if a card went in or out since mount_sd(). Only known on USB."""
    if _switch is None:
        return False
    _switch.check()
    return _switch.moves != _moves_at_mount


def mount_sd():
    """Mount the microSD card at /sd; raises Problem if there is no usable card."""
    global _moves_at_mount
    import sdcard

    unmount_sd()
    if _switch is not None:
        _switch.check()
        _moves_at_mount = _switch.moves
    spi = SPI(0, baudrate=SD_BAUDRATE, polarity=0, phase=0,
              sck=Pin(SD_SCK), mosi=Pin(SD_MOSI), miso=Pin(SD_MISO))
    try:
        card = sdcard.SDCard(spi, Pin(SD_CS, Pin.OUT, value=1), baudrate=SD_BAUDRATE)
    except OSError as e:
        raise Problem("no-card" if "no SD card" in str(e) else "card-error", str(e))
    try:
        _vfs.mount(_vfs.VfsFat(card), SD_MOUNT)
    except OSError as e:
        raise Problem("card-error", "not FAT32? %s" % e)


def unmount_sd():
    try:
        _vfs.umount(SD_MOUNT)
    except OSError:
        pass  # was not mounted


def _image_folder():
    folder = SD_MOUNT + "/images"
    try:
        if os.stat(folder)[0] & 0x4000:
            return folder
    except OSError:
        pass
    return SD_MOUNT


def _pictures(folder):
    """Names of the .bmp files in folder (skips folders and hidden files such as macOS '._x.bmp')."""
    if hasattr(os, "ilistdir"):
        entries = os.ilistdir(folder)
    else:  # CPython, for the tests
        entries = [(name, 0x8000) for name in os.listdir(folder)]
    for entry in entries:
        name = entry[0]
        if entry[1] != 0x4000 and not name.startswith(".") and name.lower().endswith(".bmp"):
            yield name


def _keep_smallest(items, item, count):
    """Insert item into the sorted list items, keeping only the `count` smallest."""
    if len(items) >= count and item >= items[-1]:
        return
    i = len(items)
    while i and items[i - 1] > item:
        i -= 1
    items.insert(i, item)
    if len(items) > count:
        items.pop()


def next_names(names, last, count):
    """Up to `count` names that follow `last` in case-insensitive name order, wrapping
    round to the start. One pass over `names`, keeping at most 2 * count of them."""
    last = last.lower() if last else None
    after = []  # the first names after `last`
    start = []  # the first names from the start, up to `last`
    for name in names:
        item = (name.lower(), name)
        _keep_smallest(after if last is not None and item[0] > last else start, item, count)
    return [n for _, n in after] + [n for _, n in start][:count - len(after)]


def next_name(names, last):
    """The name after `last` in case-insensitive name order, wrapping round; None if no names."""
    found = next_names(names, last, 1)
    return found[0] if found else None


def load_bmp(path, buf):
    """Read a 128 x 296, 1-bit BMP into buf in panel layout (top row first, 1 = white).

    Accepts bottom-up and top-down files and either palette order.
    Raises ValueError for any other kind of file.
    """
    with open(path, "rb") as f:
        head = f.read(34)
        if len(head) < 34 or head[0:2] != b"BM":
            raise ValueError("not a BMP file")
        data_at, info_size, width, height, planes, bpp, compression = struct.unpack_from(
            "<IIiiHHI", head, 10)
        if (info_size < 40 or width != WIDTH or height not in (HEIGHT, -HEIGHT)
                or planes != 1 or bpp != 1 or compression != 0):
            raise ValueError("not a 128 x 296 1-bit BMP (make it with convert.py)")
        f.seek(14 + info_size)
        palette = f.read(8)
        if len(palette) < 8:
            raise ValueError("BMP palette missing")
        # The palette says which bit value is the lighter colour; the panel wants 1 = white.
        invert = palette[0] + palette[1] + palette[2] > palette[4] + palette[5] + palette[6]
        f.seek(data_at)
        row = WIDTH // 8
        if height < 0:  # top row stored first
            if f.readinto(buf) != len(buf):
                raise ValueError("BMP file too short")
        else:           # the usual BMP order: bottom row first
            mv = memoryview(buf)
            for y in range(HEIGHT - 1, -1, -1):
                if f.readinto(mv[y * row:(y + 1) * row]) != row:
                    raise ValueError("BMP file too short")
    if invert:
        for i in range(len(buf)):
            buf[i] ^= 0xFF


MAX_SKIPS = 60  # unusable files checked per wake-up before giving up until the next one


def _state_file():
    return SD_MOUNT + "/" + STATE_NAME


def _save_state(name):
    """Remember the last picture on the card. A full or failing card becomes a visible
    "Card error" instead of the frame quietly showing the same picture forever."""
    if _card_moved():  # not the card the picture came from, or none at all: don't write
        raise Problem("card-moved", "")
    try:
        _write_text(_state_file(), name)
    except OSError as e:
        raise Problem("card-error", "can't save %s: %s" % (STATE_NAME, e))


def load_next_picture(buf):
    """Load the picture after the last one shown into buf; the card must be mounted.

    Returns the picture's name; the caller saves it once the panel shows it.
    Unusable files are skipped; raises Problem if there is nothing to show.
    """
    folder = _image_folder()
    last = _read_text(_state_file())
    first_bad = None
    skipped = 0
    while skipped < MAX_SKIPS:
        try:
            batch = next_names(_pictures(folder), last, 16)
        except OSError as e:
            raise Problem("card-error", str(e))
        if not batch:
            raise Problem("no-pictures", "")
        for name in batch:
            if name == first_bad:  # went all the way round
                raise Problem("no-pictures", "no usable .bmp files")
            try:
                load_bmp(folder + "/" + name, buf)
                return name
            except ValueError as e:  # not a picture we can show: try the next one
                print("skipping %s: %s" % (name, e))
            except OSError as e:
                raise Problem("card-error", "%s: %s" % (name, e))
            if first_bad is None:
                first_bad = name
            last = name
            skipped += 1
            if skipped >= MAX_SKIPS:
                break
    # A long run of unusable files: remember how far this wake-up got, so the
    # next one carries on after them instead of checking the same files again.
    _save_state(last)
    raise Problem("no-pictures", "%d unusable .bmp files skipped" % skipped)


# --------------------------------------------------------------------------
# Panel
# --------------------------------------------------------------------------
_epd = None
_REVERSED_BITS = None


def _panel():
    global _epd
    if _epd is None:
        _epd = epd2in9.EPD()
    return _epd


def rotate180(buf):
    """Turn a 1-bit image by 180 degrees in place: reverse the bytes and the bits in each byte."""
    global _REVERSED_BITS
    if _REVERSED_BITS is None:
        table = bytearray(256)
        for i in range(256):
            r = 0
            for b in range(8):
                if i & (1 << b):
                    r |= 0x80 >> b
            table[i] = r
        _REVERSED_BITS = table
    rev = _REVERSED_BITS
    i = 0
    j = len(buf) - 1
    while i < j:
        a = buf[i]
        buf[i] = rev[buf[j]]
        buf[j] = rev[a]
        i += 1
        j -= 1
    if i == j:
        buf[i] = rev[buf[i]]


def show_buffer(buf):
    """Full refresh with buf (panel layout); the panel is in deep sleep afterwards."""
    if FLIP_180:
        rotate180(buf)
    epd = _panel()
    try:
        epd.init(epd2in9.BORDER_BLACK if BLACK_BORDER else epd2in9.BORDER_WHITE)
        epd.show(buf)
    finally:
        try:
            epd.sleep()
        except Exception as e:
            print("panel sleep failed:", e)


def _canvas(buf):
    fb = framebuf.FrameBuffer(buf, WIDTH, HEIGHT, framebuf.MONO_HLSB)
    fb.fill(1)  # white
    return fb


def _text(fb, text, y, scale=1):
    """Black text centred across the panel; the 8 x 8 font is scaled up pixel by pixel."""
    width = len(text) * 8
    x = (WIDTH - width * scale) // 2
    if scale == 1:
        fb.text(text, x, y, 0)
        return
    glyphs = framebuf.FrameBuffer(bytearray(width), width, 8, framebuf.MONO_HLSB)
    glyphs.fill(0)
    glyphs.text(text, 0, 0, 1)
    for gy in range(8):
        for gx in range(width):
            if glyphs.pixel(gx, gy):
                fb.fill_rect(x + gx * scale, y + gy * scale, scale, scale, 0)


def _wrap(text, width=15, max_lines=8):
    lines = []
    line = ""
    for word in text.split():
        while len(word) > width:
            if line:
                lines.append(line)
                line = ""
            lines.append(word[:width])
            word = word[width:]
        if not line:
            line = word
        elif len(line) + 1 + len(word) <= width:
            line += " " + word
        else:
            lines.append(line)
            line = word
    if line:
        lines.append(line)
    return lines[:max_lines]


def _battery_icon(fb, y):
    x = (WIDTH - 36) // 2
    fb.fill_rect(x + 11, y, 14, 6, 0)               # terminal
    for i in range(3):                               # 3 px outline
        fb.rect(x + i, y + 6 + i, 36 - 2 * i, 56 - 2 * i, 0)
    fb.fill_rect(x + 6, y + 48, 24, 8, 0)            # nearly empty


def draw_message(buf, title, lines=(), battery=False):
    """A message screen: optional battery icon, big title lines, small text lines."""
    fb = _canvas(buf)
    height = len(title) * 22 + (12 + len(lines) * 11 if lines else 0) + (72 if battery else 0)
    y = (HEIGHT - height) // 2
    if battery:
        _battery_icon(fb, y)
        y += 72
    for line in title:
        _text(fb, line, y, 2)
        y += 22
    y += 12
    for line in lines:
        _text(fb, line, y)
        y += 11


# Message screens: (title lines, max 7 characters), (text lines, max 15 characters),
# leaving a few pixels at the panel edges in case the mat covers them.
_MESSAGES = {
    "no-card": (("No SD", "card"),
                ("Insert the", "microSD card", "(FAT32) with", "your pictures.")),
    "card-error": (("Card", "error"),
                   ("Can't use the", "microSD card.", "Format it FAT32", "and try again.")),
    "no-pictures": (("No", "images"),
                    ("Copy the .bmp", "files made by", "convert.py to", "/images on the", "card.")),
}


def _show_message(buf, screen, title, lines=(), battery=False):
    """Draw and show a message, unless the panel already shows it (saves battery)."""
    tag = "%s flip=%d" % (screen, int(FLIP_180))
    if _screen() == tag:
        print("panel already shows:", screen)
        return
    draw_message(buf, title, lines, battery)
    show_buffer(buf)
    _set_screen(tag)


# --------------------------------------------------------------------------
# What happens at a wake-up
# --------------------------------------------------------------------------
def run_once(on_battery=True):
    """Show the next picture, or a message. Returns what was shown."""
    buf = bytearray(epd2in9.BUFFER_SIZE)
    if on_battery:
        volts = battery_volts()
        print("battery: %.2f V" % volts)
        limit = LOW_BATTERY_V
        if _screen().startswith("low-battery"):
            limit += LOW_BATTERY_RESUME_V  # stay on "Please charge" until it was charged
        if MIN_BATTERY_READING_V <= volts < limit:
            _show_message(buf, "low-battery", ("Please", "charge"),
                          ("Battery %.2f V" % volts,), battery=True)
            return "low-battery"
    try:
        mount_sd()
        try:
            name = load_next_picture(buf)
            show_buffer(buf)
            _set_screen("")
            # Only now that the panel shows it: if the refresh failed, the next
            # wake-up tries the same picture again instead of skipping it.
            _save_state(name)
        finally:
            unmount_sd()
    except Problem as p:
        screen = p.args[0]
        detail = p.args[1] if len(p.args) > 1 else ""
        print("%s: %s" % (screen, detail))
        if _card_moved():
            # Taken out or swapped since it was mounted, so a message would be out of date.
            # usb_loop() updates the panel as soon as the card sits still.
            return "card-moved"
        title, lines = _MESSAGES[screen]
        if detail and screen != "no-card":
            lines = tuple(lines) + ("",) + tuple(_wrap(detail, max_lines=3))
        _show_message(buf, screen, title, lines)
        return screen
    print("showing", name)
    return name


def _print_exception(e):
    if hasattr(sys, "print_exception"):
        sys.print_exception(e)
    else:  # CPython, for the tests
        import traceback
        traceback.print_exception(type(e), e, e.__traceback__)


def _report(e):
    """Print an unexpected error and try to put it on the panel."""
    _print_exception(e)
    try:
        text = "%s: %s" % (type(e).__name__, e)
        _show_message(bytearray(epd2in9.BUFFER_SIZE), "error", ("Error",), _wrap(text, max_lines=12))
    except Exception as e2:
        _print_exception(e2)


def usb_loop(show_now=True):
    """On USB power: a new picture every USB_INTERVAL_MIN minutes, until USB goes away."""
    global _switch
    # At most ~5.8 days, the longest step time.ticks_add() allows.
    interval_ms = min(max(MIN_USB_INTERVAL_MS, int(USB_INTERVAL_MIN * 60_000)), 500_000_000)
    print("USB power: new picture every %g min. Ctrl-C stops the slideshow." % (interval_ms / 60_000))
    _switch = _CardSwitch()
    seen = 0  # card moves dealt with so far
    due = time.ticks_ms()
    if not show_now:
        due = time.ticks_add(due, interval_ms)
    while usb_power():
        now = time.ticks_ms()
        _switch.check()
        if _switch.moves != seen:
            # A card went in or out (either switch polarity). Once it has sat still for a
            # second, show a picture from it, or that there is none. A picture that falls due
            # before that waits, so that the two make one change; but not for more than 10 s,
            # in case the switch never comes to rest.
            if time.ticks_diff(now, _switch.moved_at) > 1000:
                due = now
            elif time.ticks_diff(now, due) < 10_000:
                time.sleep_ms(200)
                continue
        if time.ticks_diff(now, due) >= 0:
            seen = _switch.moves
            try:
                run_once(on_battery=False)
            except Exception as e:
                _report(e)
            due = time.ticks_add(time.ticks_ms(), interval_ms)
        time.sleep_ms(200)


def main():
    """Entry point, called by main.py at every power-up."""
    try:
        show_now = True
        if not usb_power():
            try:
                run_once(on_battery=True)
            except Exception as e:
                _report(e)
            power_off()  # normally nothing runs after this line
            show_now = False
        # Still running: USB power, or the NEXT button is held down.
        while True:
            if usb_power():
                usb_loop(show_now)  # returns when USB is unplugged
                show_now = False
            power_off()
            time.sleep_ms(1000)
    except KeyboardInterrupt:
        print("Slideshow stopped. Try gallery.show_next(), gallery.status() or gallery.main().")


# --------------------------------------------------------------------------
# REPL helpers
# --------------------------------------------------------------------------
def show_next():
    """Show the next picture now."""
    return run_once(on_battery=not usb_power())


def test_pattern():
    """Edge frame, corner marks and an arrow to the top, for lining the panel up in the mat."""
    buf = bytearray(epd2in9.BUFFER_SIZE)
    fb = _canvas(buf)
    fb.rect(0, 0, WIDTH, HEIGHT, 0)          # outermost pixels
    fb.rect(4, 4, WIDTH - 8, HEIGHT - 8, 0)
    for x in (8, WIDTH - 20):
        for y in (8, HEIGHT - 20):
            fb.fill_rect(x, y, 12, 12, 0)
    cx = WIDTH // 2
    for i in range(22):                      # arrow head
        fb.hline(cx - i, 30 + i, 2 * i + 1, 0)
    fb.fill_rect(cx - 6, 52, 13, 40, 0)      # arrow shaft
    _text(fb, "TOP", 104, 3)
    for n, line in enumerate(("Arrow not at", "the top? Then", "change", "FLIP_180 in", "config.py")):
        _text(fb, line, 150 + 11 * n)
    show_buffer(buf)
    _set_screen("test-pattern")


def status():
    """Print what the frame sees: board, power, battery, card."""
    print("board:", getattr(sys.implementation, "_machine", "?"))
    usb = usb_power()
    print("USB power:", usb)
    print("battery: %.2f V%s" % (battery_volts(), " (not meaningful on USB)" if usb else ""))
    print("card detect (GP22):", Pin(SD_DETECT_PIN, Pin.IN, Pin.PULL_UP).value())
    print("panel shows:", _screen() or "a picture")
    try:
        mount_sd()
        folder = _image_folder()
        print("pictures in %s: %d" % (folder, sum(1 for _ in _pictures(folder))))
        print("last shown:", _read_text(_state_file()) or "-")
    except Problem as p:
        print("card:", p.args)
    finally:
        unmount_sd()
