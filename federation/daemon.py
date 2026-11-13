import copy
import json
from pathlib import Path
import time
import uuid
from .schemas import now, digest, fingerprint
from .state_bus import RoomLock, Locked
from .jev_router import guard, route, evaluate_routing
from .harness_runners import ADAPTERS, git, require_worktree, run_process

def test_hashes(workspace):
    result = {}
    for p in Path(workspace).rglob('*'):
        if not p.is_file() or any(x in p.parts for x in ('.git', '.chat-room', '.venv', '__pycache__')):
            continue
        rel = p.relative_to(workspace)
        if 'tests' in rel.parts or p.name.startswith('test_') or p.name in ('pyproject.toml', 'pytest.ini', 'conftest.py', 'package.json'):
            result[str(rel)] = digest(p.read_bytes())
    return result

def workspace_hash(workspace):
    # Include tracked and untracked deliverables, excluding the bus and Git metadata.
    names = git(workspace, 'ls-files', '-z', '--cached', '--others', '--exclude-standard').split('\0')
    values = {}
    for name in names:
        if not name or name.startswith('.chat-room/'):
            continue
        p = Path(workspace) / name
        values[name] = digest(p.read_bytes()) if p.is_file() else None
    return digest(json.dumps(values, sort_keys=True).encode())

def escalate(bus, state, msg, reason):
    msg['status'] = 'awaiting_human'
    state.update(status='awaiting_human', reason=reason)
    bus.commit(state, msg)
    # Optional local-only alert; no client payloads, no Telegram side effects.
    if state.get('desktop_alerts'):
        from bridge.notify import show_desktop_toast
        show_desktop_toast('Federation Bus', 'A room requires human review. Run fed status.')
    return state

def approve(bus, turn, abort=False):
    with RoomLock(bus.room):
        state, msg = bus.load()
        if not msg or msg['turn_id'] != turn or state['status'] != 'awaiting_human':
            raise ValueError('Only the current awaiting_human turn can be approved/aborted')
        if abort:
            state['status'] = msg['status'] = 'terminated'
        else:
            bus.payload(msg)
            reason = guard(state, msg, bus)
            if reason:
                raise ValueError(reason)
            state['approval'] = fingerprint(msg)
            state['status'] = msg['status'] = 'pending_execution'
        bus.commit(state, msg)
        return state

def step(bus, evaluate=evaluate_routing, adapters=None):
    adapters = adapters or ADAPTERS
    try:
        with RoomLock(bus.room) as lock:
            state, msg = bus.load()
            if not msg or state['status'] not in ('pending_routing', 'pending_execution', 'in_progress'):
                return state
            if lock.stale or state['status'] == 'in_progress':
                failed = copy.deepcopy(msg)
                failed['status'] = 'failed'
                state['status'] = 'failed'
                bus.commit(state, failed)
                return escalate(bus, state, msg, 'Interrupted execution; inspect artifacts before approving retry')
            try:
                reason = guard(state, msg, bus)
            except (ValueError, OSError) as e:
                return escalate(bus, state, msg, str(e))
            if reason:
                return escalate(bus, state, msg, reason)
            try:
                diff = git(bus.workspace, 'diff', '--stat')[:6000]
            except ValueError:
                diff = ''
            if state.get('approval'):
                if state.pop('approval') != fingerprint(msg):
                    return escalate(bus, state, msg, 'Approval contract changed')
                target = msg['target'] if msg['target'] not in ('auto', 'human_review') else 'claude_manager'
                plan, meta = msg['action_class'] != 'write', {'source': 'human_approval'}
            else:
                target, plan, meta = route(state, msg, evaluate, diff)
            plan = plan or msg['phase'] == 'plan' or msg['action_class'] in ('read', 'plan') or msg['signal'] == 'AUDIT_REQUEST'
            state['jev_routing_meta'] = meta
            if target == 'terminate_completed':
                if not state.get('verified') or not state.get('independent_audit'):
                    return escalate(bus, state, msg, 'Completion requires empirical verification and independent audit')
                if workspace_hash(bus.workspace) != state.get('verified_workspace_hash'):
                    return escalate(bus, state, msg, 'Workspace changed after verification')
                state['status'] = msg['status'] = 'terminated'
                msg['signal'] = 'TERMINATE'
                bus.commit(state, msg)
                return state
            if target == 'human_review' or target not in adapters or not state['sessions'][target]['enabled']:
                return escalate(bus, state, msg, 'Router requires human review or unavailable adapter')
            if not plan:
                try:
                    require_worktree(bus.workspace)
                    if not msg['verification']['argv']:
                        raise ValueError('Write requires a human-supplied verification command')
                except ValueError as e:
                    return escalate(bus, state, msg, str(e))
            if msg['signal'] == 'AUDIT_REQUEST' and target == state.get('last_executor'):
                return escalate(bus, state, msg, 'Auditor must differ from implementer')
            msg['target'] = target
            msg['phase'] = 'plan' if plan else 'write'
            state['last_planner' if plan else 'last_executor'] = target
            msg['jev_routing_meta'] = meta
            state.update(status='in_progress', active_target=target, turn_count=state['turn_count'] + 1)
            msg['status'] = 'in_progress'
            bus.commit(state, msg)  # crash after this point never silently replays the task
            session = state['sessions'][target]
            before = test_hashes(bus.workspace) if not plan else {}
            try:
                response, session_id = adapters[target]().run(session, msg, bus.payload(msg), plan, bus.workspace)
                if session_id:
                    uuid.UUID(session_id)
                    session['session_uuid'] = session_id
                elif not session['last_active'] and target in ('gemini_manager', 'codex_manager'):
                    raise ValueError('Harness did not return a persistent session ID')
                session['last_active'] = now()
                report = response['report']
                retry = response['signal'] == 'RETRY_DELTA'
                if not plan:
                    state['last_executor'] = target
                    state['verified'] = False
                    state['independent_audit'] = False
                    after = test_hashes(bus.workspace)
                    if any(after.get(p) != h for p, h in before.items()):
                        return escalate(bus, state, msg, 'Existing tests/configuration changed; manual integrity review required')
                    verification = run_process(msg['verification']['argv'], bus.workspace, timeout=300)
                    state['verification_output'] = (verification.stdout + '\n' + verification.stderr)[-6000:]
                    msg['verification']['last_exit_code'] = verification.returncode
                    msg['verification']['test_integrity_verified'] = True
                    state['verified'] = verification.returncode == msg['verification']['expected_exit_code'] and not retry
                    # Verification itself must not remove or weaken the existing tests either.
                    if any(test_hashes(bus.workspace).get(p) != h for p, h in before.items()):
                        return escalate(bus, state, msg, 'Verification modified existing tests/configuration')
                    state['verified_workspace_hash'] = workspace_hash(bus.workspace)
                    retry = not state['verified']
                    report += '\n\nVerification:\n' + state['verification_output']
                elif msg['signal'] == 'AUDIT_REQUEST' and target != state.get('last_executor') and not retry:
                    state['independent_audit'] = state.get('verified', False) and workspace_hash(bus.workspace) == state.get('verified_workspace_hash')
                intent = response['intent'][:2000]
            except Exception as e:
                retry, intent = True, 'Execution failed; inspect report'
                report = type(e).__name__ + ': ' + str(e)[:2000]
            turn = str(uuid.uuid4())
            if retry:
                state['independent_audit'] = False
            p = bus.room / 'artifacts' / (turn + '.md')
            p.write_text(report, encoding='utf-8')
            completed = copy.deepcopy(msg)
            completed['status'] = 'failed' if retry else 'completed'
            state['status'] = completed['status']
            bus.commit(state, completed)
            state['previous_summary'] = msg['intent'][:2000]
            child = copy.deepcopy(msg)
            child.update(turn_id=turn, parent_turn_id=msg['turn_id'], timestamp=now(), sender=target, target='auto',
                         status='pending_routing', signal='RETRY_DELTA' if retry else 'AUDIT_REQUEST',
                         intent=intent, depth=msg['depth'] + 1 if retry else msg['depth'],
                         payload_ref=str(p.relative_to(bus.workspace)), payload_sha256=digest(p.read_bytes()))
            child.update(report_ref=child['payload_ref'], report_sha256=child['payload_sha256'],
                         phase=msg['phase'] if retry else 'plan', retry_target=target if retry else None)
            for field in ('envelope_ref', 'response_ref'):
                child.pop(field, None)
            state.update(status='pending_routing', current_turn_id=turn)
            bus.commit(state, child)
            return state
    except Locked:
        return {'status': 'LOCKED'}

def daemon(bus, interval=180):
    if interval < 2:
        raise ValueError('interval must be >= 2 seconds')
    previous, last = None, 0
    while True:
        stamp = (bus.room / 'messages.jsonl').stat().st_mtime_ns
        if stamp != previous or time.monotonic() - last >= interval:
            step(bus)
            previous, last = stamp, time.monotonic()
        time.sleep(2)
