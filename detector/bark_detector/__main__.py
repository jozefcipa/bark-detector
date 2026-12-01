"""
python -m bark_detector [-c config.toml] [-v]            listen live, log hits and episodes
python -m bark_detector classify FILE.wav [-c config]    smoke test: scores for a 16 kHz mono WAV
"""
import argparse
import logging
import tomllib

from .classify import classify
from .listen import listen


def main() -> None:
    p = argparse.ArgumentParser(prog='bark_detector')
    p.add_argument('-c', '--config', default='config.example.toml')
    p.add_argument('-v', '--verbose', action='store_true', help='log rms and bark score for every window')
    sub = p.add_subparsers(dest='cmd')
    c = sub.add_parser('classify', help='score a WAV file')
    c.add_argument('wav')
    args = p.parse_args()

    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format='%(asctime)s %(levelname)s %(message)s')
    with open(args.config, 'rb') as f:
        cfg = tomllib.load(f)

    if args.cmd == 'classify':
        classify(cfg, args.wav)
    else:
        try:
            listen(cfg)
        except KeyboardInterrupt:
            pass


if __name__ == '__main__':
    main()
