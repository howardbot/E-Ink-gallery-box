# E-Ink Gallery Box settings. After changing this file, copy it to the Pico again.

# Panel mounted upside down? True turns every picture and message by 180 degrees.
FLIP_180 = False

# On USB power the timer chip does not restart the Pico, so the firmware
# changes the picture itself every this many minutes. The least is 3: the
# display's maker asks for at least 3 minutes between refreshes.
USB_INTERVAL_MIN = 60

# Below this battery voltage the frame shows "Please charge" instead of a photo,
# and it keeps showing it until the battery is back above this + 0.15 V.
LOW_BATTERY_V = 3.45

# Colour of the narrow border around the picture area: True = black, False = white.
BLACK_BORDER = True
