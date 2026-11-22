"""One-command provisioning and activation. Tokens never appear in command arguments."""

import getpass
import json
import ipaddress
import os
from pathlib import Path
import re
import secrets
import shutil
import socket
import sqlite3
import subprocess
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "wrangler.jsonc"
TEMPLATE = ROOT / "wrangler.example.jsonc"
STATE = ROOT / ".deployment.json"
USER_AGENT = "telegram-shopping-list-deployer/1.0"


class TelegramDNSFailure(RuntimeError):
    pass


def load_environment():
    # Import dynamically so editors that do not use the project's uv environment
    # do not report a false unresolved-import diagnostic.
    from importlib import import_module
    load_dotenv = import_module("dotenv").load_dotenv
    load_dotenv(ROOT / ".env", override=False, encoding="utf-8-sig")
    # Accept the user's existing key as well as the standard deployment name.
    token = os.environ.get("telegram_token") or os.environ.get("TELEGRAM_TOKEN")
    if token:
        os.environ.setdefault("TELEGRAM_BOT_TOKEN", token)


def redact_output(output, input_text=None):
    values = [value for key, value in os.environ.items()
              if value and re.search(r"TOKEN|SECRET|PASSWORD|API_KEY", key, re.I)]
    if input_text:
        try:
            values.extend(value for value in json.loads(input_text).values() if isinstance(value, str))
        except (ValueError, AttributeError):
            pass
    for value in sorted(values, key=len, reverse=True):
        output = output.replace(value, "[REDACTED]")
    return re.sub(r"\d{5,}:[A-Za-z0-9_-]{20,}", "[REDACTED]", output)


def wrangler(*args, input_text=None, capture=False, check=True):
    environment = dict(os.environ)
    if args[0] != "login":
        environment["CI"] = "true"
    command = (["uv", "run", "pywrangler", *args] if args[0] == "deploy" else
               ["node", str(ROOT / "node_modules" / "wrangler" / "bin" / "wrangler.js"), *args])
    result = subprocess.run(
        command, cwd=ROOT, input=input_text,
        text=True, encoding="utf-8", errors="replace",
        stdout=subprocess.PIPE if capture else None,
        stderr=subprocess.STDOUT if capture else None, env=environment,
    )
    if check and result.returncode:
        if capture:
            print(redact_output(result.stdout or "", input_text))
        if "10034" in (result.stdout or ""):
            raise RuntimeError("Cloudflare requires email verification. Open My Profile in Cloudflare, "
                               "verify your email, then rerun this script. Your saved .env token will be reused.")
        raise RuntimeError(f"Cloudflare command failed: {' '.join(args)}")
    return result


def telegram(token, method, payload=None):
    request = Request(f"https://api.telegram.org/bot{token}/{method}",
                      data=json.dumps(payload or {}).encode(),
                      headers={"Content-Type": "application/json", "User-Agent": USER_AGENT})
    for attempt in range(3):
        try:
            with urlopen(request, timeout=30) as response:
                body = json.load(response)
            break
        except HTTPError as error:
            if error.code == 429 and attempt < 2:
                try:
                    delay = int(json.load(error).get("parameters", {}).get("retry_after", 1))
                except (ValueError, TypeError):
                    delay = 1
                if 0 < delay <= 30:
                    time.sleep(delay)
                    continue
            if method == "setWebhook" and error.code == 400:
                try:
                    description = json.load(error).get("description", "").lower()
                except (ValueError, TypeError):
                    description = ""
                if "failed to resolve host" in description:
                    raise TelegramDNSFailure("Telegram could not resolve the Worker hostname.") from None
            raise RuntimeError(f"Telegram {method} failed; check your bot token and connection.") from None
        except (URLError, TimeoutError):
            # urllib's exception text can include the token-bearing URL.
            raise RuntimeError(f"Telegram {method} failed; check your bot token and connection.") from None
    if not body.get("ok"):
        raise RuntimeError(f"Telegram {method} failed.")
    return body["result"]


def upload_secrets(values):
    content = json.dumps(values)
    result = wrangler("secret", "bulk", input_text=content, capture=True, check=False)
    if not result.returncode:
        return
    if "10000" in (result.stdout or ""):
        # Some OAuth accounts can update individual secrets while the bulk API
        # rejects authentication. Keep both paths on stdin and redact failures.
        print("Cloudflare rejected bulk settings; using individual secret uploads...")
        for name, value in values.items():
            wrangler("secret", "put", name, input_text=value, capture=True)
        return
    print(redact_output(result.stdout or "", content))
    raise RuntimeError("Cloudflare command failed: secret bulk")


def save_config(config):
    CONFIG.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")


def load_config():
    source = CONFIG if CONFIG.is_file() else TEMPLATE
    return json.loads(source.read_text(encoding="utf-8"))


def remote_rows(sql):
    for attempt in range(3):
        result = wrangler('d1', 'execute', 'DB', '--remote', '--command', sql, '--json', capture=True, check=False)
        if not result.returncode:
            return json.loads(result.stdout)[0]['results']
        if attempt<2 and any(code in (result.stdout or '') for code in ('7403','10000','429')):
            time.sleep(1)
            continue
        print(redact_output(result.stdout or ''))
        raise RuntimeError('Cloudflare database inspection failed; no migration should proceed without it.')


def feature_schema_pending():
    return not remote_rows("SELECT name FROM sqlite_master WHERE type='trigger' AND name='apply_list_operation' "
                           "AND instr(sql,'pending_invite')>0")


def verify_maintenance(url):
    for attempt in range(8):
        try:
            with urlopen(Request(url+'/healthz',headers={'User-Agent': USER_AGENT}),timeout=15) as response:
                body=json.load(response)
        except HTTPError as error:
            body=json.load(error) if error.code==503 else {}
        except (URLError, TimeoutError, ValueError):
            body={}
        if body.get('maintenance') is True:
            return
        if attempt<7:
            time.sleep(2)
    raise RuntimeError('The maintenance Worker was not confirmed. Database migration has not started.')


def backup_before_lists():
    stats=remote_rows('SELECT count(*) AS items,coalesce(sum(id),0) AS ids,coalesce(sum(created_at),0) AS created,'
                     'coalesce(sum(completed_at),0) AS completed FROM items')[0]
    if stats['items']>50000:
        raise RuntimeError('This database needs a resumable migration. Maintenance remains enabled; do not run a bulk backfill.')
    folder=ROOT/'.cache'/'backups'
    folder.mkdir(parents=True,exist_ok=True)
    # Prune private exports older than seven days on subsequent deployments. Never traverse
    # outside this dedicated folder or remove any other kind of file.
    for old in folder.glob('feature001-*.sql'):
        if old.is_file() and old.resolve().parent==folder.resolve() and old.stat().st_mtime<time.time()-604800:
            old.unlink()
    path=folder/('feature001-'+str(int(time.time()))+'.sql')
    wrangler('d1','export','DB','--remote','--output',str(path),capture=True)
    conn=sqlite3.connect(':memory:')
    try:
        conn.executescript(path.read_text(encoding='utf-8-sig'))
        restored=conn.execute('SELECT count(*),coalesce(sum(id),0),coalesce(sum(created_at),0),coalesce(sum(completed_at),0) FROM items').fetchone()
        if restored!=tuple(stats[key] for key in ('items','ids','created','completed')):
            raise RuntimeError('Recovery export verification failed. Migration has not started.')
    finally:
        conn.close()
    print('Private recovery export restored successfully in a local verification database.')
    return stats


def verify_list_migration(before):
    after=remote_rows('SELECT count(*) AS items,coalesce(sum(id),0) AS ids,coalesce(sum(created_at),0) AS created,'
                     'coalesce(sum(completed_at),0) AS completed FROM items')[0]
    checks=remote_rows('SELECT '
        '(SELECT count(*) FROM items i LEFT JOIN shopping_lists l ON l.id=i.list_id WHERE l.id IS NULL) AS missing_lists,'
        '(SELECT count(*) FROM shopping_lists l LEFT JOIN list_members m ON m.list_id=l.id AND m.user_id=l.owner_user_id '
        'WHERE l.deleted_at IS NULL AND m.user_id IS NULL) AS missing_owners,'
        '(SELECT count(*) FROM bot_users u LEFT JOIN list_members m ON m.user_id=u.user_id AND m.list_id=u.active_list_id '
        'WHERE u.active_list_id IS NOT NULL AND m.user_id IS NULL) AS invalid_active')[0]
    if after!=before or any(checks.values()) or remote_rows('PRAGMA foreign_key_check'):
        raise RuntimeError('List migration integrity check failed. Maintenance remains enabled.')
    print('List migration verified: item identifiers, timestamps, ownership and references preserved.')


def activate(token, url, secret):
    # Wait for the deployed secrets and database to be available before routing updates.
    for attempt in range(12):
        try:
            request = Request(url + "/healthz", headers={"User-Agent": USER_AGENT})
            with urlopen(request, timeout=15) as response:
                if json.load(response).get("ok"):
                    break
        except (HTTPError, URLError, TimeoutError):
            pass
        time.sleep(3)
    else:
        raise RuntimeError("Worker health check failed. Webhook has not been changed.")
    # Exercise authentication and D1 on the deployed Free-plan runtime without
    # sending a message or modifying anybody's list. Telegram update IDs are positive.
    request = Request(url + "/webhook", data=json.dumps({
        "update_id": -secrets.randbelow(2**31) - 1,
    }).encode(), headers={"Content-Type": "application/json", "User-Agent": USER_AGENT,
                         "X-Telegram-Bot-Api-Secret-Token": secret})
    for attempt in range(6):
        try:
            with urlopen(request, timeout=30) as response:
                if response.read() != b"OK":
                    raise RuntimeError("Unexpected Worker response.")
            break
        except (HTTPError, URLError, TimeoutError, RuntimeError):
            if attempt == 5:
                raise RuntimeError("Authenticated Worker check failed. Webhook has not been changed.") from None
            time.sleep(2)
    telegram(token, "setMyCommands", {"commands": [
        {"command": "list", "description": "Show your shopping list"},
        {"command": "lists", "description": "Choose your active shopping list"},
        {"command": "newlist", "description": "Create a named shopping list"},
        {"command": "manage", "description": "Rename, share, or manage this list"},
        {"command": "current", "description": "Show your current shopping list"},
        {"command": "pin", "description": "Restore the current-list indicator"},
        {"command": "settings", "description": "Control automatic list sharing"},
        {"command": "add", "description": "Add items (or just send a message)"},
        {"command": "feedback", "description": "Share feedback or suggest a feature"},
        {"command": "help", "description": "How to use the shopping list"},
    ]})
    telegram(token, "setMyDescription", {"description":
        "Remember it. Add it. Buy it. Send shopping items anytime, then tap them off your list at the store."})
    webhook = {"url": url + "/webhook", "secret_token": secret,
               "allowed_updates": ["message", "callback_query"], "max_connections": 1}
    try:
        telegram(token, "setWebhook", webhook)
    except TelegramDNSFailure:
        # Telegram supports an explicit destination IP while retaining the HTTPS
        # hostname. Resolve it fresh each deployment; never hard-code an edge IP.
        address = socket.getaddrinfo(urlsplit(url).hostname, 443, socket.AF_INET, socket.SOCK_STREAM)[0][4][0]
        if not ipaddress.ip_address(address).is_global:
            raise RuntimeError("Worker DNS did not resolve to a public address.") from None
        telegram(token, "setWebhook", {**webhook, "ip_address": address})
        print("Telegram DNS lookup failed; registered the webhook using its current public IP.")
    info = telegram(token, "getWebhookInfo")
    if info["url"] != url + "/webhook":
        raise RuntimeError("Telegram did not register the expected webhook.")


def deploy_video_site():
    """Deploy the independent Free video site without invoking bot setup."""
    local_uv = ROOT / ".cache" / "uv-cli" / "bin"
    if (local_uv / "uv.exe").exists():
        os.environ["PATH"] = str(local_uv) + os.pathsep + os.environ.get("PATH", "")
    os.environ.setdefault("UV_CACHE_DIR", str(ROOT / ".cache" / "uv"))
    load_environment()
    os.environ.setdefault("WRANGLER_SEND_METRICS", "false")
    os.environ.setdefault("WRANGLER_LOG_PATH", str(ROOT / ".cache" / "wrangler-logs"))
    video = ROOT / "video-site" / "public" / "video.mp4"
    if not video.is_file() or not 0 < video.stat().st_size < 25 * 1024 * 1024:
        raise RuntimeError("Place a nonempty MP4 smaller than 25 MiB at video-site/public/video.mp4.")
    if not (video.parent / "poster.jpg").is_file():
        raise RuntimeError("Create video-site/public/poster.jpg before deploying the player.")
    command = ["node", str(ROOT / "node_modules" / "wrangler" / "bin" / "wrangler.js"),
               "deploy", "--config", str(ROOT / "video-site" / "wrangler.json"),
               "--var", f"VIDEO_BYTES:{video.stat().st_size}"]
    result = subprocess.run(command, cwd=ROOT, env={**os.environ, "CI": "true"},
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, encoding="utf-8", errors="replace")
    print(redact_output(result.stdout or ""))
    if result.returncode:
        raise RuntimeError("Video deployment failed; bot setup was not invoked.")


def main():
    os.chdir(ROOT)
    os.environ.setdefault("UV_CACHE_DIR", str(ROOT / ".cache" / "uv"))
    os.environ.setdefault("npm_config_cache", str(ROOT / ".cache" / "npm"))
    os.environ.setdefault("WRANGLER_SEND_METRICS", "false")
    os.environ.setdefault("WRANGLER_LOG_PATH", str(ROOT / ".cache" / "wrangler-logs"))
    # Wrangler and pywrangler emit Unicode even when launched from Windows pipes.
    os.environ["PYTHONIOENCODING"] = "utf-8"
    local_uv = ROOT / ".cache" / "uv-cli" / "bin"
    if (local_uv / "uv.exe").exists():
        os.environ["PATH"] = str(local_uv) + os.pathsep + os.environ["PATH"]
    if not shutil.which("uv") or not shutil.which("node"):
        raise RuntimeError("Install uv 0.12.3 or newer and Node.js 22 or newer, then run this script again.")
    if not (ROOT / "node_modules" / "wrangler" / "bin" / "wrangler.js").exists():
        raise RuntimeError("Run npm ci and uv sync --locked in this folder first.")
    load_environment()
    feedback_admin = os.environ.get("FEEDBACK_ADMIN_CHAT_ID", "").strip()
    if feedback_admin and (not feedback_admin.isascii() or not feedback_admin.isdigit()
                           or not 0 < int(feedback_admin) <= 2**52 - 1):
        raise RuntimeError("FEEDBACK_ADMIN_CHAT_ID must be a positive numeric Telegram private chat ID.")
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        if not sys.stdin.isatty():
            raise RuntimeError("Set telegram_token or TELEGRAM_BOT_TOKEN in .env first.")
        token = getpass.getpass("Paste the @BotFather bot token (hidden): ").strip()
    bot = telegram(token, "getMe")
    print(f"Deploying @{bot['username']} on Cloudflare's free tier.")
    config = load_config()
    if feedback_admin:
        crons = config.setdefault("triggers", {}).setdefault("crons", [])
        if "*/5 * * * *" not in crons:
            crons.append("*/5 * * * *")
    # Use this bot's ID to avoid overwriting another bot's Worker or database.
    if config["name"] == "telegram-shopping-list":
        config["name"] += f"-{bot['id']}"
    if config["d1_databases"][0]["database_name"] == "telegram-shopping-list":
        config["d1_databases"][0]["database_name"] += f"-{bot['id']}"
    allowed = os.environ.get("ALLOWED_USER_IDS", config["vars"].get("ALLOWED_USER_IDS", ""))
    if allowed and not re.fullmatch(r"\s*\d+(\s*,\s*\d+)*\s*", allowed):
        raise RuntimeError("ALLOWED_USER_IDS must contain comma-separated numeric Telegram user IDs.")
    config["vars"]["ALLOWED_USER_IDS"] = allowed
    config["vars"]["BOT_USERNAME"] = bot['username']
    who = wrangler("whoami", capture=True, check=False)
    if any(text in (who.stdout or "").lower() for text in ("not logged in", "not authenticated")) or who.returncode:
        print("Cloudflare needs your login. Complete the browser login that opens.")
        wrangler("login")
        who = wrangler("whoami", capture=True)
    account_id = os.environ.get("CLOUDFLARE_ACCOUNT_ID") or config.get("account_id")
    if not account_id:
        accounts = set(re.findall(r"\b[a-f0-9]{32}\b", who.stdout or ""))
        if len(accounts) != 1:
            raise RuntimeError("Set CLOUDFLARE_ACCOUNT_ID to your account ID; multiple or no accounts were found.")
        account_id = accounts.pop()
    config["account_id"] = account_id
    save_config(config)
    print("Preparing the persistent shopping-list database...")
    database = config["d1_databases"][0]
    created_database = False
    if database["database_id"] == "00000000-0000-0000-0000-000000000000":
        listed = wrangler("d1", "list", "--json", capture=True)
        existing = next((db for db in json.loads(listed.stdout)
                         if db["name"] == database["database_name"]), None)
        if existing:
            database["database_id"] = existing["uuid"]
        else:
            created = wrangler("d1", "create", database["database_name"], "--location", "wnam", capture=True)
            match = re.search(r'[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}', created.stdout)
            if not match:
                raise RuntimeError("Could not read the new D1 ID. Set database_id in wrangler.jsonc and rerun.")
            database["database_id"] = match.group(0)
            created_database = True
        save_config(config)
    cutover = not created_database and feature_schema_pending()
    if cutover:
        print('Preparing a controlled list migration. Requests will be retried during maintenance.')
        upload_secrets({'MAINTENANCE_MODE': '1'})
    else:
        wrangler("d1", "migrations", "apply", "DB", "--remote")
    # Create the actual Worker first. Secret bulk otherwise tries to bootstrap an
    # empty draft Worker, which can fail before reporting useful diagnostics.
    # Wrangler preserves secrets on subsequent code deployments.
    print("Building and deploying the Python Worker...")
    deployed = wrangler("deploy", capture=True)
    urls = re.findall(r"https://[a-zA-Z0-9.-]+\.workers\.dev", deployed.stdout)
    if not urls:
        raise RuntimeError("No workers.dev URL found. Enable the workers.dev subdomain in Cloudflare and rerun.")
    url = urls[-1]
    if cutover:
        verify_maintenance(url)
        before = backup_before_lists()
        wrangler('d1', 'migrations', 'apply', 'DB', '--remote')
        verify_list_migration(before)
    secret = os.environ.get("WEBHOOK_SECRET") or secrets.token_urlsafe(32)
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,256}", secret):
        raise RuntimeError("WEBHOOK_SECRET must use letters, digits, underscores or hyphens (1–256 characters).")
    print("Uploading bot secrets to Cloudflare...")
    worker_secrets = {
        "TELEGRAM_BOT_TOKEN": token, "WEBHOOK_SECRET": secret,
    }
    if "FEEDBACK_ADMIN_CHAT_ID" in os.environ:
        worker_secrets["FEEDBACK_ADMIN_CHAT_ID"] = feedback_admin
    worker_secrets['MAINTENANCE_MODE'] = '0'  # Release maintenance after all other individual uploads.
    upload_secrets(worker_secrets)
    STATE.write_text(json.dumps({"url": url, "bot_username": bot["username"]}, indent=2) + "\n", encoding="utf-8")
    print("Checking Worker health and connecting Telegram...")
    activate(token, url, secret)
    print(f"Ready: https://t.me/{bot['username']}")
    print("Open the bot, press Start, and send milk, eggs, bread.")


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
    try:
        if sys.argv[1:] == ["--video-site"]:
            deploy_video_site()
        elif sys.argv[1:]:
            raise RuntimeError("Usage: python scripts/deploy.py [--video-site]")
        else:
            main()
    except ModuleNotFoundError as error:
        if error.name != "dotenv":
            raise
        # Running with global Python or .venv-workers should work too: relaunch
        # using the project's locked CLI dependencies, without prompting again.
        sys.exit(subprocess.run(["uv", "run", "--locked", "python", str(Path(__file__).resolve()), *sys.argv[1:]], cwd=ROOT).returncode)
    except (RuntimeError, OSError, ValueError) as error:
        print(f"Setup stopped: {error}", file=sys.stderr)
        sys.exit(1)
