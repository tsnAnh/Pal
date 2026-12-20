"""A real HTTP server standing in for Nous Portal's agent API, for gateway tests that list Cloud
machines through the production install login and connections store."""

import base64
import json
import threading
import time
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs

import pytest


def _jwt(claims) -> str:
    def b64(d):
        return base64.urlsafe_b64encode(json.dumps(d).encode()).rstrip(b"=").decode()
    return ".".join([b64({"alg": "none"}), b64({"exp": int(time.time()) + 3600, **claims}), "sig"])


INSTALL = _jwt({"sub": "user-1", "email": "me@example.test"})
TEAM_A = {"id": "o1", "slug": "a", "name": "A"}


def _machine(mid, url, **extra):
    return {"id": mid, "name": extra.pop("name", mid), "status": "RUNNING", "dashboardUrl": url,
            "dashboardGatewayState": "active", "isSleeping": False, "health": "HEALTHY", **extra}


class _Portal(ThreadingHTTPServer):
    listings: dict   # bearer -> (status, body)
    seen: list
    delay: float     # seconds each listing (and machine-pass exchange) takes
    exchange_refusal: tuple | None  # (status, body, headers) the machine-pass exchange answers instead


@pytest.fixture
def portal():
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self._answer("GET")

        def do_POST(self):
            self._answer("POST")

        def _answer(self, method):
            server = self.server
            assert isinstance(server, _Portal)
            raw = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode()
            form = {k: v[0] for k, v in parse_qs(raw).items()}
            server.seen.append({"method": method, "path": self.path, "form": form,
                                "auth": self.headers.get("Authorization", "")})
            self._send(*self._route(server, method, self.path.split("?")[0], form))

        def _route(self, server, method, path, form):
            if path == "/relay/provision":
                return 503, {"error": "relay unavailable"}  # discovery must work independently
            if path == "/api/oauth/token" and form.get("grant_type") == "refresh_token":
                return 200, {"access_token": INSTALL, "refresh_token": f"rt-{len(server.seen)}", "expires_in": 1,
                             "scope": "inference:invoke"}
            if path == "/api/oauth/token" and server.exchange_refusal is not None:
                return server.exchange_refusal
            if path == "/api/oauth/token":
                time.sleep(server.delay)  # health: allow HX013 -- a slow exchange IS the case: mints overlap it
                return 200, {"access_token": f"pass-{form['audience']}-{len(server.seen)}", "expires_in": 600}
            bearer = self.headers.get("Authorization", "").removeprefix("Bearer ")
            time.sleep(server.delay)  # health: allow HX013 -- a listing that takes time IS the case: refreshes overlap it
            return server.listings.get(bearer, (401, {"error": "invalid_token"}))

        def _send(self, status, body, headers=None):
            data = json.dumps(body).encode()
            self.send_response(status)
            for key, value in (headers or {}).items():
                self.send_header(key, value)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *_args):
            pass

    server = _Portal(("127.0.0.1", 0), Handler)
    server.listings, server.seen, server.delay, server.exchange_refusal = {}, [], 0.0, None
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server, f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()


def install_auth(portal_url):
    expires = (datetime.now(UTC) + timedelta(hours=1)).isoformat()
    return {"version": 1, "active_provider": "nous", "providers": {"nous": {
        "portal_base_url": portal_url, "client_id": "hermes-cli", "token_type": "Bearer",
        "access_token": INSTALL, "refresh_token": "rt", "expires_at": expires, "obtained_at": expires,
        "agent_key": INSTALL, "agent_key_expires_at": expires}}}


def _listings(server):
    return [s for s in server.seen if s["method"] == "GET" and s["path"].startswith("/api/agents")]


def _rows(home):
    doc = json.loads((home / "gateway-connections.json").read_text())
    return {c["id"]: c for c in doc["connections"] if c["kind"] != "local"}
