"""Python client for 'cogbot serve'. No dependencies or automatic retries."""
import http.client
import json
import re


class CogbotError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def _path(session):
    if not re.fullmatch(r"[0-9a-f]{32}", session["id"]):
        raise ValueError("Invalid session ID")
    return "/sessions/" + session["id"]


class Cogbot:
    def __init__(self, url, token, *, timeout=300):
        match = re.fullmatch(r"http://127\.0\.0\.1:([0-9]{1,5})", url)
        if not match or not 1 <= int(match[1]) <= 65535:
            raise ValueError("Expected Cogbot loopback URL")
        self._port, self._token, self.timeout = int(match[1]), token, timeout

    def _request(self, method, path, body=None, on_event=None):
        client = http.client.HTTPConnection("127.0.0.1", self._port, timeout=self.timeout)
        try:
            headers = {"Authorization": "Bearer " + self._token, "Content-Type": "application/json"}
            if on_event is not None:
                headers["Accept"] = "text/event-stream"
            client.request(method, "/v1" + path, None if body is None else json.dumps(body, ensure_ascii=False).encode(), headers)
            response = client.getresponse()
            if response.status != 200:
                raise CogbotError(response.status, json.load(response)["error"])
            if on_event is None:
                return json.load(response)
            while line := response.readline():
                if not line.startswith(b"event: "):
                    break
                name = line[7:].decode().strip()
                data = response.readline()
                if not data.startswith(b"data: ") or response.readline() != b"\n":
                    break
                value = json.loads(data[6:])
                if name == "error":
                    raise CogbotError(value["status"], value["error"])
                if name == "result":
                    return value
                on_event(name, value)
            raise CogbotError(502, "Incomplete event stream. Refresh the session.")
        finally:
            client.close()

    def status(self):
        return self._request("GET", "/status")

    def models(self):
        return self._request("GET", "/models")["models"]

    def catalogue(self):
        return self._request("GET", "/catalogue")["models"]

    def capabilities(self):
        return self._request("GET", "/capabilities")["model"]

    def sessions(self):
        return self._request("GET", "/sessions")["sessions"]

    def create(self):
        return self._request("POST", "/sessions", {})

    def get(self, session):
        return self._request("GET", _path(session))

    def prompt(self, session, text, mode="plan", *, on_event=None):
        return self._request("POST", _path(session) + "/prompt",
                             dict(revision=session["revision"], text=text, mode=mode), on_event)

    def fork(self, session):
        return self._request("POST", _path(session) + "/fork", dict(revision=session["revision"]))

    def select(self, session, files):
        return self._request("POST", _path(session) + "/select", dict(revision=session["revision"], files=files))

    def retry(self, session, *, on_event=None):
        return self._request("POST", _path(session) + "/retry", dict(revision=session["revision"]), on_event)

    def cancel(self, session):
        return self._request("POST", _path(session) + "/cancel", dict(revision=session["revision"]))

    def apply(self, session, *, confirm):
        return self._request("POST", _path(session) + "/apply",
                             dict(revision=session["revision"], confirm=confirm))

    def discard(self, session):
        return self._request("POST", _path(session) + "/discard", dict(revision=session["revision"]))

    def close(self, session):
        return self._request("DELETE", _path(session), dict(revision=session["revision"]))

    def shutdown(self):
        return self._request("POST", "/shutdown", {})
