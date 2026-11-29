import io
import html
from infrared import Receiver
from dashboard import KEYS, values as dashboard_values, render as dashboard_render
import copy
import json
import logging
import math
import os
from pathlib import Path
import secrets
import signal
import threading
import time
import urllib.request
from datetime import datetime
from zoneinfo import ZoneInfo

from flask import Flask, jsonify, request, send_file
from waitress import serve
import paho.mqtt.client as mqtt
from luma.core.interface.serial import i2c
from luma.oled.device import ssd1306
from luma.core.render import canvas

logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
LOG = logging.getLogger('oled')
BASE = 'pironman_oled'
STORE = Path(os.environ.get('OLED_DATA', '/data')) / 'display.json'
LOCK = threading.RLock()
STOP = threading.Event()
CSRF = secrets.token_urlsafe(32)
DEFAULT = dict(enabled=True, brightness=128, rotation=0, interval=5, timezone='Europe/Berlin',
               message='', lines=[dict(kind='text', label='', value='HOME ASSISTANT', attribute=''),
                                  dict(kind='cpu', label='CPU', value='', attribute=''),
                                  dict(kind='text', label='IP', value='192.168.178.147', attribute=''),
                                  dict(kind='clock', label='', value='%H:%M:%S', attribute='')])


def validate(data):
    if not isinstance(data, dict):
        raise ValueError('Konfiguration muss ein Objekt sein.')
    result = {}
    for key, lo, hi in [('brightness', 0, 255), ('interval', 2, 60), ('rotation', 0, 2)]:
        value = data.get(key, DEFAULT[key])
        if isinstance(value, bool) or not isinstance(value, int) or not lo <= value <= hi:
            raise ValueError(f'{key}: gültiger Bereich {lo}–{hi}.')
        if key == 'rotation' and value not in (0, 2):
            raise ValueError('Drehung muss 0 oder 2 sein.')
        result[key] = value
    if not isinstance(data.get('enabled'), bool):
        raise ValueError('Displaystatus muss ein Wahrheitswert sein.')
    result['enabled'] = data['enabled']
    for key, limit in [('timezone', 80), ('message', 120)]:
        value = data.get(key, DEFAULT[key])
        if not isinstance(value, str) or len(value) > limit:
            raise ValueError(f'{key}: maximal {limit} Zeichen.')
        result[key] = value
    try:
        ZoneInfo(result['timezone'])
    except Exception:
        raise ValueError('Unbekannte Zeitzone.') from None
    lines = data.get('lines')
    if not isinstance(lines, list) or len(lines) != 4:
        raise ValueError('Es werden genau vier Displayzeilen benötigt.')
    result['layout'] = data.get('layout', 'lines')
    if result['layout'] not in ('lines', 'dashboard'):
        raise ValueError('Unbekanntes Layout.')
    dashboard = data.get('dashboard', {})
    if not isinstance(dashboard, dict):
        raise ValueError('Ungültige Dashboardkonfiguration.')
    result['dashboard'] = {}
    show_fan = dashboard.get('show_fan', True)
    if not isinstance(show_fan, bool):
        raise ValueError('Sichtbarkeit der Textzeile muss ein Wahrheitswert sein.')
    result['dashboard']['show_fan'] = show_fan
    for key in KEYS:
        binding = dashboard.get(key, {})
        if not isinstance(binding, dict):
            raise ValueError('Ungültige Datenquelle.')
        result['dashboard'][key] = {}
        for field in ('entity', 'attribute'):
            value = binding.get(field, '')
            if not isinstance(value, str) or len(value) > 200:
                raise ValueError('Ungültige Datenquelle.')
            result['dashboard'][key][field] = value.strip()
        for field, default, limit in [('label', {'cpu_usage':'CPU','ram_usage':'RAM','cpu_temp':'CPU','ssd_temp':'SSD','fan':'LUEFTER','ip':'IP'}[key], 24), ('unit', '', 24)]:
            value = binding.get(field, default)
            if not isinstance(value, str) or len(value) > limit:
                raise ValueError(f'{field}: maximal {limit} Zeichen.')
            result['dashboard'][key][field] = value.strip()
        precision, scale = binding.get('precision', 0), binding.get('scale', 1)
        if isinstance(precision, bool) or not isinstance(precision, int) or not -1 <= precision <= 6:
            raise ValueError('Nachkommastellen müssen zwischen Automatisch und 6 liegen.')
        if isinstance(scale, bool) or not isinstance(scale, (int, float)) or not math.isfinite(scale) or abs(scale) > 1000000:
            raise ValueError('Ungültiger Umrechnungsfaktor.')
        result['dashboard'][key].update(precision=precision, scale=scale)
    ip_text = dashboard.get('ip_text', '192.168.178.147')
    if not isinstance(ip_text, str) or len(ip_text) > 45:
        raise ValueError('Ungültiger IP-Text.')
    result['dashboard']['ip_text'] = ip_text.strip()
    result['lines'] = []
    for row in lines:
        if not isinstance(row, dict) or row.get('kind') not in ('text', 'clock', 'cpu', 'entity', 'mqtt'):
            raise ValueError('Unbekannte Zeilenquelle.')
        clean = {'kind': row['kind']}
        for key, limit in [('label', 24), ('value', 200), ('attribute', 80), ('unit', 24), ('fallback', 80)]:
            value = row.get(key, '—' if key == 'fallback' else '')
            if not isinstance(value, str) or len(value) > limit:
                raise ValueError(f'Zeilenfeld {key}: maximal {limit} Zeichen.')
            clean[key] = value.strip()
        precision = row.get('precision', -1)
        if isinstance(precision, bool) or not isinstance(precision, int) or not -1 <= precision <= 6:
            raise ValueError('Nachkommastellen müssen zwischen Automatisch und 6 liegen.')
        scale = row.get('scale', 1)
        if isinstance(scale, bool) or not isinstance(scale, (int, float)) or not math.isfinite(scale) or abs(scale) > 1000000:
            raise ValueError('Ungültiger Umrechnungsfaktor.')
        clean.update(precision=precision, scale=scale)
        if clean['kind'] in ('entity', 'mqtt') and not clean['value']:
            raise ValueError('Entität bzw. MQTT-Thema fehlt.')
        if clean['kind'] == 'mqtt' and any(c in clean['value'] for c in ('#', '+', '\x00')):
            raise ValueError('MQTT-Themen müssen ohne Platzhalter angegeben werden.')
        result['lines'].append(clean)
    return result


try:
    CONFIG = validate(json.loads(STORE.read_text())) if STORE.exists() else copy.deepcopy(DEFAULT)
except Exception:
    LOG.exception('Gespeicherte Einstellungen ungültig; starte mit Standardwerten.')
    CONFIG = copy.deepcopy(DEFAULT)

STATUS = dict(mqtt=False, ha=False, oled=False, error='', last_frame=None, lines=[])
ENTITIES = {}
VALUES = {}
SUBSCRIBED = set()
CLIENT = None
FRAME = None
IR = Receiver(STORE.with_name('ir.json'), STOP, lambda: CLIENT)


def snapshot():
    with LOCK:
        return copy.deepcopy(CONFIG)


def api_get(path):
    req = urllib.request.Request('http://supervisor/' + path,
                                 headers={'Authorization': 'Bearer ' + os.environ['SUPERVISOR_TOKEN']})
    with urllib.request.urlopen(req, timeout=10) as response:
        return json.load(response)


def save(data):
    global CONFIG
    clean = validate(data)
    with LOCK:
        STORE.parent.mkdir(parents=True, exist_ok=True)
        temporary = STORE.with_suffix('.tmp')
        temporary.write_text(json.dumps(clean, ensure_ascii=False, indent=2))
        temporary.replace(STORE)
        CONFIG = clean
    update_subscriptions()
    publish_state()


def update_subscriptions():
    global SUBSCRIBED
    if CLIENT is None or not CLIENT.is_connected():
        return
    topics = {row['value'] for row in snapshot()['lines'] if row['kind'] == 'mqtt'}
    with LOCK:
        previous = SUBSCRIBED.copy()
        SUBSCRIBED = topics
    for topic in previous - topics:
        CLIENT.unsubscribe(topic)
        with LOCK:
            VALUES.pop(topic, None)
    for topic in topics - previous:
        CLIENT.subscribe(topic, qos=1)


def publish_state():
    if CLIENT is None or not CLIENT.is_connected():
        return
    c = snapshot()
    for name, value in [('display', 'ON' if c['enabled'] else 'OFF'),
                        ('brightness', str(c['brightness'])), ('message', c['message']),
                        ('rotation', 'Normal' if c['rotation'] == 0 else '180 Grad')]:
        CLIENT.publish(f'{BASE}/{name}/state', value, qos=1, retain=True)


def discovery(client):
    common = dict(availability_topic=f'{BASE}/status',
                  device=dict(identifiers=['pironman_oled'], name='Pironman 5 OLED',
                              manufacturer='DIY', model='SSD1306', sw_version='2.3.1'))
    items = [('switch', 'display', dict(name='Display', icon='mdi:monitor')),
             ('number', 'brightness', dict(name='Helligkeit', min=0, max=255, step=1, mode='slider', icon='mdi:brightness-6')),
             ('text', 'message', dict(name='Nachricht', max=120, mode='text', icon='mdi:message-text')),
             ('select', 'rotation', dict(name='Ausrichtung', options=['Normal', '180 Grad'], icon='mdi:screen-rotation'))]
    for platform, name, extra in items:
        payload = dict(common, unique_id=f'{BASE}_{name}', command_topic=f'{BASE}/{name}/set',
                       state_topic=f'{BASE}/{name}/state', **extra)
        client.publish(f'homeassistant/{platform}/{BASE}_{name}/config', json.dumps(payload), qos=1, retain=True)
    IR.discover()


def on_connect(client, userdata, flags, reason_code, properties):
    global SUBSCRIBED
    if reason_code.is_failure:
        LOG.warning('MQTT-Anmeldung fehlgeschlagen: %s', reason_code)
        return
    with LOCK:
        STATUS['mqtt'] = True
        SUBSCRIBED = set()
    for name in ('display', 'brightness', 'message', 'rotation'):
        client.subscribe(f'{BASE}/{name}/set', qos=1)
    client.subscribe('homeassistant/status', qos=1)
    discovery(client)
    update_subscriptions()
    publish_state()
    client.publish(f'{BASE}/status', 'online', qos=1, retain=True)
    LOG.info('MQTT verbunden; vier Home-Assistant-Steuerelemente veröffentlicht.')


def on_disconnect(client, userdata, disconnect_flags, reason_code, properties):
    with LOCK:
        STATUS['mqtt'] = False


def on_message(client, userdata, msg):
    try:
        if len(msg.payload) > 8192:
            return
        text = msg.payload.decode('utf-8')
        if msg.topic == 'homeassistant/status' and text == 'online':
            discovery(client)
            publish_state()
            return
        name = msg.topic.removeprefix(BASE + '/').removesuffix('/set')
        if msg.topic in {f'{BASE}/{n}/set' for n in ('display', 'brightness', 'message', 'rotation')}:
            if msg.retain:
                return
            with LOCK:
                c = snapshot()
                if name == 'display':
                    if text not in ('ON', 'OFF'):
                        raise ValueError('Display erwartet ON/OFF.')
                    c['enabled'] = text == 'ON'
                elif name == 'brightness':
                    c['brightness'] = int(float(text))
                elif name == 'message':
                    c['message'] = text
                else:
                    if text not in ('Normal', '180 Grad'):
                        raise ValueError('Ungültige Ausrichtung.')
                    c['rotation'] = 0 if text == 'Normal' else 2
                save(c)
        else:
            with LOCK:
                if msg.topic in SUBSCRIBED:
                    VALUES[msg.topic] = text[:2000]
    except Exception as error:
        LOG.warning('MQTT-Nachricht verworfen: %s', error)


def mqtt_loop():
    global CLIENT
    while not STOP.is_set():
        try:
            broker = api_get('services/mqtt')['data']
            client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id='pironman-oled')
            client.username_pw_set(broker['username'], broker['password'])
            client.will_set(f'{BASE}/status', 'offline', qos=1, retain=True)
            client.on_connect = on_connect
            client.on_disconnect = on_disconnect
            client.on_message = on_message
            client.reconnect_delay_set(1, 60)
            CLIENT = client
            client.connect(broker['host'], int(broker['port']), 60)
            client.loop_start()
            STOP.wait()
            client.publish(f'{BASE}/status', 'offline', qos=1, retain=True).wait_for_publish(timeout=3)
            client.disconnect()
            client.loop_stop()
            return
        except Exception:
            LOG.warning('MQTT noch nicht erreichbar; neuer Versuch in 15 Sekunden.')
            STOP.wait(15)


def ha_loop():
    global ENTITIES
    while not STOP.is_set():
        try:
            states = api_get('core/api/states')
            with LOCK:
                ENTITIES = {s['entity_id']: s for s in states}
                STATUS['ha'] = True
        except Exception:
            with LOCK:
                STATUS['ha'] = False
        STOP.wait(snapshot()['interval'])


def render_lines(c):
    rows = []
    with LOCK:
        entities, values, available = ENTITIES.copy(), VALUES.copy(), STATUS['ha']
    for row in c['lines']:
        kind, value = row['kind'], row['value']
        unit = ''
        missing = False
        try:
            if kind == 'clock':
                value = datetime.now(ZoneInfo(c['timezone'])).strftime(value or '%H:%M:%S')
            elif kind == 'cpu':
                value = round(float(Path('/sys/class/thermal/thermal_zone0/temp').read_text()) / 1000, 1)
                unit = '°C'
            elif kind == 'entity':
                entity = entities.get(value)
                if not available:
                    value, missing = 'HA offline', True
                elif not entity:
                    value, missing = 'Nicht gefunden', True
                elif row['attribute']:
                    value = entity['attributes'].get(row['attribute'])
                    missing = value is None
                else:
                    value = entity['state']
                    missing = value in ('unknown', 'unavailable')
                    unit = str(entity['attributes'].get('unit_of_measurement', ''))
            elif kind == 'mqtt':
                value = values.get(value, 'Warte auf MQTT')
                missing = value == 'Warte auf MQTT'
                if row['attribute'] and value != 'Warte auf MQTT':
                    obj = json.loads(value)
                    for part in row['attribute'].split('.'):
                        obj = obj[part]
                    value = obj
                    missing = value is None
        except Exception:
            value, missing = 'Wert nicht lesbar', True
        if missing:
            value = row.get('fallback', '—')
            unit = ''
        elif kind in ('entity', 'mqtt', 'cpu'):
            try:
                number = float(value)
                if not math.isfinite(number):
                    raise ValueError('Nicht endlich')
                number *= row.get('scale', 1)
                precision = row.get('precision', -1)
                value = f'{number:.{precision}f}' if precision >= 0 else (str(value) if row.get('scale', 1) == 1 else f'{number:g}')
            except (ValueError, TypeError):
                value = str(value)
            unit = row.get('unit') or unit
        value = str(value) + (' ' + unit if unit else '')
        rows.append((row['label'] + ': ' if row['label'] else '') + value)
    if c['message']:
        rows[3] = c['message']
    return rows


def oled_loop():
    global FRAME
    device = None
    while not STOP.is_set():
        try:
            if device is None:
                device = ssd1306(i2c(port=1, address=0x3C), width=128, height=64)
                LOG.info('OLED initialisiert 0x3C.')
            c = snapshot()
            rows = render_lines(c)
            image = None
            if c.get('layout') == 'dashboard':
                with LOCK:
                    source = ENTITIES.copy()
                    online = STATUS['ha']
                data = dashboard_values(c, source, online)
                image = dashboard_render(c, data)
                rows = [f'{k}: {data[k]}' for k in KEYS]
            device.rotate = c['rotation']
            device.contrast(c['brightness'])
            if c['enabled']:
                device.show()
                if image is not None:
                    device.display(image)
                else:
                    with canvas(device) as draw:
                        for n, line in enumerate(rows):
                            draw.text((0, n * 16), line, fill='white')
            else:
                device.hide()
            with LOCK:
                FRAME = image.copy() if image is not None else None
                STATUS.update(oled=True, error='', last_frame=time.time(), lines=rows)
        except Exception as error:
            with LOCK:
                STATUS.update(oled=False, error=str(error))
            LOG.warning('OLED: %s', error)
            device = None
        STOP.wait(1)
    if device:
        device.cleanup()


app = Flask(__name__)
IR.routes(app)
app.config['MAX_CONTENT_LENGTH'] = 16384


@app.before_request
def protect():
    # Ingress is the only published entry point; no host port is exposed.
    if request.remote_addr != '172.30.32.2':
        return jsonify(error='Zugriff nur über Home Assistant Ingress.'), 403
    if request.method == 'POST' and not secrets.compare_digest(request.headers.get('X-OLED-Token', ''), CSRF):
        return jsonify(error='Seite bitte neu laden.'), 403


@app.after_request
def headers(response):
    response.headers['Cache-Control'] = 'no-store'
    response.headers['X-Content-Type-Options'] = 'nosniff'
    return response


@app.get('/')
def index():
    return send_file('/app/index.html')


@app.get('/api/state')
def state():
    with LOCK:
        return jsonify(config=CONFIG, status=STATUS, token=CSRF)


@app.get('/api/entities')
def entities():
    with LOCK:
        return jsonify([dict(id=s['entity_id'], name=s['attributes'].get('friendly_name', s['entity_id']),
                             state=s['state'], unit=s['attributes'].get('unit_of_measurement', ''),
                             attributes={k: str(v)[:160] for k, v in s['attributes'].items()}) for s in ENTITIES.values()])


@app.post('/api/config')
def config():
    try:
        save(request.get_json())
        return jsonify(ok=True)
    except (ValueError, TypeError) as error:
        return jsonify(error=str(error)), 400


@app.get('/preview.png')
def preview():
    with LOCK:
        image = FRAME.copy() if FRAME is not None else None
    if image is None:
        return '', 204
    stream = io.BytesIO()
    image.save(stream, format='PNG')
    stream.seek(0)
    return send_file(stream, mimetype='image/png')


@app.get('/readme')
def readme():
    content = html.escape(Path('/app/README.md').read_text(encoding='utf-8'))
    return ('<!doctype html><html lang="de"><meta charset="utf-8"><title>Pironman OLED · README</title>'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            '<style>body{margin:2rem auto;max-width:70rem;padding:0 1rem;font:16px/1.6 system-ui;'
            'color:#e8f2fa;background:#101820}pre{white-space:pre-wrap;overflow-wrap:anywhere;font:inherit}</style>'
            '<pre>' + content + '</pre></html>')


def main():
    signal.signal(signal.SIGTERM, lambda *_: STOP.set())
    for target in (mqtt_loop, ha_loop, oled_loop, IR.run):
        threading.Thread(target=target, daemon=True).start()
    serve(app, host='0.0.0.0', port=8099, threads=4)


if __name__ == '__main__':
    main()
