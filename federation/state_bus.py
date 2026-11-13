import copy
import json
import os
from pathlib import Path
import subprocess
import uuid
from .schemas import VERSION, MANAGERS, now, digest, validate_turn_message

class Locked(RuntimeError):
    pass

def process_creation_time(pid):
    """PID plus kernel creation time; unknown access never authorizes eviction."""
    if os.name == 'nt':
        import ctypes
        from ctypes import wintypes
        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel.OpenProcess.restype = wintypes.HANDLE
        kernel.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        handle = kernel.OpenProcess(0x1000, False, pid)
        if not handle:
            return None
        try:
            times = [wintypes.FILETIME() for _ in range(4)]
            if kernel.GetProcessTimes(handle, *(ctypes.byref(t) for t in times)):
                return str((times[0].dwHighDateTime << 32) | times[0].dwLowDateTime)
        finally:
            kernel.CloseHandle(handle)
    else:
        try:
            # Linux starttime, field 22; process names may contain spaces.
            return Path(f'/proc/{pid}/stat').read_text().rsplit(')', 1)[1].split()[19]
        except (OSError, IndexError):
            pass
    return None

def owner_alive(meta):
    pid = meta.get('locked_by_pid')
    if not _is_pid_alive(pid):
        return False
    expected = meta.get('creation_time')
    actual = process_creation_time(pid) if type(pid) is int and pid > 0 else None
    return not (expected is not None and actual is not None and expected != actual)

def _is_pid_alive(pid):
    if type(pid) is not int or pid <= 0:
        return True  # malformed owner is never automatically evicted
    if os.name == "nt":
        r = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"], capture_output=True, text=True, timeout=10)
        return r.returncode != 0 or f'"{pid}"' in r.stdout
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True

class RoomLock:
    """Kernel lock serializes stale-lock recovery too. Never evict a live PID on TTL."""
    def __init__(self, directory, harness_name="bus", turn_id=None, ttl=600):
        self.directory = Path(directory)
        self.path = self.directory / "sessions.lock"
        self.meta = dict(locked_by_pid=os.getpid(), active_harness=harness_name, turn_id=turn_id, acquired_at=now(), ttl_seconds=ttl)
        self.meta['creation_time'] = process_creation_time(os.getpid())
        self.stale = None

    def __enter__(self):
        self.directory.mkdir(parents=True, exist_ok=True)
        self.handle = open(self.directory / ".mutex", "a+b")
        if os.fstat(self.handle.fileno()).st_size == 0:
            self.handle.write(b"0"); self.handle.flush()
        self.handle.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(self.handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self.handle.close()
            raise Locked("LOCKED") from None
        try:
            if self.path.exists():
                old = json.loads(self.path.read_text(encoding="utf-8"))
                if owner_alive(old):
                    raise Locked("LOCKED: owner alive; TTL does not revoke authority")
                self.stale = old
                self.path.unlink()
            fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(self.meta, f); f.flush(); os.fsync(f.fileno())
            return self
        except BaseException:
            self.handle.close()
            raise

    def __exit__(self, *args):
        try:
            self.path.unlink(missing_ok=True)
        finally:
            self.handle.close()

class StateBus:
    def __init__(self, workspace):
        self.workspace = Path(workspace).resolve()
        self.room = self.workspace / ".chat-room"

    def init(self, epic, max_turns=12):
        if max_turns < 1:
            raise ValueError("max_turns must be positive")
        with RoomLock(self.room):
            if (self.room / "messages.jsonl").exists():
                raise ValueError("Room already exists")
            for name in ("tasks", "artifacts"):
                (self.room / name).mkdir(exist_ok=True)
            state = dict(schema_version=VERSION, room_id=str(uuid.uuid4()), epic_id=str(uuid.uuid4()), epic_intent=epic,
                         status="IDLE", current_turn_id=None, turn_count=0, max_turns=max_turns,
                         sessions={m: dict(session_uuid=str(uuid.uuid4()), last_active=None, enabled=True,
                                           role="observer" if m == "deepseek_manager" else "active") for m in MANAGERS})
            self.commit(state, None)
            return state

    def events(self):
        # Normalize legacy provenance in memory, never rewrite historical lines.
        lines = (self.room / "messages.jsonl").read_text(encoding="utf-8").splitlines()
        if not lines:
            raise ValueError("Empty ledger")
        events = [json.loads(line) for line in lines]
        known = {}
        for event in events:
            state, msg = event['room_state'], event['message']
            if state.get('schema_version') not in (VERSION, 'federation-bus/2.0'):
                raise ValueError('Unknown state schema')
            if type(state.get('turn_count')) is not int or type(state.get('max_turns')) is not int or not 0 <= state['turn_count'] <= state['max_turns']:
                raise ValueError('Invalid transaction budget')
            state['schema_version'] = VERSION
            if not msg:
                continue
            if state['current_turn_id'] != msg['turn_id'] or state['status'] != msg['status']:
                raise ValueError('State/message transaction mismatch')
            parent = known.get(msg.get('parent_turn_id'))
            if msg.get('schema') == 'federation-bus/2.0':
                if parent:
                    msg.update({k: parent[k] for k in ('root_turn_id', 'task_ref', 'task_sha256')})
                elif msg.get('parent_turn_id') is None and msg.get('sender') == 'human':
                    msg.update(root_turn_id=msg['turn_id'], task_ref=msg['payload_ref'], task_sha256=msg['payload_sha256'])
                else:
                    raise ValueError('Legacy provenance cannot be recovered: missing parent')
                msg.update(schema=VERSION, phase='plan' if msg['action_class'] != 'write' or msg['signal'] == 'AUDIT_REQUEST' else 'write',
                           report_ref=msg['payload_ref'] if parent else None, report_sha256=msg['payload_sha256'] if parent else None)
                if msg['signal'] == 'RETRY_DELTA':
                    msg['retry_target'] = msg['sender']
                    if parent:
                        msg['phase'] = parent['phase']
            validate_turn_message(msg)
            baseline = known.get(msg['turn_id']) or parent
            if baseline and any(msg[k] != baseline[k] for k in ('root_turn_id', 'task_ref', 'task_sha256')):
                raise ValueError('Immutable task provenance changed')
            if msg.get('parent_turn_id') and not parent:
                raise ValueError('Missing causal parent')
            known[msg['turn_id']] = msg
        return events

    def load(self):
        event = self.events()[-1]
        return copy.deepcopy(event['room_state']), copy.deepcopy(event['message'])

    def commit(self, state, message):
        if message:
            validate_turn_message(message)
            if state['current_turn_id'] != message['turn_id'] or state['status'] != message['status']:
                raise ValueError('State/message transaction mismatch')
            ledger = self.room / 'messages.jsonl'
            if ledger.exists():
                known = {e['message']['turn_id']: e['message'] for e in self.events() if e['message']}
                baseline = known.get(message['turn_id']) or known.get(message.get('parent_turn_id'))
                if message.get('parent_turn_id') and message['parent_turn_id'] not in known:
                    raise ValueError('Missing causal parent')
                if baseline and any(message[k] != baseline[k] for k in ('root_turn_id', 'task_ref', 'task_sha256')):
                    raise ValueError('Immutable task provenance changed')
        state['schema_version'] = VERSION
        state["updated_at"] = now()
        event = dict(timestamp=now(), message=message, room_state=state)
        with open(self.room / "messages.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps(event, ensure_ascii=False) + "\n"); f.flush(); os.fsync(f.fileno())
        temp = self.room / "room_state.tmp"
        with open(temp, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False, indent=2); f.flush(); os.fsync(f.fileno())
        os.replace(temp, self.room / "room_state.json")

    def payload(self, msg):
        self.reference(msg['task_ref'], msg['task_sha256'], 'tasks')
        if msg.get('report_ref'):
            self.reference(msg['report_ref'], msg['report_sha256'], 'artifacts')
        return self.reference(msg['payload_ref'], msg['payload_sha256'])

    def reference(self, ref, sha, folder=None):
        p = (self.workspace / ref).resolve()
        allowed = self.room / folder if folder else self.room
        if not p.is_relative_to(allowed.resolve()) or not p.is_file():
            raise ValueError("Payload must be a file inside .chat-room")
        if digest(p.read_bytes()) != sha:
            raise ValueError("Payload integrity mismatch")
        return p

    def post(self, intent, payload=None, target="auto", action="plan", argv=None):
        with RoomLock(self.room):
            state, previous = self.load()
            if state["status"] not in ("IDLE", "terminated", "completed"):
                raise ValueError("Room has an active turn; approve or abort it first")
            turn = str(uuid.uuid4())
            p = self.room / "tasks" / (turn + ".md")
            p.write_bytes(Path(payload).read_bytes() if payload else intent.encode())
            msg = dict(schema=VERSION, timestamp=now(), turn_id=turn, parent_turn_id=None,
                       correlation_id=state["epic_id"], depth=0, signal="RUN_TASK", action_class=action,
                       sender="human", target=target, status="pending_routing", intent=intent,
                       workspace=str(self.workspace), payload_ref=str(p.relative_to(self.workspace)), payload_sha256=digest(p.read_bytes()),
                       verification=dict(argv=argv or [], expected_exit_code=0, last_exit_code=None, test_integrity_verified=None))
            msg.update(root_turn_id=turn, task_ref=msg['payload_ref'], task_sha256=msg['payload_sha256'],
                       report_ref=None, report_sha256=None, phase='write' if action == 'write' else 'plan')
            state.update(status="pending_routing", current_turn_id=turn, verified=False, independent_audit=False)
            state.pop('approval', None)
            state.pop('last_executor', None)
            self.commit(state, msg)
            return msg
