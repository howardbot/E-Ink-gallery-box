"""Driver for the Waveshare 2.9inch e-Paper Module V2 (SSD1680, 128 x 296, black/white).

Written for the E-Ink Gallery Box from the SSD1680 datasheet (Solomon Systech,
rev 0.14). It only does what the frame needs: a full refresh using the waveform
stored in the panel (OTP) with the controller's built-in temperature sensor,
then deep sleep.

Image buffer (BUFFER_SIZE = 4736 bytes): 128 x 296 pixels, portrait, top row
first, 16 bytes per row, most significant bit = leftmost pixel, 1 = white,
0 = black. This is the layout of framebuf.MONO_HLSB and of the controller's
RAM, so a buffer goes to the panel unchanged.

Default pins are the Gallery Box / Waveshare Pico demo wiring:
DIN GP11, CLK GP10 (SPI1), CS GP9, DC GP8, RST GP12, BUSY GP13, PWR GP14.
"""

import time

from machine import SPI, Pin

WIDTH = 128
HEIGHT = 296
BUFFER_SIZE = WIDTH // 8 * HEIGHT  # 4736

# Command 0x3C (border waveform): "GS transition, follow LUT" with LUT0, the
# waveform that drives pixels black, or LUT1, the one that drives them white.
BORDER_BLACK = 0x04
BORDER_WHITE = 0x05

# Command 0x22 parameter: clock and analog on, load temperature, load the OTP
# waveform, display (mode 1), analog and clock off again.
_FULL_REFRESH = 0xF7


class EPD:
    def __init__(self, spi_id=1, sck=10, mosi=11, cs=9, dc=8, rst=12, busy=13, pwr=14,
                 baudrate=4_000_000):
        # Set up the SPI bus *before* the DC pin. SPI1's default MISO pin is GP8,
        # which is our DC line; new MicroPython builds leave it alone when
        # miso=None, older ones hand it to the SPI block anyway. Creating the DC
        # pin afterwards turns GP8 back into a plain output on all versions, so
        # the bus must never be re-initialised later.
        self._spi = SPI(spi_id, baudrate=baudrate, polarity=0, phase=0,
                        sck=Pin(sck), mosi=Pin(mosi), miso=None)
        self._cs = Pin(cs, Pin.OUT, value=1)
        self._dc = Pin(dc, Pin.OUT, value=0)
        self._rst = Pin(rst, Pin.OUT, value=1)
        self._busy = Pin(busy, Pin.IN, Pin.PULL_UP)  # high = busy (and in deep sleep)
        # PWR only exists on newer 9-pin modules; the board pulls it high anyway.
        self._pwr = Pin(pwr, Pin.OUT, value=1) if pwr is not None else None
        self._byte = bytearray(1)
        self._awake = False
        self._refreshing = False

    def _command(self, command, data=None):
        self._dc(0)
        self._cs(0)
        self._byte[0] = command
        self._spi.write(self._byte)
        self._cs(1)
        if data:
            self._dc(1)
            self._cs(0)
            self._spi.write(data)
            self._cs(1)

    def busy(self):
        return self._busy.value() == 1

    def wait_idle(self, timeout_ms):
        """Wait for BUSY to go low; OSError after timeout_ms."""
        start = time.ticks_ms()
        while self._busy.value():
            if time.ticks_diff(time.ticks_ms(), start) > timeout_ms:
                raise OSError("e-paper busy for %d ms - check the display cable" % timeout_ms)
            time.sleep_ms(10)

    def _wait_started(self, timeout_ms=200):
        """Wait for BUSY to go high, the sign that a refresh has begun; OSError if it never does."""
        start = time.ticks_ms()
        while not self._busy.value():
            if time.ticks_diff(time.ticks_ms(), start) > timeout_ms:
                raise OSError("e-paper did not start the refresh - check the display cable")
            time.sleep_ms(1)

    def init(self, border=BORDER_BLACK):
        """Wake the panel with a hardware reset and set it up for a full refresh."""
        if self._pwr is not None:
            self._pwr(1)
        time.sleep_ms(10)
        self._rst(0)
        time.sleep_ms(10)
        self._rst(1)
        time.sleep_ms(10)
        self.wait_idle(1000)
        self._command(0x12)                       # software reset
        time.sleep_ms(10)
        self.wait_idle(1000)
        self._command(0x01, b"\x27\x01\x00")      # 296 gate lines (0x127 + 1), normal scan
        self._command(0x11, b"\x03")              # data entry: x then y increment
        self._command(0x44, b"\x00\x0f")          # RAM x window: bytes 0..15 (128 px)
        self._command(0x45, b"\x00\x00\x27\x01")  # RAM y window: rows 0..295
        self._command(0x3C, bytes((border,)))     # border waveform
        self._command(0x21, b"\x00\x80")          # RAM used as is; source outputs S8..S167
        self._command(0x18, b"\x80")              # internal temperature sensor
        self._command(0x4E, b"\x00")              # RAM x counter = 0
        self._command(0x4F, b"\x00\x00")          # RAM y counter = 0
        self.wait_idle(1000)
        self._awake = True

    def show(self, buf, timeout_ms=15000):
        """Full refresh with a BUFFER_SIZE image. Blocks while the panel updates (about 2-3 s)."""
        if len(buf) != BUFFER_SIZE:
            raise ValueError("image must be %d bytes" % BUFFER_SIZE)
        if not self._awake:
            self.init()
        # On black/white panels the red RAM does not select the waveform
        # (datasheet table 6-5), so only the black/white RAM is written.
        self._command(0x24, buf)
        self._command(0x22, bytes((_FULL_REFRESH,)))
        self._refreshing = True
        self._command(0x20)                       # master activation
        try:
            # BUSY has to go high and then low again. If the panel missed the command,
            # BUSY just stays low, and that must not pass for a finished refresh.
            self._wait_started()
            self.wait_idle(timeout_ms)
        except OSError:
            self._refreshing = False              # give up; sleep() won't wait again
            raise
        self._refreshing = False

    def sleep(self):
        """Deep sleep (the picture stays). The next init() wakes the panel with a reset."""
        if self._refreshing:
            # Interrupted (Ctrl-C) during a refresh: let it finish first.
            try:
                self.wait_idle(15000)
            except OSError:
                pass
            self._refreshing = False
        self._command(0x10, b"\x01")              # deep sleep mode 1; BUSY stays high
        time.sleep_ms(2)
        self._awake = False
