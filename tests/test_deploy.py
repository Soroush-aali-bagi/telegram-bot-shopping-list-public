import importlib.util
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import MagicMock, patch

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "deploy.py"
spec = importlib.util.spec_from_file_location("deploy", SCRIPT)
deploy = importlib.util.module_from_spec(spec)
spec.loader.exec_module(deploy)


class DeploymentTests(unittest.TestCase):
    def test_secret_goes_through_stdin_not_command_arguments(self):
        with patch.object(deploy.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, "")) as run:
            deploy.wrangler("secret", "bulk", input_text='{"token":"private-test-value"}', capture=True)
        args, kwargs = run.call_args
        self.assertNotIn("private-test-value", " ".join(args[0]))
        self.assertIn("private-test-value", kwargs["input"])
        self.assertEqual(kwargs["env"]["CI"], "true")

    def test_health_failure_does_not_change_webhook(self):
        with patch.object(deploy, "urlopen", side_effect=deploy.URLError("offline")), \
             patch.object(deploy.time, "sleep"), patch.object(deploy, "telegram") as telegram:
            with self.assertRaisesRegex(RuntimeError, "Webhook has not been changed"):
                deploy.activate("private-test-value", "https://bot.example.workers.dev", "secret")
            telegram.assert_not_called()

    def test_activation_checks_live_worker_before_registering_telegram(self):
        url = "https://bot.example.workers.dev"
        health = MagicMock()
        health.__enter__.return_value.read.return_value = b'{"ok":true}'
        worker = MagicMock()
        worker.__enter__.return_value.read.return_value = b'OK'
        with patch.object(deploy, "urlopen", side_effect=[health, worker]) as request, \
             patch.object(deploy, "telegram", return_value={"url": url + "/webhook"}) as telegram:
            deploy.activate("private-test-value", url, "test-secret")
        health_request = request.call_args_list[0][0][0]
        webhook_request = request.call_args_list[1][0][0]
        self.assertEqual(health_request.get_header("User-agent"), deploy.USER_AGENT)
        self.assertEqual(webhook_request.get_header("X-telegram-bot-api-secret-token"), "test-secret")
        self.assertLess(json.loads(webhook_request.data)["update_id"], 0)
        self.assertIn("setWebhook", [call.args[1] for call in telegram.call_args_list])

    def test_initial_deployment_logs_in_and_provisions_bot_specific_resources(self):
        config = json.loads(deploy.TEMPLATE.read_text())
        config["name"] = "telegram-shopping-list"
        config.pop("account_id", None)
        config["d1_databases"][0].update(database_name="telegram-shopping-list",
            database_id="00000000-0000-0000-0000-000000000000")
        fake_config = MagicMock()
        fake_config.read_text.return_value = json.dumps(config)
        commands = []

        def wrangler(*args, **kwargs):
            commands.append(args)
            if args == ("whoami",):
                output = ("You are not authenticated." if commands.count(args) == 1 else "a" * 32)
            elif args == ("d1", "list", "--json"):
                output = "[]"
            elif args[:2] == ("d1", "create"):
                output = '"database_id": "22222222-2222-2222-2222-222222222222"'
            elif args == ("deploy",):
                output = "Deployed https://bot.example.workers.dev"
            else:
                output = ""
            return subprocess.CompletedProcess([], 0, output)

        with patch.dict(os.environ, {"TELEGRAM_BOT_TOKEN": "private-test-value", "PATH": os.environ.get("PATH", "")}, clear=True), \
             patch.object(deploy, "CONFIG", fake_config), patch.object(deploy, "STATE", MagicMock()), \
             patch.object(deploy, "load_environment"), \
             patch.object(deploy, "wrangler", side_effect=wrangler), \
             patch.object(deploy, "telegram", return_value={"username": "test_bot", "id": 12345}), \
             patch.object(deploy, "activate") as activate, patch.object(deploy.shutil, "which", return_value="tool"), \
             patch("builtins.print"):
            deploy.main()
        self.assertIn(("login",), commands)
        self.assertIn(("d1", "create", "telegram-shopping-list-12345", "--location", "wnam"), commands)
        saved = json.loads(fake_config.write_text.call_args[0][0])
        self.assertEqual(saved["name"], "telegram-shopping-list-12345")
        self.assertEqual(saved["d1_databases"][0]["database_id"], "22222222-2222-2222-2222-222222222222")
        activate.assert_called_once()
        self.assertLess(commands.index(("deploy",)), commands.index(("secret", "bulk")))

    def test_dotenv_accepts_existing_lowercase_token_without_overriding_environment(self):
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, ".env").write_text('telegram_token="local-test-token"\n', encoding="utf-8")
            with patch.object(deploy, "ROOT", Path(folder)), patch.dict(os.environ, {}, clear=True):
                deploy.load_environment()
                self.assertEqual(os.environ["TELEGRAM_BOT_TOKEN"], "local-test-token")
            with patch.object(deploy, "ROOT", Path(folder)), \
                 patch.dict(os.environ, {"TELEGRAM_BOT_TOKEN": "environment-test-token"}, clear=True):
                deploy.load_environment()
                self.assertEqual(os.environ["TELEGRAM_BOT_TOKEN"], "environment-test-token")

    def test_secret_upload_failure_displays_redacted_diagnostics(self):
        result = subprocess.CompletedProcess([], 1, "Upload failed: private-test-value other-secret")
        with patch.object(deploy.subprocess, "run", return_value=result), \
             patch.dict(os.environ, {"telegram_token": "private-test-value"}), \
             patch("builtins.print") as output:
            with self.assertRaises(RuntimeError):
                deploy.wrangler("secret", "bulk", input_text='{"WEBHOOK_SECRET":"other-secret"}', capture=True)
        self.assertEqual(output.call_args[0][0], "Upload failed: [REDACTED] [REDACTED]")

    def test_unverified_cloudflare_email_has_actionable_error(self):
        result = subprocess.CompletedProcess([], 1, "Verify your email [code: 10034]")
        with patch.object(deploy.subprocess, "run", return_value=result), patch("builtins.print"):
            with self.assertRaisesRegex(RuntimeError, "Cloudflare requires email verification"):
                deploy.wrangler("deploy", capture=True)

    def test_fresh_clone_uses_template_and_existing_deployment_uses_local_config(self):
        with tempfile.TemporaryDirectory() as folder:
            config_path = Path(folder, "wrangler.jsonc")
            with patch.object(deploy, "CONFIG", config_path):
                self.assertEqual(deploy.load_config()["name"], "telegram-shopping-list")
                config_path.write_text('{"name":"existing-deployment"}', encoding="utf-8")
                self.assertEqual(deploy.load_config()["name"], "existing-deployment")

    def test_telegram_errors_do_not_echo_token_url(self):
        error = deploy.URLError("https://api.telegram.org/botprivate-test-value/getMe")
        with patch.object(deploy, "urlopen", side_effect=error):
            with self.assertRaises(RuntimeError) as caught:
                deploy.telegram("private-test-value", "getMe")
        self.assertNotIn("private-test-value", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
