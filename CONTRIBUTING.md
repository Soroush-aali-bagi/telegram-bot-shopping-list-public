# Contributing

Install Python 3.12+, Node.js 22+, and uv 0.12.3+. From the repository root, run `npm ci` and `uv sync --locked`. The unit tests use local fixtures and require no Telegram or Cloudflare credentials.

```powershell
uv run python -m unittest discover -s tests -v
```

For changes affecting the Worker runtime, copy `wrangler.example.jsonc` to `wrangler.jsonc` if you have no local configuration, then build the Worker and run the [local integration fixture](tests/integration/README.md).

```powershell
uv run pywrangler deploy --dry-run
python tests/integration/run.py
```

Open a GitHub issue for bugs and feature ideas. Include the bot command or setup step, what you expected, and what happened. Use made-up groceries and test accounts when sharing examples. Keep API tokens, webhook secrets, Telegram chat IDs, private lists, feedback, and database exports out of issues and pull requests.

Keep pull requests focused. Describe the behavior change and the checks you ran. Follow [the project's engineering guidelines](AGENTS.md) for substantial features, database changes, and free-tier constraints.

Report security vulnerabilities through [GitHub private vulnerability reporting](https://github.com/Soroush-aali-bagi/telegram-bot-shopping-list-public/security/advisories/new) if enabled, or contact the maintainer privately through GitHub.
