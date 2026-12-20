import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, Mock

import inspection
import notifications


class NotificationsTests(unittest.TestCase):
    def test_multiple_channels_and_redacted_failure(self):
        env = {"TELEGRAM_BOT_TOKEN": "123:secret", "TELEGRAM_CHAT_ID": "1",
               "SMTP_HOST": "mail.example.org", "SMTP_TO": "user@example.org"}
        logs = []
        with patch.object(notifications, "telegram", side_effect=RuntimeError("secret")):
            with patch.object(notifications, "email") as mail:
                self.assertFalse(notifications.notify("test", "body", env, logs.append))
                mail.assert_called_once()
        self.assertNotIn("secret", str(logs))

    def test_telegram_payload_and_response(self):
        with patch.object(notifications, "post", return_value={"ok": True}) as post:
            notifications.telegram({"TELEGRAM_BOT_TOKEN": "123:token", "TELEGRAM_CHAT_ID": "-1001"}, "a", "b")
            args = post.call_args.args
            self.assertEqual(args[0], "https://api.telegram.org/bot123:token/sendMessage")
            self.assertEqual(json.loads(args[1]), {"chat_id": "-1001", "text": "a\n\nb"})
        with patch.object(notifications, "post", return_value={"ok": False}):
            with self.assertRaises(RuntimeError):
                notifications.telegram({"TELEGRAM_BOT_TOKEN": "123:token", "TELEGRAM_CHAT_ID": "1"}, "a", "b")

    def test_smtp_starttls_and_ssl(self):
        env = {"SMTP_HOST": "mail.example.org", "SMTP_FROM": "from@example.org",
               "SMTP_TO": "to@example.org", "SMTP_USERNAME": "user", "SMTP_PASSWORD": "secret"}
        with patch.object(notifications.smtplib, "SMTP") as client:
            smtp = client.return_value.__enter__.return_value
            smtp.send_message.return_value = {}
            notifications.email(dict(env, SMTP_SECURITY="starttls"), "title", "body")
            smtp.starttls.assert_called_once()
            self.assertLess([m[0] for m in smtp.method_calls].index("starttls"),
                            [m[0] for m in smtp.method_calls].index("login"))
        with patch.object(notifications.smtplib, "SMTP_SSL") as client:
            client.return_value.__enter__.return_value.send_message.return_value = {}
            notifications.email(env, "title", "body")
            client.assert_called_once()
        with self.assertRaises(ValueError):
            notifications.email(dict(env, SMTP_SECURITY="plain"), "title", "body")

    def test_no_http_or_redirects(self):
        with self.assertRaises(ValueError):
            notifications.https_url("http://example.org")
        self.assertIsNone(notifications.NoRedirect().redirect_request(None, None, 302, "", {}, "https://elsewhere.org"))


class InspectionTests(unittest.TestCase):
    account = {"id": "private-id", "name": "private@example.com", "source": "auth_files", "priority": 99}

    def test_confirm_and_recover_without_priority(self):
        c = self.account
        observed = {}
        with patch.object(inspection, "ADJUST_PRIORITY", False), patch.object(inspection, "run_candy", side_effect=[
            {c["id"]: [False]}, {c["id"]: [False, False]}
        ]):
            self.assertEqual(inspection.inspect([c], observed)[c["id"]][1], "degraded")
        observed[inspection.account_key(c)] = "degraded"
        with patch.object(inspection, "ADJUST_PRIORITY", False), patch.object(inspection, "run_candy", side_effect=[
            {c["id"]: [True]}, {c["id"]: [True, True]}
        ]), patch.object(inspection.time, "sleep"):
            self.assertEqual(inspection.inspect([c], observed)[c["id"]][1], "normal")
        with patch.object(inspection, "run_candy", return_value={c["id"]: [False]}) as run:
            self.assertIsNone(inspection.inspect([c], observed)[c["id"]][1])
            run.assert_called_once()

    def test_failed_or_mixed_results_do_not_alert(self):
        c = self.account
        for result in (None, [False, True]):
            with patch.object(inspection, "run_candy", side_effect=[{c["id"]: [False]}, {c["id"]: result}]):
                self.assertIsNone(inspection.inspect([c], {})[c["id"]][1])

    def test_state_and_masking(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(inspection, "STATE_PATH", Path(tmp) / "state.json"):
            self.assertEqual(inspection.read_observed(), {})
            state = {inspection.account_key(self.account): "degraded"}
            inspection.save_observed(state)
            self.assertEqual(inspection.read_observed(), state)
            self.assertEqual(inspection.STATE_PATH.stat().st_mode & 0o777, 0o600)
            self.assertNotIn("private", inspection.STATE_PATH.read_text())
        with patch.dict(inspection.os.environ, {"CPA_NOTIFY_NAMES": "false"}):
            self.assertNotIn("private", inspection.label(self.account))

    def test_batching(self):
        with patch.object(inspection, "run_candy_batch", return_value={}) as batch:
            inspection.run_candy(list(range(14)), 1)
            self.assertEqual([len(call.args[0]) for call in batch.call_args_list], [6, 6, 2])

    def test_alert_without_priority_change_and_deduplication(self):
        c = self.account
        with tempfile.TemporaryDirectory() as tmp, patch.object(inspection, "STATE_PATH", Path(tmp) / "state.json"), \
                patch.object(inspection, "CPA_URL", "https://cpa.example.org"), patch.object(inspection, "MANAGEMENT_KEY", "secret"), \
                patch.object(inspection, "ADJUST_PRIORITY", False), patch.object(inspection, "INCLUDE", []), \
                patch.object(inspection, "state", return_value={c["id"]: c}), \
                patch.object(inspection, "api") as api, patch.object(inspection, "notify", return_value=True) as notify, \
                patch.object(inspection, "run_candy", side_effect=[{c["id"]: [False]}, {c["id"]: [False, False]}, {c["id"]: [False]}]):
            self.assertTrue(inspection.main())
            self.assertTrue(inspection.main())
            notify.assert_called_once()
            self.assertNotIn("private@example.com", str(notify.call_args))
            api.assert_not_called()


if __name__ == "__main__":
    unittest.main()
