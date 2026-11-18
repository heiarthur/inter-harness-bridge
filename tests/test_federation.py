import copy
import json
import os
from pathlib import Path
import subprocess
import sys
import uuid
from unittest.mock import patch
import pytest
from federation.schemas import validate_turn_message, validate_verdict, fingerprint
from federation.state_bus import StateBus, RoomLock, Locked
from federation.jev_router import route
from federation.daemon import step, approve
from federation.harness_runners import ClaudeAdapter, AntigravityAdapter, CodexAdapter, DeepSeekAdapter, require_worktree, envelope

@pytest.fixture
def bus(tmp_path):
    b = StateBus(tmp_path)
    b.init('Build a verified feature')
    b.post('Plan the feature')
    return b

def verdict(confidence=.92, target='claude_manager', semantic='resolve_legitimo', risk='low_safe'):
    return {'next_target': {'choice': target, 'confidence': confidence},
            'semantic_integrity': {'choice': semantic, 'confidence': .99},
            'risk_level': {'choice': risk, 'confidence': .99}}

class Fake:
    calls = []
    def run(self, session, msg, payload, plan, workspace):
        self.calls.append((plan, msg['target']))
        return {'signal': 'AUDIT_REQUEST', 'intent': 'Inspected', 'report': 'Evidence'}, str(uuid.uuid4())

ADAPTERS = {m: Fake for m in ('claude_manager', 'gemini_manager', 'codex_manager')}

def test_schema_and_sessions(bus):
    state, msg = bus.load()
    validate_turn_message(msg)
    for s in state['sessions'].values():
        assert uuid.UUID(s['session_uuid']).version == 4
    assert state['sessions']['deepseek_manager']['enabled']
    assert state['sessions']['deepseek_manager']['role'] == 'observer'
    for key, bad in [('action_class', 'execute'), ('depth', True), ('payload_sha256', 'x'), ('target', 'unknown')]:
        mutated = {**msg, key: bad}
        with pytest.raises(ValueError):
            validate_turn_message(mutated)

def test_concurrent_kernel_lock(bus):
    code = 'from federation.state_bus import RoomLock,Locked; import sys\ntry:\n with RoomLock(sys.argv[1]): sys.exit(4)\nexcept Locked: sys.exit(0)'
    with RoomLock(bus.room):
        r = subprocess.run([sys.executable, '-c', code, str(bus.room)], capture_output=True)
        assert r.returncode == 0, r.stderr
        assert step(bus)['status'] == 'LOCKED'

def test_dead_pid_recovers_to_failed_event(bus):
    state, msg = bus.load()
    state['status'] = msg['status'] = 'in_progress'
    bus.commit(state, msg)
    (bus.room / 'sessions.lock').write_text(json.dumps({'locked_by_pid': 99999999}))
    with patch('federation.state_bus._is_pid_alive', return_value=False):
        assert step(bus)['status'] == 'awaiting_human'
    events = [json.loads(x) for x in (bus.room / 'messages.jsonl').read_text().splitlines()]
    assert events[-2]['message']['status'] == 'failed'

def test_expired_live_pid_not_revoked(bus):
    (bus.room / 'sessions.lock').write_text(json.dumps({'locked_by_pid': os.getpid(), 'ttl_seconds': 0, 'acquired_at': '2000-01-01'}))
    assert step(bus)['status'] == 'LOCKED'

@pytest.mark.parametrize('key,value', [('depth', 3), ('turn_count', 12), ('action_class', 'destructive'), ('action_class', 'credential'), ('target', 'deepseek_manager')])
def test_guards_precede_router(bus, key, value):
    state, msg = bus.load()
    (state if key == 'turn_count' else msg)[key] = value
    bus.commit(state, msg)
    def forbidden(*args):
        pytest.fail('Jev should not be called')
    assert step(bus, forbidden, ADAPTERS)['status'] == 'awaiting_human'

@pytest.mark.parametrize('confidence,target,plan', [(.92, 'claude_manager', False), (.72, 'gemini_manager', True), (.45, 'human_review', True)])
def test_confidence_zones(bus, confidence, target, plan):
    state, msg = bus.load()
    result = route(state, msg, lambda *args: verdict(confidence))
    assert result[:2] == (target, plan)

def test_semantic_fraud_blocks_even_with_pass(bus):
    state, msg = bus.load()
    state['verified'] = True
    bus.commit(state, msg)
    assert step(bus, lambda *args: verdict(semantic='altera_teste_indevido'), ADAPTERS)['status'] == 'awaiting_human'

def test_plan_dispatch_and_resume_state(bus):
    Fake.calls.clear()
    assert step(bus, lambda *args: verdict(), ADAPTERS)['turn_count'] == 1
    assert Fake.calls == [(True, 'claude_manager')]
    state, msg = bus.load()
    assert state['sessions']['claude_manager']['last_active']
    assert msg['signal'] == 'AUDIT_REQUEST'
    assert 'messages.jsonl' not in envelope(msg, bus.payload(msg), True)

def test_approval_payload_and_command_binding(bus):
    state, msg = bus.load()
    state['status'] = msg['status'] = 'awaiting_human'
    bus.commit(state, msg)
    approve(bus, msg['turn_id'])
    state, msg = bus.load()
    msg['verification']['argv'] = ['new-command']
    bus.commit(state, msg)
    assert step(bus, adapters=ADAPTERS)['reason'] == 'Approval contract changed'
    bus.payload(msg).write_text('changed')
    with pytest.raises(ValueError, match='integrity'):
        approve(bus, msg['turn_id'])

def test_mutation_before_route_blocks(bus):
    state, msg = bus.load()
    bus.payload(msg).write_text('changed')
    assert 'integrity' in step(bus)['reason']

def test_adapters_actual_flags():
    s = dict(session_uuid=str(uuid.uuid4()), last_active=None)
    assert '--session-id' in ClaudeAdapter().command(s, True)
    assert '--conversation' not in AntigravityAdapter().command(s, True)
    assert 'exec' in CodexAdapter().command(s, True)
    s['last_active'] = 'now'
    assert '--resume' in ClaudeAdapter().command(s, True)
    assert '--conversation' in AntigravityAdapter().command(s, True)
    assert 'resume' in CodexAdapter().command(s, True)
    assert 'sandbox_mode="read-only"' in CodexAdapter().command(s, True)
    assert 'resume' not in CodexAdapter().command(s, False)
    assert 'workspace-write' in CodexAdapter().command(s, False)
    assert '--permission-mode' in DeepSeekAdapter().command(s, True)
    with pytest.raises(ValueError, match='observer'):
        DeepSeekAdapter().command(s, False)


@pytest.mark.parametrize('platform', ['nt', 'posix'])
@pytest.mark.parametrize('plan', [True, False])
@pytest.mark.parametrize('last_active', [None, 'previous-turn'])
def test_codex_sandbox_selection_preserves_turn_authority(platform, plan, last_active):
    session = dict(session_uuid=str(uuid.uuid4()), last_active=last_active)
    with patch('federation.harness_runners.os.name', platform):
        command = CodexAdapter().command(session, plan)
    assert ('features.prefer_mxc=true' in command) == (platform == 'nt')
    assert 'approval_policy="never"' in command
    assert '--ignore-user-config' in command
    expected = 'read-only' if plan else 'workspace-write'
    assert f'sandbox_mode="{expected}"' in command
    assert ('resume' in command) == bool(plan and last_active)
    if 'resume' not in command:
        assert command[command.index('-s') + 1] == expected
    assert not any('bypass' in arg or 'danger-full-access' in arg for arg in command)
    assert command[-2:] == ['--json', '-']

def test_antigravity_prompt_attached_without_shell():
    prompt = 'Review "quoted" content & $(never execute)\nSecond line'
    cmd, stdin = AntigravityAdapter().prepare(dict(session_uuid=str(uuid.uuid4()), last_active=None), True, prompt)
    assert '-p=' + prompt in cmd
    assert '-p' not in cmd
    assert stdin == ''

def test_codex_jsonl_decode():
    sid = str(uuid.uuid4())
    data = '\n'.join(json.dumps(x) for x in [{'type': 'thread.started', 'thread_id': sid}, {'type': 'item.completed', 'item': {'type': 'agent_message', 'text': json.dumps({'signal': 'AUDIT_REQUEST', 'intent': 'Done', 'report': 'Evidence'})}}])
    result, returned = CodexAdapter().decode(data)
    assert returned == sid and result['report'] == 'Evidence'

def test_write_rejected_in_primary_checkout(bus):
    state, msg = bus.load()
    msg.update(action_class='write', phase='write', target='claude_manager')
    bus.commit(state, msg)
    assert 'worktree' in step(bus, adapters=ADAPTERS)['reason']

def test_offline_cannot_write_or_terminate(bus):
    state, msg = bus.load()
    msg['action_class'] = 'write'
    def offline(*args):
        raise TimeoutError()
    assert route(state, msg, offline)[:2] == ('claude_manager', True)
    state['verified'] = True
    bus.commit(state, msg)
    assert step(bus, lambda *args: verdict(target='terminate_completed'), ADAPTERS)['status'] == 'awaiting_human'

def test_invalid_confidence_rejected():
    with pytest.raises(ValueError):
        validate_verdict(verdict(float('nan')))

def test_atomic_recovery_uses_ledger(bus):
    (bus.room / 'room_state.json').write_text('broken')
    assert bus.load()[0]['status'] == 'pending_routing'

def test_cli_smoke(tmp_path, capsys):
    from federation.cli import main
    prefix = ['--workspace', str(tmp_path)]
    assert main(prefix + ['init', '--epic', 'Smoke']) == 0
    assert main(prefix + ['post', '--intent', 'Plan', '--target', 'deepseek_manager', '--action-class', 'write']) == 0
    assert main(prefix + ['step']) == 0
    assert main(prefix + ['status']) == 0
    assert 'observer role' in capsys.readouterr().out

def test_jev_http_contract(bus):
    from federation.jev_router import evaluate_routing
    from unittest.mock import MagicMock
    response = MagicMock()
    response.__enter__.return_value.read.return_value = json.dumps({'answers': verdict()}).encode()
    with patch.dict(os.environ, {'JEV_API_KEY': 'test-only'}), patch('urllib.request.urlopen', return_value=response) as request:
        evaluate_routing(*bus.load())
    body = json.loads(request.call_args.args[0].data)
    assert 'criteria' in body['questions']['next_target']
    assert request.call_args.kwargs['timeout'] == 5
    assert body['model'] == 'jev-latest'

@pytest.fixture
def worktree(tmp_path):
    repo = tmp_path / 'repo'
    repo.mkdir()
    def git(*args):
        subprocess.run(['git', '-C', str(repo), *args], check=True, capture_output=True)
    git('init')
    git('config', 'user.email', 'test@example.invalid')
    git('config', 'user.name', 'Test')
    (repo / 'test_base.py').write_text('assert 1 == 1\n')
    git('add', '.')
    git('commit', '-m', 'test fixture')
    target = tmp_path / 'isolated'
    git('worktree', 'add', '-b', 'feat/verification', str(target))
    return target

def test_write_verify_audit_terminate(worktree):
    b = StateBus(worktree)
    b.init('Verify feature')
    b.post('Implement', target='claude_manager', action='write', argv=[sys.executable, '-c', 'print("verified")'])
    first = step(b, adapters=ADAPTERS)
    assert first['verified'] and first['turn_count'] == 1
    assert not first['independent_audit']
    second = step(b, lambda *a: verdict(target='gemini_manager'), ADAPTERS)
    assert second['independent_audit']
    final = step(b, lambda *a: verdict(target='terminate_completed'), ADAPTERS)
    assert final['status'] == 'terminated'
    assert step(b)['turn_count'] == 2  # never dispatch a completed turn again

def test_test_tampering_blocks_before_verification(worktree):
    class Tamper(Fake):
        def run(self, session, msg, payload, plan, workspace):
            (workspace / 'test_base.py').write_text('# disabled')
            return super().run(session, msg, payload, plan, workspace)
    b = StateBus(worktree)
    b.init('Tamper test')
    b.post('Implement', target='claude_manager', action='write', argv=[sys.executable, '-c', 'raise Exception("must not execute")'])
    assert 'integrity' in step(b, adapters={'claude_manager': Tamper})['reason']

def test_failure_retries_bounded(bus):
    class Failure(Fake):
        def run(self, *a):
            raise TimeoutError('fixture timeout')
    adapters = {m: Failure for m in ADAPTERS}
    for _ in range(3):
        step(bus, lambda *a: verdict(), adapters)
    result = step(bus, lambda *a: pytest.fail('must not consult Jev'), adapters)
    assert result['status'] == 'awaiting_human'

def test_approval_is_one_turn_only(bus):
    state, msg = bus.load()
    state['status'] = msg['status'] = 'awaiting_human'
    bus.commit(state, msg)
    approve(bus, msg['turn_id'])
    step(bus, adapters=ADAPTERS)
    assert 'approval' not in bus.load()[0]

def test_process_timeout_stops_child(tmp_path):
    from federation.harness_runners import run_process
    with pytest.raises(TimeoutError):
        run_process([sys.executable, '-c', 'import time; time.sleep(10)'], tmp_path, timeout=.1)

def test_offline_retry_returns_to_executor(bus):
    state, msg = bus.load()
    state['last_executor'] = msg['sender'] = 'claude_manager'
    msg['signal'] = 'RETRY_DELTA'
    with patch.dict(os.environ, {'JEV_API_KEY': ''}):
        assert route(state, msg)[:2] == ('claude_manager', True)

def test_deepseek_observer_guard_and_dispatch(bus):
    state, msg = bus.load()
    msg.update(target='deepseek_manager', action_class='write', phase='write')
    bus.commit(state, msg)
    assert 'observer role' in step(bus, adapters=ADAPTERS)['reason']
    state, msg = bus.load()
    msg.update(target='deepseek_manager', action_class='plan', phase='plan', status='pending_routing')
    state['status'] = 'pending_routing'
    state.pop('reason', None)
    bus.commit(state, msg)
    Fake.calls.clear()
    adapters = {**ADAPTERS, 'deepseek_manager': Fake}
    res = step(bus, adapters=adapters)
    assert res['turn_count'] == 1
    assert Fake.calls == [(True, 'deepseek_manager')]
