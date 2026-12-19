import io
import json
import os
import unittest
import urllib.error
from datetime import datetime, timezone
from unittest.mock import patch

from agent_usage_pace import cli, core, net
from agent_usage_pace.providers import claude as pace

NOW = datetime(2026, 9, 27, 12, tzinfo=timezone.utc)


def parse_args(argv):
    return cli.parse_args(["claude", *argv])


class ResponseTests(unittest.TestCase):
    def test_legacy_windows_and_null_model(self):
        windows = pace.parse_windows(
            {
                "five_hour": {"utilization": 0, "resets_at": None},
                "seven_day": {"utilization": 25, "resets_at": "2026-10-01T12:00:00Z"},
                "seven_day_opus": None,
                "seven_day_sonnet": {"utilization": 4, "resets_at": None},
                "extra_usage": {"is_enabled": True, "utilization": 30},
            }
        )
        self.assertEqual([w.key for w in windows], ["five_hour", "seven_day", "seven_day_sonnet"])

    def test_modern_rows_override_legacy_duplicates(self):
        windows = pace.parse_windows(
            {
                "limits": [
                    {"kind": "session", "percent": 10, "resets_at": None},
                    {"kind": "weekly_all", "percent": 20, "resets_at": None},
                    {
                        "kind": "weekly_scoped",
                        "percent": 30,
                        "scope": {"model": {"display_name": "Sonnet"}},
                    },
                    {"kind": "unknown", "percent": 40},
                ],
                "five_hour": {"utilization": 99},
                "seven_day": {"utilization": 99},
                "seven_day_sonnet": {"utilization": 99},
            }
        )
        self.assertEqual([w.percent for w in windows], [10, 20, 30])
        self.assertEqual(windows[-1].label, "Current week (Sonnet)")

    def test_missing_modern_session_falls_back_to_legacy(self):
        windows = pace.parse_windows(
            {
                "limits": [{"kind": "weekly_all", "percent": 20}],
                "five_hour": {"utilization": 10},
            }
        )
        self.assertEqual({w.key for w in windows}, {"five_hour", "seven_day"})

    def test_bad_values_are_not_reported_as_zero(self):
        for value in [True, "nan", float("inf"), -1, 101, {}, None]:
            with self.subTest(value=value), self.assertRaises(pace.UsageError):
                pace.parse_windows({"five_hour": {"utilization": value}})

    def test_invalid_reset_never_invents_a_timezone(self):
        for value in ["2026-09-27T12:00:00", "bad", 42, None]:
            self.assertIsNone(core.parse_instant(value))

    def test_remote_control_characters_are_removed(self):
        windows = pace.parse_windows(
            {
                "limits": [
                    {
                        "kind": "weekly_scoped",
                        "percent": 10,
                        "scope": {"model": {"display_name": "Sonnet\n\x1b[2J"}},
                    }
                ]
            }
        )
        self.assertNotIn("\x1b", windows[0].label)
        self.assertNotIn("\n", windows[0].label)


class AuthAndHttpTests(unittest.TestCase):
    def test_credentials_and_expiry(self):
        raw = json.dumps({"claudeAiOauth": {"accessToken": "example", "expiresAt": 2000}})
        with patch.object(pace.time, "time", return_value=1):
            self.assertEqual(pace.token_from_credentials(raw), "example")
        with (
            patch.object(pace.time, "time", return_value=2),
            self.assertRaisesRegex(pace.UsageError, "expired"),
        ):
            pace.token_from_credentials(raw)

    def test_missing_or_malformed_credentials(self):
        for raw in ["not JSON", "[]", "{}", '{"claudeAiOauth":{"accessToken":""}}']:
            with self.subTest(raw=raw), self.assertRaises(pace.UsageError):
                pace.token_from_credentials(raw)

    def test_env_and_explicit_token_precedence(self):
        with patch.dict(os.environ, {"CLAUDE_CODE_OAUTH_TOKEN": "env-example"}):
            self.assertEqual(pace.read_access_token(parse_args([])), "env-example")
            self.assertEqual(
                pace.read_access_token(parse_args(["--token", "explicit"])), "explicit"
            )

    def test_request_and_invalid_response(self):
        with patch.object(
            pace.urllib.request, "urlopen", return_value=io.StringIO("{}")
        ) as request:
            self.assertEqual(pace.fetch_usage("example"), {})
            sent = request.call_args.args[0]
            self.assertEqual(sent.full_url, pace.API_URL)
            self.assertEqual(sent.get_header("Authorization"), "Bearer example")
            self.assertEqual(sent.get_header("Anthropic-beta"), "oauth-2025-04-20")
        for raw in ["not JSON", "[]"]:
            with (
                patch.object(pace.urllib.request, "urlopen", return_value=io.StringIO(raw)),
                self.assertRaises(pace.UsageError),
            ):
                pace.fetch_usage("example")

    def test_http_errors_do_not_leak_response_or_token(self):
        for code in [401, 403, 429, 500]:
            error = urllib.error.HTTPError(
                pace.API_URL, code, "secret", {"Retry-After": "600"}, None
            )
            with (
                patch.object(pace.urllib.request, "urlopen", side_effect=error),
                self.assertRaises(pace.UsageError) as result,
            ):
                pace.fetch_usage("secret-token")
            self.assertNotIn("secret", str(result.exception))
            if code == 429:
                self.assertEqual(result.exception.retry_after, 600)

    def test_expired_token_is_renewed_by_claude_code(self):
        expired = pace.TokenExpired("expired")
        payload = {"five_hour": {"utilization": 5}}
        with (
            patch.object(pace, "read_access_token", side_effect=[expired, "fresh"]) as read,
            patch.object(pace, "renew_login", return_value=None) as renew,
            patch.object(pace.time, "sleep") as sleep,
            patch.object(pace, "fetch_usage", return_value=payload) as fetch_usage,
        ):
            windows = pace.fetch(parse_args([]))
        self.assertEqual(renew.call_count, 1)
        sleep.assert_not_called()
        self.assertEqual(read.call_count, 2)
        self.assertEqual(fetch_usage.call_args.args[0], "fresh")
        self.assertEqual(windows[0].percent, 5)

    def test_clean_run_that_renewed_nothing_is_repeated(self):
        expired = pace.TokenExpired("expired")
        payload = {"five_hour": {"utilization": 5}}
        with (
            patch.object(pace, "read_access_token", side_effect=[expired, expired, "fresh"]),
            patch.object(pace, "renew_login", return_value=None) as renew,
            patch.object(pace.time, "sleep") as sleep,
            patch.object(pace, "fetch_usage", return_value=payload) as fetch_usage,
        ):
            pace.fetch(parse_args([]))
        self.assertEqual(renew.call_count, 2)
        sleep.assert_called_once_with(pace.RENEW_PAUSE)
        self.assertEqual(fetch_usage.call_args.args[0], "fresh")

    def test_renewal_gives_up_after_three_clean_runs(self):
        with (
            patch.object(pace, "read_access_token", side_effect=pace.TokenExpired("expired")),
            patch.object(pace, "renew_login", return_value=None) as renew,
            patch.object(pace.time, "sleep") as sleep,
            patch.object(pace, "fetch_usage") as fetch_usage,
            self.assertRaisesRegex(pace.TokenExpired, "ran 3 times without renewing it"),
        ):
            pace.fetch(parse_args([]))
        self.assertEqual(renew.call_count, 3)
        self.assertEqual(sleep.call_count, 2)
        fetch_usage.assert_not_called()

    def test_failed_renewal_is_reported_without_a_repeat(self):
        with (
            patch.object(pace, "read_access_token", side_effect=pace.TokenExpired("expired")),
            patch.object(pace, "renew_login", return_value="it broke.") as renew,
            patch.object(pace.time, "sleep") as sleep,
            patch.object(pace, "fetch_usage") as fetch_usage,
            self.assertRaisesRegex(pace.TokenExpired, "could not be renewed: it broke. If this"),
        ):
            pace.fetch(parse_args([]))
        self.assertEqual(renew.call_count, 1)
        sleep.assert_not_called()
        fetch_usage.assert_not_called()

    def test_credentials_file_is_never_renewed(self):
        with (
            patch.object(pace, "read_access_token", side_effect=pace.TokenExpired("expired")),
            patch.object(pace, "renew_login") as renew,
            self.assertRaises(pace.TokenExpired),
        ):
            pace.fetch(parse_args(["--credentials-file", "/nonexistent.json"]))
        renew.assert_not_called()

    def test_renew_login_runs_claude_code_without_input(self):
        done = pace.subprocess.CompletedProcess([], 0)
        with (
            patch.object(pace.shutil, "which", return_value="/bin/claude"),
            patch.object(pace.subprocess, "run", return_value=done) as run,
        ):
            self.assertIsNone(pace.renew_login())
        self.assertEqual(run.call_args.args[0], ["/bin/claude", "plugin", "list"])
        self.assertIs(run.call_args.kwargs["stdin"], pace.subprocess.DEVNULL)
        self.assertEqual(run.call_args.kwargs["timeout"], pace.RENEW_TIMEOUT)

    def test_renew_login_names_each_failure_without_command_output(self):
        with patch.object(pace.shutil, "which", return_value=None):
            self.assertIn("not found", pace.renew_login())
        for outcome, expected in [
            (pace.subprocess.TimeoutExpired("claude", 60, stderr=b"secret"), "within 60 seconds"),
            (OSError("secret"), "could not be started"),
            (
                pace.subprocess.CompletedProcess([], 7, stdout=b"secret", stderr=b"secret"),
                "exit status 7",
            ),
        ]:
            run = (
                {"side_effect": outcome}
                if isinstance(outcome, Exception)
                else {"return_value": outcome}
            )
            with (
                self.subTest(outcome=type(outcome).__name__),
                patch.object(pace.shutil, "which", return_value="/bin/claude"),
                patch.object(pace.subprocess, "run", **run),
            ):
                problem = pace.renew_login()
            self.assertIn(expected, problem)
            self.assertNotIn("secret", problem)

    def test_retry_after_dates_and_invalid_headers(self):
        with patch.object(net, "utc_now", return_value=NOW):
            self.assertEqual(pace.retry_delay("Sun, 27 Sep 2026 12:10:00 GMT"), 600)
        for value in [None, "invalid", "nan", "-1"]:
            self.assertEqual(pace.retry_delay(value), 300)
