"""Local HTTPBin transport for the network-dependent Requests 1724 controls.

Loaded only inside the disposable evaluation container. Keep the original
client, multipart encoder, TLS verification and every test assertion intact.
"""
try:
    from http.server import HTTPServer, BaseHTTPRequestHandler
except ImportError:  # Requests 1724 is graded on CPython 2.7.
    from BaseHTTPServer import HTTPServer, BaseHTTPRequestHandler
import socket
import ssl
import subprocess
import tempfile
import threading

import pytest


class Transport(HTTPServer):
    def get_request(self):
        conn, addr = HTTPServer.get_request(self)
        conn.settimeout(10)
        if conn.recv(1, socket.MSG_PEEK) == b"\x16":
            conn = self.context.wrap_socket(conn, server_side=True)
        return conn, addr


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_error(200 if self.path == "/get" else 404)

    def do_POST(self):
        size = int(self.headers.get("Content-Length", "0"))
        data = self.rfile.read(size) if 0 < size <= 4000000 else b""
        multipart = self.headers.get("Content-Type", "").startswith("multipart/form-data")
        valid = self.path == "/post" and len(data) == size and (
            multipart and (b'name="some"' in data or b'name="stuff"' in data and b'name="file"' in data)
            or not multipart and data in (b"", b"some=data", b'[{"some": "json"}]'))
        self.send_error(200 if valid else 400)


@pytest.fixture(autouse=True)
def local_httpbin(request, monkeypatch):
    if request.node.name not in ("test_POSTBIN_GET_POST_FILES", "test_POSTBIN_GET_POST_FILES_WITH_DATA",
                                 "test_mixed_case_scheme_acceptable", "test_unicode_multipart_post"):
        yield
        return
    import requests.adapters
    import shutil
    folder = tempfile.mkdtemp()
    request.addfinalizer(lambda: shutil.rmtree(folder))
    cert, key = folder + "/cert", folder + "/key"
    subprocess.check_call(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
                           "-subj", "/CN=localhost", "-days", "1", "-keyout", key, "-out", cert])
    server = Transport(("127.0.0.1", 0), Handler)
    server.context = ssl.SSLContext(getattr(ssl, "PROTOCOL_TLS_SERVER", ssl.PROTOCOL_SSLv23))
    server.context.load_cert_chain(cert, key)
    monkeypatch.setattr(request.module, "HTTPBIN", "http://localhost:%d/" % server.server_port)
    monkeypatch.setattr(requests.adapters, "DEFAULT_CA_BUNDLE_PATH", cert)
    monkeypatch.setenv("NO_PROXY", "localhost,127.0.0.1")
    monkeypatch.setenv("no_proxy", "localhost,127.0.0.1")
    thread = threading.Thread(target=server.serve_forever, args=(.05,))
    thread.daemon = True
    thread.start()
    try:
        yield
    finally:
        server.shutdown()
        thread.join()
        server.server_close()
