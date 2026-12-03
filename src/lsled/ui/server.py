"""Local HTTP server for the web interface: page, config, rendering and sending via local Bluetooth or USB."""
import asyncio
import json
import threading
import webbrowser
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from bleak.exc import BleakError

from ..app import OVERFLOW, compose, transport
from ..core.fonts import available_fonts, load_font
from ..core.i18n import FALLBACK, LocalizedError, available_languages, load_messages, t
from ..drivers import DEFAULT_DRIVER, DRIVERS

WEB_DIR = Path(__file__).parent.parent / "web"
# Errors whose wording differs on the web page (it names the toggle instead of the option)
WEB_KEYS = {"err.too_wide": "web.too_wide"}
SCAN_TIMEOUT = 5.0
# One Bluetooth or USB operation at a time; requests arrive on parallel threads
DEVICE_LOCK = threading.Lock()
# Grenzen für Requests: der längste sinnvolle Badge-Text bleibt weit darunter
MAX_BODY = 64 * 1024
MAX_TEXT = 256


def web_config() -> dict:
    return {
        "defaultDriver": DEFAULT_DRIVER,
        "drivers": {
            name: {
                "display": {
                    "width": driver.display.width,
                    "height": driver.display.height,
                },
                "modes": list(driver.modes),
                "transport": driver.transport,
                "serviceUuid": driver.service_uuid,
                "namePrefixes": list(driver.name_prefixes),
                "notifyCharacteristics": list(driver.notify_characteristics),
            }
            for name, driver in DRIVERS.items()
        },
        "fonts": {name: load_font(name).description for name in available_fonts()},
        "overflow": list(OVERFLOW),
        "messages": {language: load_messages(language) for language in available_languages()},
    }


def messages_for(request: dict) -> dict[str, str]:
    language = request.get("language")
    return load_messages(language if language in available_languages() else FALLBACK)


def prepare(request: dict):
    name = request["driver"]
    if name not in DRIVERS:
        raise LocalizedError("err.unknown_driver", name=name)
    driver = DRIVERS[name]
    text = request["text"]
    if not isinstance(text, str):
        raise TypeError("text must be a string")
    if len(text) > MAX_TEXT:
        raise LocalizedError("err.text_too_long", length=len(text), max=MAX_TEXT)
    if request["overflow"] not in OVERFLOW:
        raise LocalizedError("err.bad_overflow", name=request["overflow"])
    speed, brightness = request["speed"], request["brightness"]
    if not isinstance(speed, int) or not 1 <= speed <= 8:
        raise LocalizedError("err.bad_speed")
    if not isinstance(brightness, int) or not 1 <= brightness <= 100:
        raise LocalizedError("err.bad_brightness")
    result = compose(text, request["font"], request["bold"], request["mode"], request["overflow"], driver)
    writes = driver.build_writes(result.pages, result.mode, speed, brightness)
    return driver, result, writes


def render(request: dict) -> dict:
    try:
        _driver, result, writes = prepare(request)
    except LocalizedError as error:
        return {"error": error.translate(messages_for(request), WEB_KEYS.get(error.key))}
    return {
        "pages": result.pages,
        "mode": result.mode,
        "textWidth": result.text_width,
        "autoscrolled": result.autoscrolled,
        "usableWidth": result.usable_width,
        "writes": [
            {"characteristic": w.characteristic, "data": w.data.hex(), "response": w.response, "pause": w.pause}
            for w in writes
        ],
    }


def find_devices(driver: str) -> dict:
    if driver not in DRIVERS:
        raise LocalizedError("err.unknown_driver", name=driver)
    with DEVICE_LOCK:
        found = asyncio.run(transport(DRIVERS[driver]).scan(SCAN_TIMEOUT))
    return {"devices": [{"address": f.address, "name": f.name, "rssi": f.rssi} for f in found if f.driver == driver]}


def send(request: dict) -> dict:
    """Render again and send through this machine's Bluetooth or USB, for browsers without Web Bluetooth."""
    messages = messages_for(request)
    try:
        driver, _result, writes = prepare(request)
        with DEVICE_LOCK:
            asyncio.run(transport(driver).execute(request["address"], driver, writes))
    except LocalizedError as error:
        return {"error": error.translate(messages, WEB_KEYS.get(error.key))}
    # hidapi reports write errors as OSError
    except (BleakError, OSError) as error:
        return {"error": messages["web.send_failed"].format(error=error)}
    return {"count": len(writes)}


class WebHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(WEB_DIR), **kwargs)

    def request_allowed(self) -> bool:
        # DNS-Rebinding: eine fremde Domain, die auf 127.0.0.1 umgebunden wird, schickt einen
        # fremden Host-Header. CSRF: ein fremder Origin darf keine Requests absetzen.
        port = self.server.server_address[1]
        hosts = {f"localhost:{port}", f"127.0.0.1:{port}"}
        origins = {f"http://localhost:{port}", f"http://127.0.0.1:{port}"}
        if port == 80:
            hosts |= {"localhost", "127.0.0.1"}
        origin = self.headers.get("Origin")
        if self.headers.get("Host") not in hosts or (origin is not None and origin not in origins):
            self.send_error(403)
            return False
        return True

    def send_json(self, payload: dict, status: int = 200) -> None:
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if not self.request_allowed():
            return
        url = urlparse(self.path)
        if url.path == "/config.json":
            return self.send_json(web_config())
        if url.path == "/devices":
            driver = parse_qs(url.query).get("driver", [""])[0]
            try:
                return self.send_json(find_devices(driver))
            except LocalizedError as error:
                return self.send_json({"error": str(error)}, 400)
        return super().do_GET()

    def do_POST(self):
        if not self.request_allowed():
            return
        path = urlparse(self.path).path
        handlers = {"/render": render, "/send": send}
        if path not in handlers:
            return self.send_error(404)
        # application/json erzwingen: text/plain wäre ein CORS-"simple request", den jede
        # fremde Webseite ohne Preflight an diesen Server schicken könnte
        if self.headers.get("Content-Type", "").partition(";")[0].strip() != "application/json":
            return self.send_error(415)
        try:
            length = int(self.headers["Content-Length"])
        except (KeyError, ValueError):
            return self.send_error(411)
        if not 0 <= length <= MAX_BODY:
            return self.send_error(413)
        request = None
        try:
            request = json.loads(self.rfile.read(length))
            payload, status = handlers[path](request), 200
        except (KeyError, TypeError, ValueError):
            # Fehlende Felder, falsche Typen, kaputtes JSON: Fehlerantwort statt Traceback
            messages = messages_for(request) if isinstance(request, dict) else load_messages(FALLBACK)
            payload, status = {"error": messages["web.bad_request"]}, 400
        self.send_json(payload, status)

    def log_message(self, format, *args):
        # The page renders on every keystroke; request logging would flood the terminal
        pass


def serve(port: int) -> None:
    # Web Bluetooth needs a secure context; localhost counts as secure
    server = ThreadingHTTPServer(("127.0.0.1", port), WebHandler)
    url = f"http://localhost:{port}/"
    print(t("msg.web_url", url=url))
    webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
