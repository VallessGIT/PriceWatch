"""Один активный запрос от scheduler к обработчику Windows."""

import json
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
from queue import Empty, Queue
from threading import Lock, Thread
from uuid import uuid4

PORT = 8012
MAX_BODY = 64 * 1024 * 1024


class Exchange:
    def __init__(self):
        self.lock = Lock()
        self.last_poll = None
        self.job = None
        self.reply = None

    def ready(self):
        return self.last_poll is not None and time.monotonic() - self.last_poll <= 10

    def collect(self, url, params, timeout=1860):
        reply = Queue(maxsize=1)
        with self.lock:
            if self.job:
                raise RuntimeError('Обработчик занят.')
            self.job = {'id': uuid4().hex, 'url': url, 'params': params}
            self.reply = reply
            self.sent = False
        try:
            result = reply.get(timeout=timeout)
            if 'error' in result:
                raise ValueError(result['error'])
            return result
        except Empty as exc:
            raise TimeoutError('Chrome не вернул результат за 31 минуту.') from exc
        finally:
            with self.lock:
                self.job = self.reply = None

    def take(self):
        with self.lock:
            self.last_poll = time.monotonic()
            if self.job and not self.sent:
                self.sent = True
                return self.job
        return None

    def finish(self, path, data):
        with self.lock:
            if not self.job or path != '/result/' + self.job['id'] or not self.sent:
                return False
            self.reply.put_nowait(data)
            self.sent = False
            self.job = None
            return True


exchange = Exchange()


class Handler(BaseHTTPRequestHandler):
    timeout = 30

    def log_message(self, *args):
        pass

    def respond(self, status, body=b''):
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        if body:
            self.wfile.write(body)

    def do_GET(self):
        if self.path != '/job' or self.headers.get('X-PriceWatch') != '1':
            return self.respond(404)
        job = self.server.exchange.take()
        if not job:
            return self.respond(204)
        self.respond(200, json.dumps(job).encode())

    def do_POST(self):
        if (
            self.headers.get('X-PriceWatch') != '1'
            or self.headers.get_content_type() != 'application/json'
        ):
            return self.respond(403)
        try:
            size = int(self.headers.get('Content-Length', '0'))
            if not 0 < size <= MAX_BODY:
                return self.respond(413)
            data = json.loads(self.rfile.read(size))
            if not isinstance(data, dict):
                return self.respond(400)
        except ValueError:
            return self.respond(400)
        self.respond(204 if self.server.exchange.finish(self.path, data) else 409)


@contextmanager
def serve(channel=exchange, address=('0.0.0.0', PORT)):
    with HTTPServer(address, Handler) as server:
        server.exchange = channel
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield server.server_address
        finally:
            server.shutdown()
            thread.join()
