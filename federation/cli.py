import argparse
import json
import shlex
import os
from .state_bus import StateBus, RoomLock
from .daemon import step, daemon, approve

def main(argv=None):
    parser = argparse.ArgumentParser(prog='fed')
    parser.add_argument('--workspace', default='.')
    sub = parser.add_subparsers(dest='command', required=True)
    init = sub.add_parser('init')
    init.add_argument('--epic', required=True)
    init.add_argument('--max-turns', type=int, default=12)
    post = sub.add_parser('post')
    post.add_argument('--sender', choices=['human'], default='human')
    post.add_argument('--intent', required=True)
    post.add_argument('--payload')
    post.add_argument('--target', default='auto')
    post.add_argument('--action-class', choices=['read', 'plan', 'write', 'credential', 'destructive'], default='plan')
    commands = post.add_mutually_exclusive_group()
    commands.add_argument('--verify-cmd')
    commands.add_argument('--verify-argv', help='JSON argv array; preferred on Windows')
    sub.add_parser('step')
    sub.add_parser('status')
    sub.add_parser('unlock')
    view = sub.add_parser('view', aliases=['ui'])
    view.add_argument('--port', type=int, default=4242)
    view.add_argument('--no-browser', action='store_true')
    poll = sub.add_parser('daemon')
    poll.add_argument('--interval', type=int, default=180)
    for name in ('approve', 'abort'):
        p = sub.add_parser(name)
        p.add_argument('--turn', required=True)
    args = parser.parse_args(argv)
    bus = StateBus(args.workspace)
    try:
        if args.command in ('view', 'ui'):
            from .viewer import serve
            serve(bus, args.port, args.no_browser)
            return 0
        elif args.command == 'init':
            result = bus.init(args.epic, args.max_turns)
        elif args.command == 'post':
            verify = json.loads(args.verify_argv) if args.verify_argv else shlex.split(args.verify_cmd, posix=os.name != 'nt') if args.verify_cmd else []
            if args.verify_cmd and os.name == 'nt':
                verify = [x[1:-1] if len(x) >= 2 and x[0] == x[-1] == '"' else x for x in verify]
            result = bus.post(args.intent, args.payload, args.target, args.action_class, verify)
        elif args.command == 'step':
            result = step(bus)
        elif args.command == 'daemon':
            daemon(bus, args.interval)
            return 0
        elif args.command in ('approve', 'abort'):
            result = approve(bus, args.turn, args.command == 'abort')
        elif args.command == 'unlock':
            # Kernel exclusion and live-PID check cannot be overridden by this command.
            with RoomLock(bus.room):
                state, msg = bus.load()
                if state['status'] == 'in_progress':
                    from .daemon import escalate
                    msg['status'] = state['status'] = 'failed'
                    bus.commit(state, msg)
                    escalate(bus, state, msg, 'Orphan execution unlocked; review before retry')
            result = {'status': 'unlocked'}
        else:
            state, msg = bus.load()
            lock = bus.room / 'sessions.lock'
            result = dict(state=state, turn=msg, lock=json.loads(lock.read_text()) if lock.exists() else None)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except (ValueError, RuntimeError, OSError) as e:
        print(json.dumps({'error': str(e)}, ensure_ascii=False))
        return 1

if __name__ == '__main__':
    raise SystemExit(main())
