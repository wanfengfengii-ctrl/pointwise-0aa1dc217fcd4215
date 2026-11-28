import argparse
import json
import re
import sqlite3
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit


class Problem(Exception):
    def __init__(self, status, code, message):
        super().__init__(message)
        self.status = status
        self.code = code


def invalid(message):
    return Problem(422, 'invalid_input', message)


def conflict(message):
    return Problem(409, 'conflict', message)


def missing(message):
    return Problem(404, 'not_found', message)


def object_fields(value, *fields):
    if not isinstance(value, dict) or set(value) != set(fields):
        raise invalid('expected object fields: ' + ', '.join(fields))
    return value


def array(value, field):
    if not isinstance(value, list):
        raise invalid(f'{field} must be an array')
    return value


def identifier(value, field):
    if not isinstance(value, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,63}', value):
        raise invalid(f'{field} must be a valid identifier')
    return value


def text(value, field):
    if not isinstance(value, str) or not value.strip():
        raise invalid(f'{field} must be nonblank text')
    try:
        value.encode('utf-8')
    except UnicodeEncodeError as error:
        raise invalid(f'{field} must be valid Unicode') from error
    return value


def dumps(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def _reject_constant(value):
    raise ValueError(f'invalid JSON constant {value}')


def loads(value):
    return json.loads(value, parse_constant=_reject_constant)


@contextmanager
def database(path):
    db = sqlite3.connect(path, timeout=10, isolation_level=None)
    try:
        db.execute('PRAGMA foreign_keys = ON')
        yield db
    finally:
        db.close()


@contextmanager
def atomic(db):
    if db.in_transaction:
        db.execute('SAVEPOINT workshop_operation')
        try:
            yield
        except BaseException:
            db.execute('ROLLBACK TO workshop_operation')
            raise
        finally:
            db.execute('RELEASE workshop_operation')
        return
    db.execute('BEGIN IMMEDIATE')
    try:
        yield
        db.commit()
    except BaseException:
        db.rollback()
        raise


def json_server(db_path, dispatch, port):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self._handle()

        def do_POST(self):
            self._handle()

        def _body(self):
            length = self.headers.get('Content-Length', '')
            if not re.fullmatch(r'[0-9]{1,7}', length) or int(length) > 1_048_576:
                raise invalid('request body must have a valid length of at most 1 MiB')
            try:
                return loads(self.rfile.read(int(length)).decode('utf-8'))
            except (ValueError, RecursionError) as error:
                raise invalid('request body must be UTF-8 JSON') from error

        def _handle(self):
            try:
                path = urlsplit(self.path).path
                payload = self._body() if self.command == 'POST' else None
                with database(db_path) as db:
                    data = dispatch(db, self.command, path, payload)
                status = 200
            except Problem as error:
                status = error.status
                data = {'error': error.code, 'message': str(error)}
            body = dumps(data).encode('utf-8')
            try:
                self.send_response(status)
                self.send_header('Content-Type', 'application/json; charset=utf-8')
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

        def log_message(self, format, *args):
            pass

    return ThreadingHTTPServer(('127.0.0.1', port), Handler)


def service_parser(description):
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument('--db', required=True)
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('init')
    serve = commands.add_parser('serve')
    serve.add_argument('--port', type=int, required=True)
    return parser, commands


def run_server(server):
    with server:
        host, port = server.server_address
        print(f'http://{host}:{port}', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
