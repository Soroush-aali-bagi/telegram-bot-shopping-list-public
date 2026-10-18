"""HTTP adapter shared by the memory and SQLite lessons."""

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from shopping_core import ShoppingBot


class WebhookHandler(BaseHTTPRequestHandler):
    def respond(self, status: int, body: dict | None = None):
        encoded = json.dumps(body).encode("utf-8") if body is not None else b""
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)

    def do_POST(self):
        if self.path != "/webhook":
            self.respond(404, {"error": "Not found"})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 65536:
                self.respond(413, {"error": "Invalid payload size"})
                return
            update = json.loads(self.rfile.read(length))
            if not isinstance(update, dict) or type(update.get("update_id")) is not int:
                raise ValueError("Invalid update")
            reply = self.server.bot.handle(update)
        except (ValueError, TypeError, AttributeError):
            self.respond(400, {"error": "Invalid update"})
            return
        self.respond(200, reply)


class ShoppingServer(ThreadingHTTPServer):
    def __init__(self, address, bot: ShoppingBot):
        # This instance serves all requests; creating it per request would lose state.
        self.bot = bot
        super().__init__(address, WebhookHandler)

