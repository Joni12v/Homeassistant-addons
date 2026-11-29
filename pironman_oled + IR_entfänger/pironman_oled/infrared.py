"""Pironman IR input on GPIO13; learned pulse patterns and MQTT triggers."""
import copy
import json
import logging
import secrets
import threading
import time
from datetime import timedelta
from pathlib import Path
from flask import jsonify, request

LOG = logging.getLogger('infrared')


def valid_frame(pulses):
    return (12 <= len(pulses) <= 300 and len(pulses) % 2 == 1
            and all(80 <= p < 15000 for p in pulses) and sum(pulses) < 180000)


def matches(a, b):
    return len(a) == len(b) and all(abs(x-y) <= max(150, y*0.25) for x, y in zip(a, b))


class Frames:
    def __init__(self):
        self.reset()

    def reset(self):
        self.last = None
        self.level = None
        self.pulses = []
        self.bad = False

    def finish(self):
        result = self.pulses if not self.bad and valid_frame(self.pulses) else None
        self.reset()
        return result

    def edge(self, timestamp_ns, rising):
        complete = None
        if self.last is not None:
            duration = (timestamp_ns-self.last)//1000
            if duration >= 15000:
                complete = self.finish()
            else:
                if rising == self.level or duration < 80:
                    self.bad = True
                self.pulses.append(duration)
                if len(self.pulses) > 300:
                    self.bad = True
                    self.pulses = []
        # Frames start with an active-low pulse (falling edge).
        if self.last is not None or not rising:
            self.last, self.level = timestamp_ns, rising
        return complete


class Receiver:
    def __init__(self, store, stop, client, base='pironman_oled'):
        self.store, self.stop, self.client, self.base = Path(store), stop, client, base
        self.lock = threading.RLock()
        self.config = dict(enabled=False, keys=[])
        try:
            if self.store.exists():
                data = json.loads(self.store.read_text())
                assert isinstance(data['enabled'], bool) and len(data['keys']) <= 32
                for k in data['keys']:
                    assert len(k['id']) == 12 and all(c in '0123456789abcdef' for c in k['id'])
                    assert isinstance(k['name'], str) and 0 < len(k['name']) <= 32
                    assert 0 < len(k['variants']) <= 6 and all(valid_frame(v) for v in k['variants'])
                self.config = data
        except Exception:
            LOG.exception('IR-Einstellungen ungültig; Empfänger bleibt aus.')
        self.status = dict(ready=False, error='', frames=0, seq=0, last_name='', received_at=None)
        self.last = None
        self.last_time = 0
        self.last_key, self.last_key_time = None, 0

    def publish(self, topic, payload, retain=False):
        client = self.client()
        if client and client.is_connected():
            client.publish(topic, payload, qos=0, retain=retain)

    def availability(self):
        self.publish(self.base+'/ir/status', 'online' if self.status['ready'] else 'offline', True)

    def discover(self):
        with self.lock:
            keys = copy.deepcopy(self.config['keys'])
        device = dict(identifiers=['pironman_oled'], name='Pironman 5 OLED')
        self.publish('homeassistant/event/'+self.base+'_ir/config', json.dumps(dict(
            name='IR-Tastendruck', unique_id=self.base+'_ir', device=device,
            state_topic=self.base+'/ir/event', event_types=['press'],
            availability=[dict(topic=self.base+'/status'), dict(topic=self.base+'/ir/status')],
            availability_mode='all', icon='mdi:remote')), True)
        for k in keys:
            self.publish('homeassistant/device_automation/'+self.base+'/ir_'+k['id']+'/config',
                         json.dumps(dict(automation_type='trigger', device=device,
                             topic=self.base+'/ir/key/'+k['id'], payload='press',
                             type='button_short_press', subtype=k['name'])), True)
        self.availability()

    def persist(self):
        self.store.parent.mkdir(parents=True, exist_ok=True)
        p = self.store.with_suffix('.tmp')
        p.write_text(json.dumps(self.config, ensure_ascii=False, indent=2))
        p.replace(self.store)

    def state(self):
        with self.lock:
            return dict(**self.status, enabled=self.config['enabled'],
                        keys=[dict(id=k['id'], name=k['name'], variants=len(k['variants'])) for k in self.config['keys']],
                        learnable=self.last is not None and time.monotonic()-self.last_time < 30)

    def learn(self, name, seq):
        if not isinstance(name, str) or not 0 < len(name.strip()) <= 32:
            raise ValueError('Einen Tastennamen mit 1 bis 32 Zeichen eingeben.')
        name = name.strip()
        with self.lock:
            if not self.config['enabled'] or self.last is None or time.monotonic()-self.last_time >= 30 or seq != self.status['seq']:
                raise ValueError('Taste kurz drücken, loslassen und das aktuelle Signal speichern.')
            owner = next((k for k in self.config['keys'] if any(matches(self.last, v) for v in k['variants'])), None)
            if owner and owner['name'] != name:
                raise ValueError('Dieses Signal gehört bereits zur Taste '+owner['name']+'.')
            key = next((k for k in self.config['keys'] if k['name'] == name), None)
            if not key:
                if len(self.config['keys']) >= 32:
                    raise ValueError('Maximal 32 Tasten möglich.')
                key = dict(id=secrets.token_hex(6), name=name, variants=[])
                self.config['keys'].append(key)
            if not any(matches(self.last, v) for v in key['variants']):
                if len(key['variants']) >= 6:
                    raise ValueError('Maximal sechs Signalvarianten je Taste möglich.')
                key['variants'].append(self.last.copy())
            self.persist()
        self.discover()

    def received(self, pulses):
        if not valid_frame(pulses):
            return
        now = time.monotonic()
        with self.lock:
            if not self.config['enabled']:
                return
            self.last, self.last_time = pulses.copy(), now
            key = next((k for k in self.config['keys'] if any(matches(pulses, v) for v in k['variants'])), None)
            self.status.update(frames=self.status['frames']+1, seq=self.status['seq']+1,
                               last_name=key['name'] if key else 'Unbekannte Taste',
                               received_at=time.strftime('%Y-%m-%d %H:%M:%S UTC', time.gmtime()))
            if not key:
                return
            repeated = key['id'] == self.last_key and now-self.last_key_time < 0.35
            self.last_key, self.last_key_time = key['id'], now
            if repeated:
                return
            event = dict(event_type='press', key=key['name'], key_id=key['id'])
        self.publish(self.base+'/ir/event', json.dumps(event))
        self.publish(self.base+'/ir/key/'+key['id'], 'press')

    def run(self):
        # Import here so a GPIO dependency failure cannot stop the OLED/web UI.
        while not self.stop.is_set():
            with self.lock:
                enabled = self.config['enabled']
            if not enabled:
                self.stop.wait(0.5)
                continue
            try:
                import gpiod
                from gpiod.line import Direction, Edge, Clock
                with gpiod.Chip('/dev/gpiochip0') as chip:
                    if chip.get_info().label != 'pinctrl-rp1' or chip.get_line_info(13).name != 'GPIO13':
                        raise RuntimeError('GPIO-Chip passt nicht zum Pironman 5; kein Pin wurde belegt.')
                    with chip.request_lines(consumer='pironman-ir', config={13:gpiod.LineSettings(
                            direction=Direction.INPUT, edge_detection=Edge.BOTH, event_clock=Clock.MONOTONIC)},
                            event_buffer_size=1024) as lines:
                        with self.lock:
                            self.status.update(ready=True, error='')
                        self.availability()
                        frames, previous_seq = Frames(), None
                        while not self.stop.is_set() and self.config['enabled']:
                            if lines.wait_edge_events(timedelta(milliseconds=25)):
                                for e in lines.read_edge_events(max_events=64):
                                    if previous_seq is not None and e.line_seqno != previous_seq+1:
                                        frames.reset()
                                        frames.bad = True
                                    previous_seq = e.line_seqno
                                    result = frames.edge(e.timestamp_ns, e.event_type == gpiod.EdgeEvent.Type.RISING_EDGE)
                                    if result:
                                        self.received(result)
                            elif frames.last and time.monotonic_ns()-frames.last >= 15000000:
                                result = frames.finish()
                                if result:
                                    self.received(result)
            except Exception as error:
                with self.lock:
                    self.status['error'] = str(error)[:200]
                LOG.warning('IR-Empfang: %s', error)
                self.stop.wait(5)
            finally:
                with self.lock:
                    self.status['ready'] = False
                self.availability()

    def routes(self, app):
        @app.get('/api/ir')
        def ir_state():
            return jsonify(self.state())

        @app.post('/api/ir')
        def ir_enable():
            data = request.get_json(silent=True)
            if not isinstance(data, dict) or not isinstance(data.get('enabled'), bool):
                return jsonify(error='Empfangsstatus muss ein Wahrheitswert sein.'), 400
            with self.lock:
                self.config['enabled'] = data['enabled']
                self.last = None
                self.persist()
            return jsonify(self.state())

        @app.post('/api/ir/learn')
        def ir_learn():
            try:
                data = request.get_json(silent=True) or {}
                self.learn(data.get('name'), data.get('seq'))
                return jsonify(self.state())
            except (ValueError, AttributeError) as error:
                return jsonify(error=str(error)), 400
