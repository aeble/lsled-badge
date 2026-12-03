"""Server tests: host/origin checks, content type, body limit and input validation over HTTP."""
import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from lsled.ui.server import MAX_BODY, WebHandler

SETTINGS = {
    "text": "Hi", "font": "5x9", "bold": False, "mode": "static", "overflow": "error",
    "driver": "lsled", "speed": 5, "brightness": 25, "language": "en",
}


@pytest.fixture
def port():
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), WebHandler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield httpd.server_address[1]
    httpd.shutdown()


def request(port, path, body=None, headers=None, method=None):
    data = body if isinstance(body, bytes) else json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=data, method=method)
    req.add_header("Content-Type", "application/json")
    for name, value in (headers or {}).items():
        req.add_header(name, value)
    try:
        with urllib.request.urlopen(req, timeout=10) as response:
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as error:
        try:
            return error.code, json.loads(error.read())
        except ValueError:
            return error.code, None


def test_config(port):
    status, payload = request(port, "/config.json")
    assert status == 200
    assert "lsled" in payload["drivers"]


def test_foreign_host_is_rejected(port):
    status, _ = request(port, "/config.json", headers={"Host": "evil.example"})
    assert status == 403


def test_foreign_origin_is_rejected(port):
    status, _ = request(port, "/render", body=SETTINGS, headers={"Origin": "https://evil.example"})
    assert status == 403
    status, _ = request(port, "/config.json", headers={"Origin": "https://evil.example"})
    assert status == 403


def test_plain_text_post_is_rejected(port):
    # text/plain wäre ein CORS-"simple request" ohne Preflight
    status, _ = request(port, "/render", body=SETTINGS, headers={"Content-Type": "text/plain"})
    assert status == 415


def test_broken_json_is_a_400(port):
    status, payload = request(port, "/render", body=b"{")
    assert status == 400
    assert payload["error"] == "Invalid request"


def test_missing_fields_are_a_400(port):
    status, _ = request(port, "/render", body={})
    assert status == 400


def test_non_object_json_is_a_400(port):
    status, _ = request(port, "/render", body=[1, 2])
    assert status == 400


def test_oversized_body_is_rejected(port):
    status, _ = request(port, "/render", body=b"x" * (MAX_BODY + 1))
    assert status == 413


def test_render(port):
    status, payload = request(port, "/render", body=SETTINGS)
    assert status == 200
    assert payload["pages"] and payload["writes"][0]["data"]


def test_post_ignores_the_query_string(port):
    status, payload = request(port, "/render?x=1", body=SETTINGS)
    assert status == 200
    assert payload["pages"]


@pytest.mark.parametrize(
    "change, message",
    [
        ({"speed": 99}, "Speed must be between 1 and 8"),
        ({"brightness": 0}, "Brightness must be between 1 and 100"),
        ({"driver": "nope"}, "Unknown badge type 'nope'"),
        ({"font": "../../../../etc/passwd"}, "Unknown font"),
        ({"text": "A" * 300}, "at most 256"),
        ({"overflow": "nope"}, "Unknown setting"),
    ],
)
def test_validation_errors(port, change, message):
    status, payload = request(port, "/render", body=SETTINGS | change)
    assert status == 200
    assert message in payload["error"]


def test_devices_validates_the_driver_without_scanning(port):
    status, _ = request(port, "/devices?driver=nope")
    assert status == 400
    status, _ = request(port, "/devices")
    assert status == 400


def test_send_usb_rejects_foreign_paths(port):
    body = SETTINGS | {"driver": "lsled-usb", "address": "/nonexistent-hid-path"}
    status, payload = request(port, "/send", body=body)
    assert status == 200
    assert "not found" in payload["error"]


def test_send_ble_rejects_malformed_addresses(port):
    body = SETTINGS | {"address": "evil"}
    status, payload = request(port, "/send", body=body)
    assert status == 200
    assert "Invalid Bluetooth address" in payload["error"]