from machine import Pin
import time

# ESP32 GPIO assignments (matching your actual wiring)
# Green = GPIO27, Yellow = GPIO33, Red = GPIO32
leds = {
    "1": Pin(27, Pin.OUT, value=0),  # Green
    "2": Pin(33, Pin.OUT, value=0),  # Yellow
    "3": Pin(32, Pin.OUT, value=0),  # Red
}


def all_off():
    for led in leds.values():
        led.value(0)


def handle_command(command):
    parts = command.strip().lower().split()

    if len(parts) != 2:
        return "Invalid command"

    target, action = parts

    if target == "all" and action in ("on", "off"):
        value = 1 if action == "on" else 0
        for led in leds.values():
            led.value(value)
        return "All LEDs " + action.upper()

    if target not in leds:
        return "Invalid LED"

    if action == "on":
        leds[target].value(1)
    elif action == "off":
        leds[target].value(0)
    elif action == "toggle":
        leds[target].value(not leds[target].value())
    else:
        return "Invalid action"

    return "LED " + target + " " + action.upper()


all_off()
print("ESP32 LED controller ready")

while True:
    try:
        command = input()
        print(handle_command(command))
    except KeyboardInterrupt:
        all_off()
        print("All LEDs OFF")
        break
    except Exception as error:
        all_off()
        print("Error:", error)
        time.sleep_ms(200)
