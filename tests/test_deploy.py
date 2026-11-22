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
    def test_video_deployment_is_separate_and_loads_existing_environment(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            public = root / 'video-site' / 'public'
            public.mkdir(parents=True)
            (public / 'video.mp4').write_bytes(b'mp4')
            (public / 'poster.jpg').write_bytes(b'jpg')
            result = subprocess.CompletedProcess([], 0, 'Video deployed')
            with patch.object(deploy, 'ROOT', root), \
                 patch.object(deploy, 'load_environment') as load, \
                 patch.object(deploy.subprocess, 'run', return_value=result) as run, \
                 patch.object(deploy, 'telegram') as telegram, \
                 patch.object(deploy, 'main') as bot_setup:
                deploy.deploy_video_site()
            load.assert_called_once_with()
            command = run.call_args.args[0]
            self.assertEqual(command[-5:], ['deploy', '--config', str(root / 'video-site' / 'wrangler.json'), '--var', 'VIDEO_BYTES:3'])
            self.assertEqual(run.call_args.kwargs['env']['CI'], 'true')
            telegram.assert_not_called()
            bot_setup.assert_not_called()

    def test_video_deployment_rejects_an_oversized_asset_before_upload(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            public = root / 'video-site' / 'public'
            public.mkdir(parents=True)
            with (public / 'video.mp4').open('wb') as video:
                video.truncate(25 * 1024 * 1024)
            with patch.object(deploy, 'ROOT', root), \
                 patch.object(deploy, 'load_environment'), \
                 patch.object(deploy.subprocess, 'run') as run:
                with self.assertRaisesRegex(RuntimeError, 'smaller than 25 MiB'):
                    deploy.deploy_video_site()
            run.assert_not_called()

    def test_maintenance_check_requires_explicit_new_worker_response(self):
        response=MagicMock()
        response.read.return_value=b'{"ok":false,"maintenance":true}'
        error=deploy.HTTPError('https://bot.example/healthz',503,'maintenance',{},response)
        with patch.object(deploy,'urlopen',side_effect=error):
            deploy.verify_maintenance('https://bot.example')

    def test_feature_migration_preflight_and_integrity_use_aggregates(self):
        result=subprocess.CompletedProcess([],0,'[{"results":[]}]')
        with patch.object(deploy,'wrangler',return_value=result) as run:
            self.assertTrue(deploy.feature_schema_pending())
        self.assertIn('sqlite_master',run.call_args.args[-2])

    def test_cutover_deploys_maintenance_before_migration_and_releases_after_verification(self):
        config=json.loads(deploy.TEMPLATE.read_text())
        config['account_id']='a'*32
        config['d1_databases'][0]['database_id']='22222222-2222-2222-2222-222222222222'
        events=[]
        def wrangler(*args,**kwargs):
            events.append(args)
            return subprocess.CompletedProcess([],0,'https://bot.example.workers.dev' if args==('deploy',) else '')
        def secrets(values):
            events.append(('settings',values['MAINTENANCE_MODE']))
        with patch.dict(os.environ,{'TELEGRAM_BOT_TOKEN':'test-token','PATH':os.environ.get('PATH','')},clear=True), \
             patch.object(deploy,'load_environment'),patch.object(deploy,'load_config',return_value=config), \
             patch.object(deploy,'save_config'),patch.object(deploy,'STATE',MagicMock()), \
             patch.object(deploy,'wrangler',side_effect=wrangler),patch.object(deploy,'upload_secrets',side_effect=secrets), \
             patch.object(deploy,'feature_schema_pending',return_value=True), \
             patch.object(deploy,'verify_maintenance',side_effect=lambda url:events.append(('maintenance_confirmed',))), \
             patch.object(deploy,'backup_before_lists',return_value={}), \
             patch.object(deploy,'verify_list_migration',side_effect=lambda before:events.append(('integrity_confirmed',))), \
             patch.object(deploy,'telegram',return_value={'username':'test_bot','id':123}), \
             patch.object(deploy,'activate'),patch.object(deploy.shutil,'which',return_value='tool'),patch('builtins.print'):
            deploy.main()
        self.assertLess(events.index(('settings','1')),events.index(('deploy',)))
        self.assertLess(events.index(('maintenance_confirmed',)),events.index(('d1','migrations','apply','DB','--remote')))
        self.assertLess(events.index(('integrity_confirmed',)),events.index(('settings','0')))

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

    def test_owner_recipient_is_a_secret_and_enables_bounded_retry_schedule(self):
        config = json.loads(deploy.TEMPLATE.read_text())
        config["account_id"] = "a" * 32
        config["d1_databases"][0]["database_id"] = "22222222-2222-2222-2222-222222222222"
        commands = []

        def wrangler(*args, **kwargs):
            commands.append((args, kwargs))
            output = "https://bot.example.workers.dev" if args == ("deploy",) else ""
            return subprocess.CompletedProcess([], 0, output)

        with patch.dict(os.environ, {"TELEGRAM_BOT_TOKEN": "test-token", "FEEDBACK_ADMIN_CHAT_ID": "999",
                                      "PATH": os.environ.get("PATH", "")}, clear=True), \
             patch.object(deploy, "load_environment"), patch.object(deploy, "load_config", return_value=config), \
             patch.object(deploy, "feature_schema_pending", return_value=False), \
             patch.object(deploy, "save_config") as saved, patch.object(deploy, "STATE", MagicMock()), \
             patch.object(deploy, "wrangler", side_effect=wrangler), \
             patch.object(deploy, "telegram", return_value={"username": "test_bot", "id": 12345}), \
             patch.object(deploy, "activate"), patch.object(deploy.shutil, "which", return_value="tool"), \
             patch("builtins.print"):
            deploy.main()
        uploaded = next(kwargs for args, kwargs in commands if args == ("secret", "bulk"))
        self.assertEqual(json.loads(uploaded["input_text"])["FEEDBACK_ADMIN_CHAT_ID"], "999")
        self.assertIn("*/5 * * * *", saved.call_args[0][0]["triggers"]["crons"])
        self.assertIn("17 3 * * *", saved.call_args[0][0]["triggers"]["crons"])
        self.assertNotIn("FEEDBACK_ADMIN_CHAT_ID", saved.call_args[0][0]["vars"])

    def test_invalid_notification_recipient_stops_before_external_calls(self):
        for value in ("@username", "-123", "0", "123abc", str(2**52)):
            with self.subTest(value=value), patch.dict(os.environ, {"FEEDBACK_ADMIN_CHAT_ID": value}), \
                 patch.object(deploy, "load_environment"), patch.object(deploy.shutil, "which", return_value="tool"), \
                 patch.object(deploy, "telegram") as telegram:
                with self.assertRaisesRegex(RuntimeError, "positive numeric"):
                    deploy.main()
                telegram.assert_not_called()

    def test_secret_upload_failure_displays_redacted_diagnostics(self):
        result = subprocess.CompletedProcess([], 1, "Upload failed: private-test-value other-secret")
        with patch.object(deploy.subprocess, "run", return_value=result), \
             patch.dict(os.environ, {"telegram_token": "private-test-value"}), \
             patch("builtins.print") as output:
            with self.assertRaises(RuntimeError):
                deploy.wrangler("secret", "bulk", input_text='{"WEBHOOK_SECRET":"other-secret"}', capture=True)
        self.assertEqual(output.call_args[0][0], "Upload failed: [REDACTED] [REDACTED]")

    def test_bulk_auth_failure_uses_single_secret_uploads_without_command_values(self):
        results = [subprocess.CompletedProcess([], 1, "Authentication error [code: 10000]"),
                   subprocess.CompletedProcess([], 0, ""), subprocess.CompletedProcess([], 0, "")]
        with patch.object(deploy, "wrangler", side_effect=results) as run, patch("builtins.print"):
            deploy.upload_secrets({"WEBHOOK_SECRET": "private-test-value", "FEEDBACK_ADMIN_CHAT_ID": "999"})
        self.assertEqual(run.call_args_list[1].args, ("secret", "put", "WEBHOOK_SECRET"))
        self.assertEqual(run.call_args_list[1].kwargs["input_text"], "private-test-value")
        self.assertEqual(run.call_args_list[2].args, ("secret", "put", "FEEDBACK_ADMIN_CHAT_ID"))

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

    def test_telegram_setup_respects_a_short_rate_limit(self):
        import io
        error = deploy.HTTPError("https://api.telegram.org/bottest/setWebhook", 429, "rate limit", {},
                                 io.BytesIO(b'{"parameters":{"retry_after":1}}'))
        response = MagicMock()
        response.__enter__.return_value.read.return_value = b'{"ok":true,"result":true}'
        with patch.object(deploy, "urlopen", side_effect=[error, response]) as call, \
             patch.object(deploy.time, "sleep") as sleep:
            self.assertTrue(deploy.telegram("private-test-value", "setWebhook"))
        sleep.assert_called_once_with(1)
        self.assertEqual(call.call_count, 2)

    def test_activation_falls_back_to_current_public_ip_only_on_telegram_dns_failure(self):
        url = "https://bot.example.workers.dev"
        response = MagicMock()
        response.__enter__.return_value.read.side_effect = [b'{"ok":true}', b'OK']
        attempts = []

        def telegram(token, method, payload=None):
            if method == "setWebhook":
                attempts.append(payload)
                if "ip_address" not in payload:
                    raise deploy.TelegramDNSFailure()
            return {"url": url + "/webhook"}

        with patch.object(deploy, "urlopen", return_value=response), \
             patch.object(deploy, "telegram", side_effect=telegram), \
             patch.object(deploy.socket, "getaddrinfo", return_value=[(None, None, None, None, ("104.21.6.152", 443))]), \
             patch("builtins.print"):
            deploy.activate("test-token", url, "secret")
        self.assertEqual(len(attempts), 2)
        self.assertNotIn("ip_address", attempts[0])
        self.assertEqual(attempts[1]["ip_address"], "104.21.6.152")
        self.assertEqual(attempts[1]["max_connections"], 1)


if __name__ == "__main__":
    unittest.main()
