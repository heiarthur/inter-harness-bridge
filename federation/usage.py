"""Observed CLI telemetry. Never infer subscription quotas or sum resumed-session snapshots."""
import json
import math
from pathlib import Path

PROVIDERS = {
    'gemini_manager': ('Antigravity', 'https://antigravity.google/docs/cli/commands/usage'),
    'claude_manager': ('Claude Code', 'https://code.claude.com/docs/en/agent-sdk/cost-tracking'),
    'codex_manager': ('Codex', 'https://developers.openai.com/codex/pricing'),
}

def integer(value):
    return value if type(value) is int and value >= 0 else None

def parse_usage(text, provider):
    try:
        rows = [json.loads(text)]
    except ValueError:
        rows = []
        for line in text.splitlines():
            try:
                rows.append(json.loads(line))
            except ValueError:
                continue
    rows = [r for r in rows if isinstance(r, dict)]
    if provider == 'codex_manager':
        rows = [r for r in rows if r.get('type') == 'turn.completed']
    elif provider == 'claude_manager':
        rows = [r for r in rows if r.get('type') == 'result' or ('usage' in r and 'session_id' in r)]
    else:
        # Antigravity's current adapter has no documented token accounting contract.
        return None
    if not rows or not isinstance(rows[-1].get('usage'), dict):
        return None
    r, usage = rows[-1], rows[-1]['usage']
    inp, out = integer(usage.get('input_tokens')), integer(usage.get('output_tokens'))
    if inp is None or out is None:
        return None
    cached = integer(usage.get('cached_input_tokens' if provider == 'codex_manager' else 'cache_read_input_tokens'))
    created = integer(usage.get('cache_write_input_tokens' if provider == 'codex_manager' else 'cache_creation_input_tokens'))
    total_input = inp if provider == 'codex_manager' else (inp + cached + created if cached is not None and created is not None else None)
    cost = r.get('total_cost_usd') if provider == 'claude_manager' else None
    if type(cost) not in (int, float) or not math.isfinite(cost) or cost < 0:
        cost = None
    return dict(input_tokens=inp, output_tokens=out, cached_input_tokens=cached,
                cache_creation_input_tokens=created, total_input_tokens=total_input,
                total_tokens=total_input + out if total_input is not None else None,
                estimated_cost_usd=cost, scope='latest_response',
                note='Último retorno do CLI; não é soma da sala nem cota da conta. Retomadas podem incluir contadores acumulados.')

def room_usage(bus):
    turns = {}
    for e in bus.events():
        if e['message']:
            turns[e['message']['turn_id']] = e['message']
    providers = []
    for manager, (name, docs) in PROVIDERS.items():
        observed, samples, latest_attempt, issues = None, [], None, 0
        for turn in turns.values():
            if turn.get('target') != manager:
                continue
            path = bus.room / 'artifacts' / (turn['turn_id'] + '.response.json')
            if not path.is_file():
                continue
            latest_attempt = turn['timestamp']
            try:
                if not path.resolve().is_relative_to((bus.room / 'artifacts').resolve()) or path.stat().st_size > 8 * 1024 * 1024:
                    raise ValueError('Invalid telemetry artifact')
                usage = parse_usage(path.read_text(encoding='utf-8'), manager)
            except (OSError, ValueError):
                usage = None
                issues += 1
            if usage:
                observed = dict(usage, turn_id=turn['turn_id'], timestamp=turn['timestamp'], source=path.name)
                samples.append(observed)
        providers.append(dict(provider=manager, name=name, latest=observed, samples=samples,
                              latest_attempt=latest_attempt, read_errors=issues, quota=None,
                              quota_status='not_connected', docs_url=docs))
    return dict(providers=providers, scope='room_artifacts', quota_note='Cotas da conta não estão conectadas. Ausência de dados não significa uso zero.')
