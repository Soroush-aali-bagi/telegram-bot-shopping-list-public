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
    for source in (ROOT / "src").glob("*.py"):
        shutil.copy2(source, STAGE / "src" / source.name)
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
                      "ALLOWED_USER_IDS": "", "FEEDBACK_ADMIN_CHAT_ID": "999", "BOT_USERNAME": "integration_bot"}
    (STAGE / "wrangler.jsonc").write_text(json.dumps(config), encoding="utf-8")
    environment = dict(os.environ, WRANGLER_SEND_METRICS="false", CI="true",
                       WRANGLER_LOG_PATH=str(STAGE / "wrangler-logs"))
    command = ["node", str(ROOT / "node_modules" / "wrangler" / "bin" / "wrangler.js")]
    # Reset only the disposable fixture database via SQL; never touch the production database.
    sql = "".join("DROP TABLE IF EXISTS " + name + ";\n" for name in ("items", "mutation_receipts", "list_invites", "list_members", "shopping_lists", "bot_users", "delivered_updates", "feedback"))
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
            def send(update):
                status, body = http("/webhook", update)
                assert status == 200, (status, body)

            def calls():
                return json.loads(http("/__test/calls")[1])

            def panel():
                return next(c["payload"] for c in reversed(calls()) if "Shopping list:" in c["payload"].get("text", ""))

            def find_button(payload, label):
                return next(b["callback_data"] for row in payload["reply_markup"]["inline_keyboard"] for b in row if label in b["text"])

            send(message(1, "milk, eggs"))
            assert any(c['method']=='pinChatMessage' for c in calls())
            send(message(2, "/list"))
            assert "2 items" in panel()["text"]
            old_button=find_button(panel(), "milk")
            send(callback(3, old_button))
            assert "1 item" in panel()["text"]
            send(callback(4, find_button(panel(), "Undo")))
            assert "2 items" in panel()["text"]
            send(message(5, "/list", 456))
            assert "Create your first" in calls()[-1]["payload"]["text"]
            count=len(calls())
            send(message(1, "milk, eggs"))
            assert len(calls())==count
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
            assert http('/__test/delete-status')[0]==200
            pins=sum(c['method']=='pinChatMessage' for c in calls())
            send(message(16, "/newlist Travel"))
            assert sum(c['method']=='pinChatMessage' for c in calls())==pins+1
            send(callback(17, old_button))
            assert "another list" in calls()[-1]["payload"]["text"]
            send(message(18, "/lists"))
            send(callback(19, find_button(calls()[-1]["payload"], "My shopping list")))
            send(message(20, "/newlist Personal", user=456))
            send(message(21, "/share"))
            picker=calls()[-1]["payload"]["reply_markup"]["keyboard"][0][0]["request_users"]
            selection=message(22,None)
            selection['message']['users_shared']={'request_id':picker['request_id'],'users':[{'user_id':456,'first_name':'Partner'}]}
            send(selection)
            send(callback(23,find_button(calls()[-1]['payload'],'Confirm')))
            send(message(24,'/lists',user=456))
            send(callback(25,find_button(calls()[-1]['payload'],'My shopping list'),user=456))
            send(message(26,'/list',user=456))
            assert '2 items' in panel()['text']
            count=len(calls())
            send(message(27,'bread',user=456))
            assert not any(c['payload'].get('chat_id')==123 for c in calls()[count:])
            send(message(28,'/list'))
            assert '3 items' in panel()['text']
            shared_button=find_button(panel(),'milk')
            send(message(29,'/manage'))
            send(callback(30,find_button(calls()[-1]['payload'],'Remove')))
            send(callback(31,find_button(calls()[-1]['payload'],'Confirm')))
            send(callback(32,shared_button,user=456))
            assert 'no longer have access' in calls()[-1]['payload']['text']
            send(message(33,'/list',user=456))
            assert 'Personal' in panel()['text'] and '0 items' in panel()['text']
            send(callback(34,'done:1:0'))
            assert 'outdated' in calls()[-1]['payload']['text']
            send(message(35,'/share'))
            picker=calls()[-1]['payload']['reply_markup']['keyboard'][0][0]['request_users']
            selection=message(36,None)
            selection['message']['users_shared']={'request_id':picker['request_id'],'users':[{'user_id':789,'first_name':'New partner'}]}
            send(selection)
            send(callback(37,find_button(calls()[-1]['payload'],'Confirm')))
            invitation=calls()[-1]['payload']['text'].split('start=')[1]
            send(message(38,'/start '+invitation,user=888))
            assert 'invitation is unavailable' in calls()[-1]['payload']['text']
            send(message(39,'/start '+invitation,user=789))
            send(message(40,'/deletelist'))
            send(callback(41,find_button(calls()[-1]['payload'],'Confirm')))
            send(message(42,'/list',user=789))
            assert 'Create your first' in calls()[-1]['payload']['text']
            status, body = http("/cdn-cgi/local/scheduled")
            assert status == 200, (status, body)
            print("PASS: actual Python Worker + D1 + Telegram HTTP adapter (mocked outbound only).")
            print("Verified health, authentication, shopping, named lists, pins, direct sharing, targeted invitations, revocation, deletion, feedback, retries and cron.")
        finally:
            if os.name == "nt":
                subprocess.run(["taskkill", "/PID", str(server.pid), "/T", "/F"],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            else:
                server.terminate()
            server.wait(timeout=15)


if __name__ == "__main__":
    main()
