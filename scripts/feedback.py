"""Read feedback privately using Cloudflare credentials; never expose it through the bot."""
import argparse
from datetime import datetime, timezone
import json
import os
import subprocess
import sys

from deploy import ROOT, load_environment, wrangler


def feedback_query(limit, before=None):
    if not 1 <= limit <= 100 or (before is not None and not 1 <= before <= 9223372036854775807):
        raise ValueError("Use a limit of 1–100 and a positive before ID.")
    # Values are validated integers. Message text never enters the query string.
    cursor = f" AND id < {before}" if before is not None else ""
    return ("SELECT id, body, created_at FROM feedback "
            "WHERE created_at >= unixepoch() - 2592000" + cursor +
            f" ORDER BY id DESC LIMIT {limit}")


def main():
    parser = argparse.ArgumentParser(description="Read recent feedback (Cloudflare account access required).")
    parser.add_argument("--limit", type=int, default=20, help="Number of submissions, 1–100 (default 20)")
    parser.add_argument("--before", type=int, help="Read older records before this feedback ID")
    args = parser.parse_args()
    query = feedback_query(args.limit, args.before)
    load_environment()
    os.environ.setdefault("WRANGLER_SEND_METRICS", "false")
    os.environ.setdefault("WRANGLER_LOG_PATH", str(ROOT / ".cache" / "wrangler-logs"))
    result = wrangler("d1", "execute", "DB", "--remote", "--command", query, "--json", capture=True)
    rows = json.loads(result.stdout)[0]["results"]
    if not rows:
        print("No feedback in this page. Feedback is retained for 30 days.")
    for row in rows:
        created = datetime.fromtimestamp(row["created_at"], timezone.utc).isoformat()
        print(f"\n#{row['id']} · {created}\n{row['body']}")
    if rows:
        print(f"\nFor older submissions: python scripts/feedback.py --before {rows[-1]['id']}")


if __name__ == "__main__":
    local_uv = ROOT / ".cache" / "uv-cli" / "bin"
    if (local_uv / "uv.exe").exists():
        os.environ["PATH"] = str(local_uv) + os.pathsep + os.environ.get("PATH", "")
    os.environ.setdefault("UV_CACHE_DIR", str(ROOT / ".cache" / "uv"))
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    try:
        main()
    except ModuleNotFoundError as error:
        if error.name != "dotenv":
            raise
        sys.exit(subprocess.run(["uv", "run", "--locked", "python", str(ROOT / "scripts" / "feedback.py"),
                                 *sys.argv[1:]], cwd=ROOT).returncode)
    except (OSError, RuntimeError, ValueError) as error:
        print(f"Feedback reader stopped: {error}", file=sys.stderr)
        sys.exit(1)
