import os
import json
import time
import math
import colorsys
import signal
import threading
import urllib.request
import paho.mqtt.client as mqtt
from pi5neo import Pi5Neo

with open("/data/options.json") as f:
    options = json.load(f)

COUNT = options["led_count"]
BASE = "pi5_neopixel"

EFFECTS = [
    "Dauerlicht",
    "Rot blinken",
    "Blinken",
    "Regenbogen",
    "Lauflicht",
    "Pulsieren",
    "Farbwechsel",
    "Knight Rider"
]

request = urllib.request.Request(
    "http://supervisor/services/mqtt",
    headers={
        "Authorization":
        "Bearer " + os.environ["SUPERVISOR_TOKEN"]
    }
)

with urllib.request.urlopen(request, timeout=15) as r:
    broker = json.load(r)["data"]

neo = Pi5Neo(
    "/dev/spidev0.0",
    num_leds=COUNT,
    spi_speed_khz=800,
    quiet_mode=True
)

states = [
    {
        "state": "OFF",
        "brightness": 64,
        "color_mode": "rgb",
        "color": {"r": 255, "g": 255, "b": 255},
        "effect": "Dauerlicht"
    }
    for _ in range(COUNT)
]

lock = threading.Lock()
stop = threading.Event()

def clamp(value):
    return max(0, min(255, int(value)))

def rainbow(hue):
    return tuple(
        int(x * 255)
        for x in colorsys.hsv_to_rgb(
            hue % 1.0, 1.0, 1.0
        )
    )

def pixel_color(i, s, t):
    if s["state"] != "ON":
        return (0, 0, 0)

    brightness = s["brightness"] / 255
    effect = s["effect"]
    c = s["color"]

    r, g, b = c["r"], c["g"], c["b"]

    if effect == "Rot blinken":
        r, g, b = 255, 0, 0
        if t % 1.0 >= 0.5:
            brightness = 0

    elif effect == "Blinken":
        if t % 1.0 >= 0.5:
            brightness = 0

    elif effect == "Regenbogen":
        r, g, b = rainbow(
            t / 5 + i / COUNT
        )

    elif effect == "Lauflicht":
        position = int(t / 0.25) % COUNT
        if i != position:
            brightness = 0

    elif effect == "Pulsieren":
        brightness *= (
            0.5 - 0.5 * math.cos(
                t * 2 * math.pi / 3
            )
        )

    elif effect == "Farbwechsel":
        r, g, b = rainbow(t / 8)

    elif effect == "Knight Rider":
        r, g, b = 255, 0, 0
        period = max(1, 2 * (COUNT - 1))
        position = int(t / 0.25) % period

        if position >= COUNT:
            position = period - position

        distance = abs(i - position)

        if distance == 1:
            brightness *= 0.15
        elif distance > 1:
            brightness = 0

    return (
        clamp(r * brightness),
        clamp(g * brightness),
        clamp(b * brightness)
    )

def publish_state(client, i):
    client.publish(
        f"{BASE}/{i}/state",
        json.dumps(states[i]),
        qos=1,
        retain=True
    )

def on_connect(client, userdata, flags,
               reason_code, properties):

    if reason_code.is_failure:
        print("MQTT Fehler:", reason_code)
        return

    print("MQTT verbunden")

    with lock:
        for i in range(COUNT):
            config = {
                "name": f"LED {i + 1}",
                "unique_id": f"pi5_neopixel_{i + 1}",
                "schema": "json",
                "command_topic": f"{BASE}/{i}/set",
                "state_topic": f"{BASE}/{i}/state",
                "availability_topic": f"{BASE}/status",
                "brightness": True,
                "brightness_scale": 255,
                "supported_color_modes": ["rgb"],
                "effect": True,
                "effect_list": EFFECTS,
                "transition": False,
                "flash": False,
                "device": {
                    "identifiers": ["pi5_neopixel"],
                    "name": "Pi5 NeoPixel",
                    "manufacturer": "DIY",
                    "model": "WS2812 SPI"
                }
            }

            client.publish(
                f"homeassistant/light/pi5neo_{i + 1}/config",
                json.dumps(config),
                qos=1,
                retain=True
            )

            client.subscribe(
                f"{BASE}/{i}/set",
                qos=1
            )

            publish_state(client, i)

    client.publish(
        f"{BASE}/status",
        "online",
        qos=1,
        retain=True
    )

    print(f"{COUNT} LEDs eingerichtet")
    print("Effekte:", ", ".join(EFFECTS))

def on_message(client, userdata, msg):
    if msg.retain:
        return

    try:
        i = int(msg.topic.split("/")[-2])

        if not 0 <= i < COUNT:
            return

        data = json.loads(msg.payload)

        with lock:
            s = states[i]

            if data.get("state") in ("ON", "OFF"):
                s["state"] = data["state"]

            if "brightness" in data:
                s["brightness"] = clamp(
                    data["brightness"]
                )

            if "color" in data:
                c = data["color"]
                s["color"] = {
                    "r": clamp(c["r"]),
                    "g": clamp(c["g"]),
                    "b": clamp(c["b"])
                }

                if "effect" not in data:
                    s["effect"] = "Dauerlicht"

            if data.get("effect") in EFFECTS:
                s["effect"] = data["effect"]

            publish_state(client, i)

    except Exception as e:
        print("LED Fehler:", e)

client = mqtt.Client(
    mqtt.CallbackAPIVersion.VERSION2,
    client_id="pi5_neopixel"
)

if broker.get("username"):
    client.username_pw_set(
        broker["username"],
        broker.get("password")
    )

client.will_set(
    f"{BASE}/status",
    "offline",
    qos=1,
    retain=True
)

client.on_connect = on_connect
client.on_message = on_message

def shutdown(*args):
    stop.set()

signal.signal(signal.SIGTERM, shutdown)
signal.signal(signal.SIGINT, shutdown)

neo.fill_strip(0, 0, 0)
neo.update_strip()

print("Pi5 NeoPixel Version 1.1.0")
print(f"Gestartet mit {COUNT} LEDs")

client.connect_async(
    broker["host"],
    int(broker["port"]),
    60
)

client.loop_start()

last_frame = None
start_time = time.monotonic()

try:
    while not stop.is_set():
        t = time.monotonic() - start_time

        with lock:
            frame = [
                pixel_color(i, s, t)
                for i, s in enumerate(states)
            ]

        if frame != last_frame:
            for i, color in enumerate(frame):
                neo.set_led_color(i, *color)

            neo.update_strip(sleep_duration=0.001)
            last_frame = frame

        stop.wait(0.05)

finally:
    try:
        neo.fill_strip(0, 0, 0)
        neo.update_strip()
    finally:
        neo.close()

        if client.is_connected():
            client.publish(
                f"{BASE}/status",
                "offline",
                qos=1,
                retain=True
            ).wait_for_publish(timeout=3)

        client.disconnect()
        client.loop_stop()
