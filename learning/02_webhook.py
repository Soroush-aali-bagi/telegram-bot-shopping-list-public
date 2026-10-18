"""Lesson 2: receive Telegram-shaped updates and return a webhook reply command.

Local replay only: no token, database, external requests, or webhook registration.
"""

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def build_reply(update: dict) -> dict | None:
    """Translate a text-message update into a Telegram sendMessage command."""
    message = update.get("message")
    if not isinstance(message, dict):
        return None  # Callback queries and other update variants come later.

    chat = message.get("chat", {})
    text = message.get("text")
    if chat.get("type") != "private" or type(chat.get("id")) is not int:
        return None
    if not isinstance(text, str) or not text.strip():
        return None  # A message may contain a photo or voice note instead of text.

    text = text.strip()
    command = text.split(maxsplit=1)[0].split("@", 1)[0].lower()
    print(command)
    if command == "/start":
        reply_text = "Shopping bot receiver is running. Send an item."
    elif command == "/help":
        reply_text = "Send text to echo it. Shopping-list storage comes next."
    elif text.startswith("/"):
        reply_text = "Unknown command. Try /start or /help."
    else:
        reply_text = f"Received: {text[:1600]}"

    return {"method": "sendMessage", "chat_id": chat["id"], "text": reply_text}


class WebhookHandler(BaseHTTPRequestHandler):
    def respond(self, status: int, body: dict | None = None):
        print("respond ran!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!")
        encoded = json.dumps(body).encode("utf-8") if body is not None else b""
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)

    def do_POST(self):
        print("do_POST ran!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!")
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
            reply = build_reply(update)
        except (ValueError, TypeError, AttributeError):
            self.respond(400, {"error": "Invalid update"})
            return

        # HTTP status acknowledges delivery. A JSON method command also asks
        # Telegram to send a reply if this endpoint is registered as a webhook.
        self.respond(200, reply)


if __name__ == "__main__":
    server = ThreadingHTTPServer(("127.0.0.1", 8080), WebhookHandler)
    print("Local webhook receiver: http://127.0.0.1:8080/webhook", flush=True)
    print("Replay learning/02_message.json from a second terminal. Ctrl+C stops the server.", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
