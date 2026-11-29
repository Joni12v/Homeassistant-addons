"""128 x 64 system overview, using the same image for OLED and web preview."""
from datetime import datetime
from zoneinfo import ZoneInfo
import math
import json
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

FONT = ImageFont.load_default(size=8)
KEYS = ('cpu_usage', 'ram_usage', 'cpu_temp', 'ssd_temp', 'fan', 'ip')
PREVIOUS_CPU = None


def local_cpu():
    global PREVIOUS_CPU
    values = list(map(int, Path('/proc/stat').read_text().splitlines()[0].split()[1:9]))
    total, idle = sum(values), values[3] + values[4]
    previous, PREVIOUS_CPU = PREVIOUS_CPU, (total, idle)
    if previous is None or total <= previous[0]:
        return None
    return 100 * (1 - (idle - previous[1]) / (total - previous[0]))


def number(value):
    try:
        value = float(value)
        return value if math.isfinite(value) else None
    except (ValueError, TypeError):
        return None


def values(config, entities, online):
    result = dict.fromkeys(KEYS)
    result['_units'] = {}
    bindings = config.get('dashboard', {})
    for key in KEYS:
        binding = bindings.get(key, {})
        entity_id = binding.get('entity', '')
        if entity_id:
            entity = entities.get(entity_id) if online else None
            if entity and entity['state'] not in ('unknown', 'unavailable'):
                attribute = binding.get('attribute', '')
                result[key] = entity['attributes'].get(attribute) if attribute else entity['state']
                result['_units'][key] = entity['attributes'].get('unit_of_measurement', '') if not attribute else ''
            continue
        try:
            if key == 'cpu_usage':
                result[key] = local_cpu()
            elif key == 'ram_usage':
                mem = {s.split(':')[0]: int(s.split()[1]) for s in Path('/proc/meminfo').read_text().splitlines() if s.startswith(('MemTotal:', 'MemAvailable:'))}
                result[key] = 100 * (1 - mem['MemAvailable'] / mem['MemTotal'])
            elif key == 'cpu_temp':
                result[key] = float(Path('/sys/class/thermal/thermal_zone0/temp').read_text()) / 1000
            elif key == 'ip':
                result[key] = bindings.get('ip_text', '192.168.178.147')
            elif online:
                candidates = [e for e in entities.values() if (key == 'fan' and e['entity_id'].startswith('switch.rpi_gpio')) or (key == 'ssd_temp' and e['attributes'].get('device_class') == 'temperature' and any(s in (e['entity_id'] + str(e['attributes'].get('friendly_name', ''))).lower() for s in ('nvme', 'ssd')))]
                if len(candidates) == 1 and candidates[0]['state'] not in ('unknown', 'unavailable'):
                    result[key] = candidates[0]['state']
        except (OSError, ValueError, ZeroDivisionError):
            pass
    return result


def slot_text(config, data, key, default_label, default_unit='', include_label=True):
    binding = config.get('dashboard', {}).get(key, {})
    label = binding.get('label', default_label)
    value = data.get(key)
    unit = binding.get('unit', '') or data.get('_units', {}).get(key, default_unit)
    n = number(value)
    if value is None or value in ('unknown', 'unavailable'):
        value, unit = '--', ''
    elif key == 'fan' and value in ('on', 'off', True, False):
        value = 'EIN' if value in ('on', True) else 'AUS'
    elif n is not None:
        n *= binding.get('scale', 1)
        precision = binding.get('precision', 0)
        value = f'{n:g}' if precision == -1 else f'{n:.{precision}f}'
    elif isinstance(value, (dict, list)):
        value = json.dumps(value, ensure_ascii=False, separators=(',', ':'))
    return (label + ': ' if label and include_label else '') + str(value) + str(unit)


def render(config, data):
    image = Image.new('1', (128, 64))
    draw = ImageDraw.Draw(image)
    show_fan = config.get('dashboard', {}).get('show_fan', True)
    body_font = FONT if show_fan else ImageFont.load_default(size=9)

    def text(x, y, value, width=128):
        value = str(value)
        font = FONT if y == 0 else body_font
        while value and draw.textlength(value, font=font) > width:
            value = value[:-1]
        draw.text((x, y), value, font=font, fill=1)

    clock = datetime.now(ZoneInfo(config['timezone'])).strftime('%H:%M')
    text(0, 0, 'HOME ASSISTANT', 98)
    draw.text((128-draw.textlength(clock, font=FONT), 0), clock, font=FONT, fill=1)
    draw.line((0, 10, 127, 10), fill=1)
    cpu_y, ram_y, value_y = (13, 23, 34) if show_fan else (14, 28, 42)
    bar_height = 7 if show_fan else 10
    for key, label, y in [('cpu_usage', 'CPU', cpu_y), ('ram_usage', 'RAM', ram_y)]:
        n = number(data[key])
        binding = config.get('dashboard', {}).get(key, {})
        if n is not None:
            n *= binding.get('scale', 1)
        text(0, y, binding.get('label', label), 23)
        percent = slot_text(config, data, key, '', '%', include_label=False)
        text(24, y, percent, 28)
        draw.rectangle((54, y+1, 127, y+bar_height), outline=1)
        if n is not None:
            pixels = round(max(0, min(100, n)) / 100 * 70)
            if pixels:
                draw.rectangle((56, y+3, 55+pixels, y+bar_height-2), fill=1)
    text(0, value_y, slot_text(config, data, 'cpu_temp', 'CPU', 'C'), 63)
    text(65, value_y, slot_text(config, data, 'ssd_temp', 'SSD', 'C'), 63)
    if show_fan:
        text(0, 44, config.get('message') or slot_text(config, data, 'fan', 'LUEFTER'), 128)
    draw.line((0, 53, 127, 53), fill=1)
    text(0, 55, slot_text(config, data, 'ip', 'IP'), 128)
    return image
