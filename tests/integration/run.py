"""Verify production Python code inside workerd + real local D1, without credentials."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[2]
STAGE = ROOT / ".cache" / "integration"
BASE = "http://127.0.0.1:8797"
SECRET = "local-integration-secret"


def http(path, payload=None, secret=SECRET):
    headers = {"X-Telegram-Bot-Api-Secret-Token": secret}
    request = Request(BASE + path, data=json.dumps(payload).encode() if payload is not None else None,
                      headers=headers)
    try:
        with urlopen(request, timeout=30) as response:
            return response.status, response.read().decode()
    except HTTPError as error:
        return error.code, error.read().decode()


def message(update_id, text, user=123):
    return {"update_id": update_id, "message": {"message_id": update_id, "text": text,
        "chat": {"id": user, "type": "private"}, "from": {"id": user}}}


def callback(update_id, data, user=123):
    return {"update_id": update_id, "callback_query": {"id": str(update_id), "data": data,
        "from": {"id": user}, "message": {"message_id": 100, "chat": {"id": user, "type": "private"}}}}


def main():
    STAGE.mkdir(parents=True, exist_ok=True)
    (STAGE / "src").mkdir(exist_ok=True)
    for name in ("entry.py", "bot.py"):
        shutil.copy2(ROOT / "src" / name, STAGE / "src" / name)
    shutil.copy2(Path(__file__).with_name("fixture.py"), STAGE / "src" / "fixture.py")
    shutil.copytree(ROOT / "python_modules", STAGE / "python_modules", dirs_exist_ok=True)
    config = json.loads((ROOT / "wrangler.example.jsonc").read_text())
    config["name"] = "shopping-list-local-integration"
    config["main"] = "src/fixture.py"
    config.pop("account_id", None)
    config["d1_databases"][0]["database_id"] = "11111111-1111-1111-1111-111111111111"
    config["d1_databases"][0]["database_name"] = "shopping-list-integration"
    config["d1_databases"][0]["migrations_dir"] = str(ROOT / "migrations")
    config["vars"] = {"TELEGRAM_BOT_TOKEN": "123:local-test-token", "WEBHOOK_SECRET": SECRET,
                      "ALLOWED_USER_IDS": "", "FEEDBACK_ADMIN_CHAT_ID": "999"}
    (STAGE / "wrangler.jsonc").write_text(json.dumps(config), encoding="utf-8")
    environment = dict(os.environ, WRANGLER_SEND_METRICS="false", CI="true",
                       WRANGLER_LOG_PATH=str(STAGE / "wrangler-logs"))
    command = ["node", str(ROOT / "node_modules" / "wrangler" / "bin" / "wrangler.js")]
    # Reset only the disposable fixture database via SQL; never touch the production database.
    sql = "DROP TABLE IF EXISTS items; DROP TABLE IF EXISTS delivered_updates; DROP TABLE IF EXISTS feedback;\n"
    sql += "\n".join(path.read_text() for path in sorted((ROOT / "migrations").glob("*.sql")))
    (STAGE / "schema.sql").write_text(sql, encoding="utf-8")
    subprocess.run([*command, "d1", "execute", "DB", "--local", "--file", "schema.sql"],
                   cwd=STAGE, env=environment, check=True)
    log_path = STAGE / "runtime.log"
    with log_path.open("w", encoding="utf-8") as log:
        server = subprocess.Popen([*command, "dev", "--ip", "127.0.0.1", "--port", "8797"],
                                  cwd=STAGE, env=environment, stdout=log, stderr=subprocess.STDOUT)
        try:
            for _ in range(60):
                if server.poll() is not None:
                    raise RuntimeError("Local runtime exited; inspect .cache/integration/runtime.log")
                try:
                    if http("/healthz")[0] == 200:
                        break
                except (URLError, TimeoutError):
                    pass
                time.sleep(1)
            else:
                raise RuntimeError("Local runtime did not become healthy; inspect runtime.log")
            assert http("/webhook", message(1, "milk"), "wrong")[0] == 403
            assert http("/webhook")[0] == 405
            assert http("/webhook", {"message": {}})[0] == 400
            for update in (message(1, "milk, eggs"), message(2, "/list"), callback(3, "done:1:0"),
                           callback(4, "undo:1:0"), message(5, "/list", 456)):
                status, body = http("/webhook", update)
                assert status == 200, (status, body)
            calls = json.loads(http("/__test/calls")[1])
            assert "2 items" in calls[1]["payload"]["text"]
            assert "1 item" in calls[3]["payload"]["text"]
            assert "2 items" in calls[5]["payload"]["text"]
            assert "0 items" in calls[6]["payload"]["text"]
            assert http("/webhook", message(1, "milk, eggs"))[0] == 200
            assert len(json.loads(http("/__test/calls")[1])) == len(calls)
            assert http("/webhook", message(6, "/feedback"))[0] == 200
            prompt = json.loads(http("/__test/calls")[1])[-1]["payload"]
            assert prompt["reply_markup"]["force_reply"] is True
            response = message(7, "Add categories, please!\nGreat bot.")
            response["message"]["reply_to_message"] = {
                "message_id": 100, "text": prompt["text"], "date": int(time.time()),
                "from": {"id": 123, "is_bot": True}, "chat": {"id": 123, "type": "private"},
            }
            assert http("/webhook", response)[0] == 200
            feedback_calls = json.loads(http("/__test/calls")[1])
            assert "Thanks!" in feedback_calls[-1]["payload"]["text"]
            assert feedback_calls[-2]["payload"]["chat_id"] == 999
            assert "Add categories, please!" in feedback_calls[-2]["payload"]["text"]
            assert "31" not in prompt["text"]
            for i in range(8, 12):
                assert http("/webhook", message(i, "/feedback suggestion"))[0] == 200
            assert http("/webhook", message(12, "/feedback sixth"))[0] == 200
            assert "last 24 hours" in json.loads(http("/__test/calls")[1])[-1]["payload"]["text"]
            assert http("/webhook", message(13, "/feedback another user", user=456))[0] == 200
            assert "Thanks!" in json.loads(http("/__test/calls")[1])[-1]["payload"]["text"]
            count = len(json.loads(http("/__test/calls")[1]))
            assert http("/webhook", response)[0] == 200
            assert len(json.loads(http("/__test/calls")[1])) == count
            assert http("/webhook", message(14, "/list"))[0] == 200
            text = json.loads(http("/__test/calls")[1])[-1]["payload"]["text"]
            assert "2 items" in text and "suggestion" not in text
            assert http("/__test/fail-alert")[0] == 200
            assert http("/webhook", message(15, "/feedback retry this alert", user=456))[0] == 200
            assert "Thanks!" in json.loads(http("/__test/calls")[1])[-1]["payload"]["text"]
            assert http("/__test/retry-ready")[0] == 200
            assert http("/cdn-cgi/local/scheduled?cron=%2A%2F5%20%2A%20%2A%20%2A%20%2A")[0] == 200
            alert = json.loads(http("/__test/calls")[1])[-1]["payload"]
            assert alert["chat_id"] == 999 and "retry this alert" in alert["text"]
            status, body = http("/cdn-cgi/local/scheduled")
            assert status == 200, (status, body)
            print("PASS: actual Python Worker + D1 + Telegram HTTP adapter (mocked outbound only).")
            print("Verified health, authentication, shopping, feedback prompt/reply, limits, isolation, retries and cron.")
        finally:
            if os.name == "nt":
                subprocess.run(["taskkill", "/PID", str(server.pid), "/T", "/F"],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            else:
                server.terminate()
            server.wait(timeout=15)


if __name__ == "__main__":
    main()
