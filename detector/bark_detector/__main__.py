"""
python -m bark_detector [-c config.toml] [-v] [--log-file F]  listen live: relay, SQLite, dashboard + API
python -m bark_detector classify FILE.wav [-c config]    smoke test: scores for a 16 kHz mono WAV
"""
import argparse
import logging
import signal
import sys
import tomllib

from .classify import classify
from .listen import listen


def main() -> None:
    p = argparse.ArgumentParser(prog='bark_detector')
    p.add_argument('-c', '--config', default='config.example.toml')
    p.add_argument('-v', '--verbose', action='store_true', help='also log every window scoring 0.1+ with its top class')
    p.add_argument('--log-file', help='also append the log to this file (calibration runs)')
    sub = p.add_subparsers(dest='cmd')
    c = sub.add_parser('classify', help='score a WAV file')
    c.add_argument('wav')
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
    else:
        # systemd stops with SIGTERM: exit normally so gpiozero's cleanup releases the pin
        signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
        try:
            listen(cfg)
        except KeyboardInterrupt:
            pass


if __name__ == '__main__':
    main()
