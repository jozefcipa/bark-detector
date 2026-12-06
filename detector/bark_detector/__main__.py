"""
python -m bark_detector [-c config.toml] [-v] [--log-file F]  listen live: relay, SQLite, dashboard + API
python -m bark_detector classify FILE.wav [-c config]    smoke test: scores for a 16 kHz mono WAV
python -m bark_detector codes add NAME | list | rm NAME  dashboard access codes (one per person)
"""
import argparse
import logging
import signal
import sys
import tomllib
from datetime import datetime

from .classify import classify
from .listen import listen
from .store import Store


def main() -> None:
    p = argparse.ArgumentParser(prog='bark_detector')
    p.add_argument('-c', '--config', default='config.example.toml')
    p.add_argument('-v', '--verbose', action='store_true', help='also log every window scoring 0.1+ with its top class')
    p.add_argument('--log-file', help='also append the log to this file (calibration runs)')
    sub = p.add_subparsers(dest='cmd')
    c = sub.add_parser('classify', help='score a WAV file')
    c.add_argument('wav')
    codes = sub.add_parser('codes', help='manage dashboard access codes').add_subparsers(dest='action', required=True)
    codes.add_parser('add', help='create a code for a person and print it once').add_argument('name')
    codes.add_parser('list', help='names and creation dates')
    codes.add_parser('rm', help='revoke a code at once').add_argument('name')
    args = p.parse_args()

    handlers = [logging.StreamHandler()]
    if args.log_file:
        handlers.append(logging.FileHandler(args.log_file))
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format='%(asctime)s %(levelname)s %(message)s', handlers=handlers)
    with open(args.config, 'rb') as f:
        cfg = tomllib.load(f)

    if args.cmd == 'classify':
        classify(cfg, args.wav)
    elif args.cmd == 'codes':
        manage_codes(Store(cfg['storage']['db']), args)
    else:
        # systemd stops with SIGTERM: exit normally so gpiozero's cleanup releases the pin
        signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
        try:
            listen(cfg)
        except KeyboardInterrupt:
            pass


def manage_codes(store: Store, args: argparse.Namespace) -> None:
    if args.action == 'add':
        try:
            print(f'{args.name}: {store.add_code(args.name)}  (shown only now, send it to them)')
        except ValueError as e:
            sys.exit(f'{e}: `codes rm {args.name}` first to replace it')
    elif args.action == 'list':
        for c in store.codes():
            print(f"{c['name']}\t{datetime.fromtimestamp(c['created_at']):%Y-%m-%d %H:%M}")
    elif not store.remove_code(args.name):
        sys.exit(f'no code for {args.name}')


if __name__ == '__main__':
    main()
