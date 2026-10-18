"""Cloudflare Python Worker: authenticated webhook, D1, Telegram HTTP API."""

import hmac
import json
from urllib.parse import urlsplit

from js import JSON, Object, fetch
from pyodide.ffi import to_js
from workers import Response, WorkerEntrypoint

from bot import Bot, Store


def js_value(value):
    return to_js(value, dict_converter=Object.fromEntries)


class D1:
    def __init__(self, binding):
        self.binding = binding.withSession("first-primary")

    def statement(self, sql, params):
        return self.binding.prepare(sql).bind(*params) if params else self.binding.prepare(sql)

    async def query(self, sql, *params):
        result = await self.statement(sql, params).all()
        if not isinstance(result, dict):
            result = json.loads(JSON.stringify(result))
        return result["results"]

    async def batch(self, statements):
        # The Python Workers SDK converts binding arguments, including statement lists.
        await self.binding.batch([self.statement(sql, params) for sql, params in statements])


class Telegram:
    def __init__(self, token):
        self.token = token

    async def call(self, method, payload):
        response = await fetch(f"https://api.telegram.org/bot{self.token}/{method}", js_value({
            "method": "POST", "headers": {"Content-Type": "application/json"},
            "body": json.dumps(payload, ensure_ascii=False),
        }))
        body = json.loads(await response.text())
        if not body.get("ok"):
            description = body.get("description", "")
            # Refreshing unchanged text and old callback acknowledgements are harmless.
            if method == "editMessageText" and "message is not modified" in description:
                return None
            if method == "answerCallbackQuery" and "query is too old" in description:
                return None
            # Deleted list messages should not trap Telegram in a retry loop.
            if method == "editMessageText" and any(s in description for s in (
                "message to edit not found", "message can't be edited"
            )):
                replacement = dict(payload)
                replacement.pop("message_id", None)
                return await self.call("sendMessage", replacement)
            if method == "sendMessage" and body.get("error_code") == 403:
                return None  # The user blocked the bot; acknowledge the update.
            raise RuntimeError(f"Telegram {method} failed ({body.get('error_code', response.status)})")
        return body.get("result")


class Default(WorkerEntrypoint):
    async def fetch(self, request):
        path = urlsplit(request.url).path
        token = getattr(self.env, "TELEGRAM_BOT_TOKEN", "")
        secret = getattr(self.env, "WEBHOOK_SECRET", "")
        maintenance = str(getattr(self.env, "MAINTENANCE_MODE", "0")).lower() in ("1", "true")
        if path == "/healthz" and request.method == "GET":
            if maintenance:
                return Response.json({"ok": False, "maintenance": True}, status=503)
            try:
                await D1(self.env.DB).query("SELECT user_id FROM bot_users LIMIT 1")
                ready = bool(token and secret)
                return Response.json({"ok": ready}, status=200 if ready else 503)
            except Exception:
                return Response.json({"ok": False}, status=503)
        if path != "/webhook":
            return Response("Shopping list bot" if path == "/" else "Not found", status=200 if path == "/" else 404)
        if request.method != "POST":
            return Response("Method not allowed", status=405, headers={"Allow": "POST"})
        if not token or not secret:
            return Response("Bot is not configured", status=503)
        supplied = request.headers.get("X-Telegram-Bot-Api-Secret-Token") or ""
        if not hmac.compare_digest(supplied.encode(), secret.encode()):
            return Response("Forbidden", status=403)
        if maintenance:
            return Response("Updating shopping lists. Please try again shortly.", status=503)
        # Telegram messages are far smaller than this; bound malformed payloads.
        body = await request.text()
        if len(body) > 65536:
            return Response("Payload too large", status=413)
        try:
            update = json.loads(body)
            if not isinstance(update, dict) or type(update.get("update_id")) is not int:
                raise ValueError("Missing update_id")
            for key in ("message", "callback_query"):
                if key in update and not isinstance(update[key], dict):
                    raise ValueError("Invalid update")
        except (ValueError, TypeError):
            return Response("Invalid update", status=400)
        try:
            await Bot(Store(D1(self.env.DB)), Telegram(token),
                      getattr(self.env, "ALLOWED_USER_IDS", ""),
                      bot_user_id=int(token.split(":", 1)[0]),
                      bot_username=getattr(self.env, "BOT_USERNAME", ""),
                      feedback_admin_chat_id=getattr(self.env, "FEEDBACK_ADMIN_CHAT_ID", "")).handle(update)
        except Exception as error:
            # Never log payloads, tokens, or exception messages containing HTTP URLs.
            print(f"Webhook processing failed: {type(error).__name__}")
            return Response("Temporary failure", status=503)
        return Response("OK")

    async def scheduled(self, controller, env, ctx):
        if str(getattr(self.env, "MAINTENANCE_MODE", "0")).lower() in ("1", "true"):
            return
        store = Store(D1(self.env.DB))
        if getattr(controller, "cron", "") != "*/5 * * * *":
            await store.cleanup()
        token = getattr(self.env, "TELEGRAM_BOT_TOKEN", "")
        await Bot(store, Telegram(token), feedback_admin_chat_id=getattr(
            self.env, "FEEDBACK_ADMIN_CHAT_ID", "")).retry_feedback_notifications()
