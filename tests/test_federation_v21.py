import copy
import json
import os
from pathlib import Path
import threading
import urllib.request
import urllib.error
from unittest.mock import patch
import pytest
from federation.state_bus import StateBus, owner_alive, process_creation_time
from federation.schemas import VERSION
from federation.daemon import step
from federation.jev_router import route
from federation.harness_runners import CodexAdapter, AntigravityAdapter, envelope, resolve_binary, run_process
from federation.viewer import WarRoomServer, room_events
from test_federation import Fake, ADAPTERS, verdict

@pytest.fixture
def bus(tmp_path):
    b = StateBus(tmp_path)
    b.init('Operação · revisão de código')
    b.post('Requisitos originais: manter acentuação', target='gemini_manager')
    return b

def test_provenance_across_retry_and_audit(bus):
    _, root = bus.load()
    class FailOnce(Fake):
        def run(self, *args):
            raise TimeoutError('retry fixture')
    step(bus, adapters={'gemini_manager': FailOnce})
    state, retry = bus.load()
    assert retry['retry_target'] == 'gemini_manager'
    assert retry['phase'] == 'plan'
    assert state['last_planner'] == 'gemini_manager'
    with patch.dict(os.environ, {'JEV_API_KEY': ''}):
        assert route(state, retry)[:2] == ('gemini_manager', True)
        step(bus, adapters=ADAPTERS)
    _, audit = bus.load()
    for msg in (retry, audit):
        assert all(msg[k] == root[k] for k in ('root_turn_id','task_ref','task_sha256'))
        assert msg['report_ref'].startswith('.chat-room')
        assert msg['report_ref'] != msg['task_ref']
        bus.payload(msg)
    prompt = envelope(audit, bus.payload(audit), True)
    assert 'Requisitos originais' in prompt and 'Evidence' in prompt

def test_root_mutation_blocked_for_descendant(bus):
    step(bus, adapters=ADAPTERS)
    _, msg = bus.load()
    (bus.workspace / msg['task_ref']).write_text('mutated')
    assert 'integrity' in step(bus)['reason']

def test_provenance_cannot_be_reassigned(bus):
    state, msg = bus.load()
    msg['task_ref'] = '.chat-room/tasks/replacement.md'
    with pytest.raises(ValueError, match='Immutable'):
        bus.commit(state, msg)

def test_legacy_migration_is_read_only(bus):
    step(bus, adapters=ADAPTERS)
    ledger = bus.room / 'messages.jsonl'
    events = [json.loads(l) for l in ledger.read_text(encoding='utf-8').splitlines()]
    for e in events:
        e['room_state']['schema_version'] = 'federation-bus/2.0'
        m=e['message']
        if m:
            m['schema']='federation-bus/2.0'
            for key in ('root_turn_id','task_ref','task_sha256','report_ref','report_sha256','phase','retry_target'):
                m.pop(key,None)
    ledger.write_text('\n'.join(json.dumps(e) for e in events)+'\n',encoding='utf-8')
    before=ledger.read_bytes()
    state,msg=bus.load()
    assert state['schema_version']==VERSION
    assert msg['root_turn_id'] != msg['turn_id']
    assert before==ledger.read_bytes()
    bus.payload(msg)

def test_transaction_mismatch_rejected(bus):
    state,msg=bus.load()
    state['current_turn_id']='wrong'
    with pytest.raises(ValueError,match='transaction'):
        bus.commit(state,msg)

def test_unknown_legacy_parent_fails_closed(bus):
    p=bus.room/'messages.jsonl'
    rows=[json.loads(x) for x in p.read_text(encoding='utf-8').splitlines()]
    rows[-1]['message']['parent_turn_id']='missing'
    p.write_text('\n'.join(json.dumps(r) for r in rows)+'\n',encoding='utf-8')
    with pytest.raises(ValueError,match='parent'):
        bus.load()

def test_recycled_pid_and_unknown_access():
    m={'locked_by_pid':42,'creation_time':'original'}
    with patch('federation.state_bus._is_pid_alive',return_value=True):
        with patch('federation.state_bus.process_creation_time',return_value='reused'):
            assert not owner_alive(m)
        with patch('federation.state_bus.process_creation_time',return_value=None):
            assert owner_alive(m)
    if os.name=='nt':
        assert process_creation_time(os.getpid())

def test_codex_preamble_and_noncontract_messages():
    raw='Starting engine…\n'+json.dumps({'type':'item.completed','item':{'type':'agent_message','text':'I am reading the task.'}})+'\n'+json.dumps({'type':'item.completed','item':{'type':'agent_message','text':json.dumps({'signal':'AUDIT_REQUEST','intent':'done','report':'ok'})}})
    assert CodexAdapter().decode(raw)[0]['signal']=='AUDIT_REQUEST'
    with pytest.raises(ValueError,match='Missing'):
        CodexAdapter().decode('No contract\n')

def test_binary_override_and_missing(tmp_path):
    p=tmp_path/'custom.exe'; p.write_bytes(b'test')
    with patch.dict(os.environ,{'FED_AGY_BIN':str(p)}):
        assert resolve_binary('agy.exe')==str(p.resolve())
    with patch.dict(os.environ,{'FED_AGY_BIN':str(p)+'missing'}):
        with pytest.raises(ValueError):resolve_binary('agy.exe')

def test_utf8_process_environment(tmp_path):
    import sys
    r=run_process([sys.executable,'-c','import os; print(os.environ["PYTHONUTF8"],os.environ["PYTHONIOENCODING"]);print("ação")'],tmp_path)
    assert '1 utf-8' in r.stdout and 'ação' in r.stdout

def test_envelope_and_raw_are_persisted(bus):
    from subprocess import CompletedProcess
    state,msg=bus.load()
    adapter=AntigravityAdapter()
    response=json.dumps({'session_id':state['sessions']['gemini_manager']['session_uuid'],'result':{'signal':'AUDIT_REQUEST','intent':'ok','report':'ok'}})
    with patch('federation.harness_runners.resolve_binary',return_value='agy.exe'),patch('federation.harness_runners.run_process',return_value=CompletedProcess([],0,response,'')) as process:
        adapter.run(state['sessions']['gemini_manager'],msg,bus.payload(msg),True,bus.workspace)
    prompt=(bus.workspace/msg['envelope_ref']).read_text(encoding='utf-8')
    assert '-p='+prompt in process.call_args.args[0]
    assert (bus.workspace/msg['response_ref']).read_text(encoding='utf-8')==response

@pytest.fixture
def server(bus):
    s=WarRoomServer(bus,0)
    t=threading.Thread(target=s.serve_forever,daemon=True);t.start()
    yield s
    s.shutdown();s.server_close();t.join(timeout=2)
    assert not t.is_alive()

def request(server,path,headers=None):
    return urllib.request.urlopen(urllib.request.Request(f'http://127.0.0.1:{server.server_port}'+path,headers=headers or {}),timeout=3)

def test_viewer_state_events_and_artifacts(server,bus):
    step(bus,adapters=ADAPTERS)
    with request(server,'/api/state') as r:
        assert json.load(r)['epic_intent']=='Operação · revisão de código'
    with request(server,'/api/events') as r:
        events=json.load(r)
    assert len(events)==2 and events[0]['children_ids']==[events[1]['turn_id']]
    assert events[0]['status']=='completed'
    filename=Path(events[1]['report_ref']).name
    with request(server,'/api/artifacts/'+filename) as r:
        assert r.read().decode()=='Evidence'
        assert r.headers['Content-Type'].startswith('text/plain')
        assert r.headers['X-Content-Type-Options']=='nosniff'

@pytest.mark.parametrize('path',['/api/artifacts/../room_state.json','/api/artifacts/%2e%2e%5croom_state.json','/missing'])
def test_viewer_path_traversal(server,path):
    with pytest.raises(urllib.error.HTTPError) as e:request(server,path)
    assert e.value.code==404

def test_viewer_rebinding_and_cross_origin(server):
    for headers in ({'Host':'evil.example'},{'Origin':'https://evil.example'}):
        with pytest.raises(urllib.error.HTTPError) as e:request(server,'/api/state',headers)
        assert e.value.code==403

def test_viewer_static_files(server):
    for path in ('/','/app.js','/style.css'):
        with request(server,path) as r:
            assert r.status==200
            assert r.headers['Content-Security-Policy']

def test_corrupt_ledger_returns_error(server,bus):
    with (bus.room/'messages.jsonl').open('a') as f:f.write('{partial')
    with pytest.raises(urllib.error.HTTPError) as e:request(server,'/api/events')
    assert e.value.code==409
