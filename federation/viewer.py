"""Read-only, loopback-only room viewer. No external web dependencies."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files
import json
from pathlib import Path
from urllib.parse import urlsplit, unquote
import webbrowser

def _has_room_ledger(bus):
    return (bus.room / 'messages.jsonl').is_file()


def _empty_state():
    return {
        'room_id': 'canal-unico',
        'room_absent': True,
        'epic_intent': 'Canal Único Inter-Harness · Monitorando 00 - Inbox/ e spool local',
        'status': 'IDLE',
        'turn_count': 0,
        'max_turns': 0,
        'active_target': None,
        'updated_at': None,
        'lock': None,
    }


def _empty_usage():
    from .usage import PROVIDERS
    return {
        'providers': [
            {
                'provider': manager,
                'name': name,
                'latest': None,
                'samples': [],
                'latest_attempt': None,
                'read_errors': 0,
                'quota': None,
                'quota_status': 'not_connected',
                'docs_url': docs,
            }
            for manager, (name, docs) in PROVIDERS.items()
        ],
        'scope': 'room_artifacts',
        'quota_note': 'Cotas da conta não estão conectadas. Ausência de dados não significa uso zero.',
    }


def room_events(bus):
    if not _has_room_ledger(bus):
        return []
    events = bus.events()
    turns = {}
    for event in events:
        msg = event['message']
        if not msg:
            continue
        item = dict(msg)
        old = turns.get(msg['turn_id'], {})
        item['history'] = old.get('history', []) + [{'timestamp': event['timestamp'], 'status': msg['status']}]
        item['children_ids'] = []
        item['is_current'] = msg['turn_id'] == events[-1]['room_state'].get('current_turn_id')
        item['jev_routing_meta'] = msg.get('jev_routing_meta', event['room_state'].get('jev_routing_meta', {}))
        item['verification_output'] = event['room_state'].get('verification_output', '')
        item['artifact_files'] = {k: (msg['turn_id'] + suffix) for k, suffix in [('envelope', '.envelope.txt'), ('raw', '.response.json'), ('stderr', '.stderr.txt')] if (bus.room / 'artifacts' / (msg['turn_id'] + suffix)).is_file()}
        turns[msg['turn_id']] = item
    for item in turns.values():
        parent = turns.get(item.get('parent_turn_id'))
        if parent:
            parent['children_ids'].append(item['turn_id'])
    return list(turns.values())

class WarRoomServer(ThreadingHTTPServer):
    daemon_threads = True
    def __init__(self, bus, port=4242):
        self.bus = bus
        super().__init__(('127.0.0.1', port), RoomHandler)

class RoomHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def respond(self, status, data, content_type='application/json; charset=utf-8'):
        body = data if isinstance(data, bytes) else json.dumps(data, ensure_ascii=False).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('Content-Security-Policy', "default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        # Reject DNS rebinding and cross-origin browser reads, including localhost aliases on wrong ports.
        port = self.server.server_port
        if self.headers.get('Host') not in (f'127.0.0.1:{port}', f'localhost:{port}'):
            return self.respond(403, {'error': 'Invalid host'})
        if self.headers.get('Origin') not in (None, f'http://127.0.0.1:{port}', f'http://localhost:{port}'):
            return self.respond(403, {'error': 'Invalid origin'})
        path = unquote(urlsplit(self.path).path)
        bus = self.server.bus
        try:
            if path == '/favicon.ico':
                return self.respond(204, b'', 'image/x-icon')
            if path in ('/', '/app.js', '/style.css'):
                name, mime = {'/': ('index.html', 'text/html'), '/app.js': ('app.js', 'text/javascript'), '/style.css': ('style.css', 'text/css')}[path]
                return self.respond(200, files('federation').joinpath('web', name).read_bytes(), mime + '; charset=utf-8')
            if path == '/api/state':
                if not _has_room_ledger(bus):
                    return self.respond(200, _empty_state())
                state, _ = bus.load()
                lock = bus.room / 'sessions.lock'
                state['lock'] = json.loads(lock.read_text(encoding='utf-8')) if lock.exists() else None
                return self.respond(200, state)
            if path == '/api/events':
                return self.respond(200, room_events(bus))
            if path == '/api/usage':
                if not _has_room_ledger(bus):
                    return self.respond(200, _empty_usage())
                from .usage import room_usage
                return self.respond(200, room_usage(bus))
            if path == '/api/bridge':
                from bridge.storage import list_bridge_activity
                return self.respond(200, list_bridge_activity())
            if path.startswith('/api/handoffs/'):
                from bridge.storage import resolve_handoff_file
                relative = path.removeprefix('/api/handoffs/')
                p = resolve_handoff_file(relative)
                if p is None:
                    return self.respond(404, {'error': 'Handoff not found'})
                if p.stat().st_size > 2 * 1024 * 1024:
                    return self.respond(413, {'error': 'Handoff too large for viewer'})
                return self.respond(200, p.read_text(encoding='utf-8', errors='replace').encode('utf-8'), 'text/plain; charset=utf-8')
            if path.startswith('/api/artifacts/'):
                relative = path.removeprefix('/api/artifacts/')
                p = (bus.room / 'artifacts' / relative).resolve()
                if not p.is_relative_to((bus.room / 'artifacts').resolve()) or not p.is_file():
                    return self.respond(404, {'error': 'Artifact not found'})
                if p.stat().st_size > 8 * 1024 * 1024:
                    return self.respond(413, {'error': 'Artifact too large for viewer'})
                return self.respond(200, p.read_text(encoding='utf-8').encode('utf-8'), 'text/plain; charset=utf-8')
            return self.respond(404, {'error': 'Not found'})
        except (ValueError, OSError, KeyError) as error:
            return self.respond(409, {'error': 'Room is unavailable or inconsistent: ' + str(error)})

def serve(bus, port=4242, no_browser=False):
    with WarRoomServer(bus, port) as server:
        url = f'http://127.0.0.1:{server.server_port}'
        print('Federation War Room: ' + url + ' (Ctrl+C to stop)', flush=True)
        if not no_browser:
            webbrowser.open_new_tab(url)
        try:
            server.serve_forever(poll_interval=.25)
        except KeyboardInterrupt:
            pass
