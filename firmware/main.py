# E-Ink Gallery Box firmware. MicroPython runs this file at every power-up.
# Settings are in config.py, the work is done in gallery.py.

try:
    import gallery
    gallery.main()
except BaseException as e:
    # Last resort (a missing file, a bug): report it, and make sure a battery
    # wake-up still ends with DONE high so the timer switches the power off.
    # On USB power this only switches the battery path off.
    import sys
    sys.print_exception(e)
    if not isinstance(e, KeyboardInterrupt):
        import time
        from machine import Pin
        done = Pin(15, Pin.OUT, value=0)
        time.sleep_ms(1)
        done.value(1)
