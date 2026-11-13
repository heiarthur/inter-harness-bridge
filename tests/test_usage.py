import json
from types import SimpleNamespace

import pytest

from federation.usage import parse_usage, room_usage


def test_usage_endpoint(tmp_path):
    import threading
    import urllib.request
    from federation.state_bus import StateBus
    from federation.viewer import WarRoomServer
    bus = StateBus(tmp_path)
    bus.init('Usage endpoint')
    with WarRoomServer(bus, port=0) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with urllib.request.urlopen(f'http://127.0.0.1:{server.server_port}/api/usage') as response:
                result = json.load(response)
            assert len(result['providers']) == 3
            assert all(p['latest'] is None and p['quota'] is None for p in result['providers'])
        finally:
            server.shutdown()
            thread.join()


def codex(inp=100, out=10):
    return json.dumps({'type': 'turn.completed', 'usage': {
        'input_tokens': inp, 'output_tokens': out, 'cached_input_tokens': 80}})


def test_codex_cache_is_subset_and_last_snapshot_wins():
    usage = parse_usage('CLI banner\n' + codex() + '\n' + codex(200, 20), 'codex_manager')
    assert usage['total_tokens'] == 220
    assert usage['cached_input_tokens'] == 80
    assert usage['estimated_cost_usd'] is None


def test_claude_separate_cache_and_estimated_cost():
    record = {'type': 'result', 'total_cost_usd': .12, 'usage': {
        'input_tokens': 20, 'output_tokens': 10,
        'cache_read_input_tokens': 100, 'cache_creation_input_tokens': 30}}
    usage = parse_usage(json.dumps(record), 'claude_manager')
    assert usage['total_tokens'] == 160
    assert usage['estimated_cost_usd'] == .12
    del record['usage']['cache_read_input_tokens']
    assert parse_usage(json.dumps(record), 'claude_manager')['total_tokens'] is None


@pytest.mark.parametrize('value', [True, -1, '100', None])
def test_invalid_counts_are_not_zero(value):
    assert parse_usage(codex(value), 'codex_manager') is None


def test_unsupported_and_empty_telemetry():
    assert parse_usage('{}', 'codex_manager') is None
    assert parse_usage(codex(), 'gemini_manager') is None
    assert parse_usage(codex(0, 0), 'codex_manager')['total_tokens'] == 0


def test_room_targets_deduplicates_and_never_sums(tmp_path):
    artifacts = tmp_path / 'artifacts'
    artifacts.mkdir()
    messages = [dict(turn_id=str(i), sender='human', target='codex_manager', timestamp=str(i)) for i in range(2)]
    for i in range(2):
        (artifacts / f'{i}.response.json').write_text(codex(100 * (i + 1)))
    events = [{'message': m} for m in [messages[0], messages[0], messages[1]]]
    bus = SimpleNamespace(room=tmp_path, events=lambda: events)
    providers = room_usage(bus)['providers']
    usage = next(p for p in providers if p['provider'] == 'codex_manager')
    assert usage['latest']['total_tokens'] == 210
    assert len(usage['samples']) == 2
    assert usage['quota'] is None
    assert providers[0]['latest'] is None
    (artifacts / '1.response.json').write_text('incomplete output')
    assert room_usage(bus)['providers'][2]['latest']['total_tokens'] == 110
