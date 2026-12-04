from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from secrets import compare_digest
import json
import os
import re
import sqlite3
from urllib.parse import parse_qs, unquote, urlsplit

from .settings import QUERY_ROUTE
from .storage import Fault, canonical, record
from .cycle_constraints.contracts import Reader


UPDATES = frozenset(('stage', 'publish', 'cancel', 'rollback'))


class HttpService:
    def __init__(self, desk, operator='', identities=None):
        self.desk = desk
        self.credentials = [(str(key).encode(), Reader.decode(data)) for key, data in (identities or {}).items()]
        self.operator = operator.encode()

    @staticmethod
    def token(header):
        matched = re.fullmatch(r'Bearer\s+(\S+)', header, flags=re.IGNORECASE)
        return matched.group(1).encode() if matched else b''

    def identity(self, value):
        if not value:
            return Reader()
        token = self.token(value)
        for stored, owner in self.credentials:
            if compare_digest(stored, token):
                return owner
        raise Fault('BAD_CREDENTIAL', '未识别访问账号', 401)

    def dispatch(self, method, path, body=None, credential=''):
        uri = urlsplit(path)
        match method, uri.path:
            case 'GET', '/healthz':
                return {'service': 'rinsequeue', 'status': 'ok' if all(self.desk.editions().values()) else 'empty'}
            case 'GET', '/routes':
                return {'routes': ['GET /healthz', 'GET /routes', 'GET /api/editions', 'GET /api/receipt/{id}',
                                   'POST /api/recheck/{id}', 'POST ' + QUERY_ROUTE,
                                   *('POST /api/changes/' + name for name in sorted(UPDATES))]}
            case 'GET', '/api/editions':
                parameters = parse_qs(uri.query)
                return self.desk.editions(parameters.get('channel', [None])[0])
            case 'GET', location if location.startswith('/api/receipt/'):
                return self.desk.receipt(unquote(location[len('/api/receipt/'):]), self.identity(credential))
            case 'POST', location if location.startswith('/api/recheck/'):
                return self.desk.recheck(unquote(location[len('/api/recheck/'):]), body, self.identity(credential))
            case 'POST', location if location == QUERY_ROUTE:
                return self.desk.query(body, self.identity(credential))
            case 'POST', location if location.startswith('/api/changes/'):
                if not self.operator or not compare_digest(self.token(credential), self.operator):
                    raise Fault('OPERATOR_REQUIRED', '变更需要操作身份', 403)
                action = location[len('/api/changes/'):]
                if action in UPDATES:
                    return self.desk.apply(action, body)
        raise Fault('NO_ROUTE', '没有匹配的接口', 404)


class JSONHandler(BaseHTTPRequestHandler):
    def reply(self, status, body):
        buffer = canonical(body).encode()
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(buffer)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(buffer)

    def read_json(self):
        try:
            length = int(self.headers['Content-Length'])
        except (TypeError, ValueError):
            raise Fault('BAD_LENGTH', '需提供请求体长度', 400) from None
        if length < 1 or length > 1024 * 1024:
            raise Fault('BAD_LENGTH', '请求体过长或为空', 413)
        if self.headers.get_content_type() != 'application/json':
            raise Fault('BAD_CONTENT_TYPE', '接口仅接受 JSON 文档', 415)
        data = self.rfile.read(length)
        try:
            decoded = json.loads(data.decode('utf-8'))
        except (ValueError, UnicodeError) as problem:
            raise Fault('INVALID_JSON', '请求体无法解析', 400) from problem
        return record(decoded)

    def serve_message(self, verb):
        try:
            content = self.read_json() if verb == 'POST' else None
            outcome = self.server.service.dispatch(verb, self.path, content, self.headers.get('Authorization', ''))
            self.reply(200, outcome)
        except Fault as problem:
            self.reply(problem.status, {'error': problem.reason, 'message': str(problem)})
        except sqlite3.OperationalError:
            self.reply(503, {'error': 'STORE_BUSY', 'message': '登记册暂时无法访问'})
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True

    def do_GET(self):
        self.serve_message('GET')

    def do_POST(self):
        self.serve_message('POST')


def serve(desk, host, port, stop=None):
    try:
        readers = record(json.loads(os.environ.get('SERVICE_READERS') or '{}'))
    except ValueError as cause:
        raise Fault('BAD_ACCESS_SETTINGS', '访问凭据需使用 JSON 对象') from cause
    with ThreadingHTTPServer((host, port), JSONHandler) as service:
        service.service = HttpService(desk, os.getenv('SERVICE_OPERATOR_KEY') or '', readers)
        ip, slot = service.server_address
        print(f'rinsequeue listening at {ip}:{slot}', flush=True)
        service.serve_forever()
