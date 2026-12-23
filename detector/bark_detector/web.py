"""JSON API for the dashboard (contract: dashboard/mock/server.ts) + the built dashboard as static files."""
import logging
import mimetypes
import os
import re
import threading
import time
from datetime import date, timedelta

from flask import Flask, g, request, send_from_directory
from werkzeug.security import safe_join
from werkzeug.serving import BaseWSGIServer, make_server

from .alert import Alert
from .store import Store

log = logging.getLogger('bark_detector')
HM = re.compile(r'^([01]\d|2[0-3]):[0-5]\d$')
TIMING = {'relay_delay_s': (0, 30), 'bark_gap_s': (1, 10), 'relay_hold_s': (0, 60)}  # dashboard sliders: (min, max) seconds
MAX_DAYS = 366
COOKIE = 'code'
COOKIE_MAX_AGE = 60 * 86400  # slides: every authenticated response renews it
mimetypes.add_type('application/manifest+json', '.webmanifest')


def create_app(static: str, alert: Alert, store: Store, build: dict | None = None) -> Flask:
    app = Flask(__name__, static_folder=None)
    app.config['MAX_CONTENT_LENGTH'] = 4096
    static = os.path.abspath(static)
    commit = (build or {}).get('commit')
    started = time.monotonic()  # not time.time(): the clock may jump when NTP syncs after boot

    # Access codes: every /api route but login needs a valid code cookie. The app shell stays public.
    @app.before_request
    def require_code():
        if not request.path.startswith('/api/') or request.path == '/api/login':
            return None
        code = request.cookies.get(COOKIE, '')
        if not store.code_ok(code):
            return {'error': 'Enter your access code'}, 401
        g.code = code
        return None

    @app.after_request
    def renew_code(res):
        if 'code' in g:
            # Secure only behind Traefik's HTTPS: browsers drop Secure cookies sent over plain HTTP (LAN)
            secure = request.is_secure or request.headers.get('X-Forwarded-Proto') == 'https'
            res.set_cookie(COOKIE, g.code, max_age=COOKIE_MAX_AGE, httponly=True, samesite='Strict', secure=secure)
        return res

    @app.post('/api/login')
    def login():
        code = (request.get_json(silent=True) or {}).get('code')
        if not isinstance(code, str):
            return {'error': 'Body must be {"code": "..."}'}, 400
        code = code.strip()
        if not store.code_ok(code):
            return {'error': 'Unknown code'}, 401
        g.code = code
        return '', 204

    @app.errorhandler(ValueError)  # bad numbers or dates in the query
    def bad_request(e):
        return {'error': str(e)}, 400

    @app.get('/api/state')
    def state():
        return alert.state()

    @app.get('/api/info')
    def get_info():
        return {'commit': commit, 'started_at': time.time() - (time.monotonic() - started)}

    @app.get('/api/episodes')
    def episodes():
        to = float(request.args.get('to', time.time()))
        start = float(request.args.get('from', to - 86400))
        return {'from': start, 'to': to, 'episodes': store.episodes(start, to)}

    @app.get('/api/stats')
    def stats():
        args = request.args
        last = date.fromisoformat(args['to']) if 'to' in args else date.today()
        first = date.fromisoformat(args['from']) if 'from' in args else last - timedelta(days=29)
        if first > last or (last - first).days >= MAX_DAYS:
            return {'error': f'from <= to, at most {MAX_DAYS} days'}, 400
        return {'days': store.stats(first, last)}

    @app.post('/api/relay/stop')
    def stop():
        return alert.stop()

    @app.post('/api/relay/test')
    def test():
        return alert.test()

    @app.post('/api/quiet')
    def quiet():
        on = (request.get_json(silent=True) or {}).get('on')
        if not isinstance(on, bool):
            return {'error': 'Body must be {"on": true | false}'}, 400
        return alert.set_quiet(on)

    @app.put('/api/settings')
    def settings():
        # quiet hours, timing values, or both
        body = request.get_json(silent=True) or {}
        timing = {k: body[k] for k in TIMING if k in body}
        if not timing and 'quiet_from' not in body:
            return {'error': f'Body needs quiet_from and quiet_to, or one of {", ".join(TIMING)}'}, 400
        for k, v in timing.items():
            lo, hi = TIMING[k]
            if not (type(v) in (int, float) and lo <= v <= hi):
                return {'error': f'{k} must be {lo} to {hi} seconds'}, 400
        qf, qt = body.get('quiet_from'), body.get('quiet_to')
        if ('quiet_from' in body or 'quiet_to' in body) and not (
                isinstance(qf, str) and isinstance(qt, str) and HM.match(qf) and HM.match(qt)):
            return {'error': 'quiet_from and quiet_to must be HH:MM'}, 400
        state = None
        if timing:
            store.set_settings({k: str(v) for k, v in timing.items()})
            state = alert.set_timing(**timing)
        if qf:
            store.set_settings({'quiet_from': qf, 'quiet_to': qt})
            state = alert.set_schedule(qf, qt)
        return state

    @app.get('/', defaults={'path': ''})
    @app.get('/<path:path>')
    def dashboard(path: str):
        if path.startswith('api/'):
            return {'error': f'No route for GET /{path}'}, 404
        # client-side routes like /history/2026-11-29 (and anything outside static) get the app shell
        file = safe_join(static, path)
        if file is None or not os.path.isfile(file):
            path = 'index.html'
        return send_from_directory(static, path)

    return app


def serve(host: str, port: int, static: str, alert: Alert, store: Store, build: dict | None = None) -> BaseWSGIServer:
    """Start the API + dashboard on a background thread."""
    if not os.path.isfile(os.path.join(static, 'index.html')):
        log.warning('no dashboard build in %s (run `just build`): serving the API only', static)
    logging.getLogger('werkzeug').setLevel(logging.WARNING)  # no access log line for every 2 s poll
    # ponytail: werkzeug's threaded server; fine for a few household clients, swap in waitress if that changes
    server = make_server(host, port, create_app(static, alert, store, build), threaded=True)
    threading.Thread(target=server.serve_forever, daemon=True, name='web').start()
    log.info('dashboard on http://%s:%d', host, server.server_port)
    return server
