import importlib.util
import io
import json
import os
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
MODULE_PATH = ROOT / "scripts" / "collect_codex_usage.py"


def load_collector_module():
    spec = importlib.util.spec_from_file_location("collect_codex_usage", MODULE_PATH)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class SessionRateLimitsTest(unittest.TestCase):
    def test_app_server_client_closes_process_when_initialize_fails(self):
        collector = load_collector_module()

        class FakeProcess:
            def __init__(self):
                self.stdin = io.StringIO()
                self.stdout = io.StringIO("")
                self.terminated = False
                self.killed = False

            def terminate(self):
                self.terminated = True

            def wait(self, timeout=None):
                self.wait_timeout = timeout

            def kill(self):
                self.killed = True

        processes = []
        original_popen = collector.subprocess.Popen

        def fake_popen(*args, **kwargs):
            proc = FakeProcess()
            processes.append(proc)
            return proc

        collector.subprocess.Popen = fake_popen
        try:
            client = collector.CodexAppServerClient(codex_bin="codex-test")

            def fail_request(method, params=None):
                raise collector.CodexAppServerError("initialize failed")

            client.request = fail_request

            with self.assertRaises(collector.CodexAppServerError):
                client.start()

            self.assertEqual(len(processes), 1)
            self.assertTrue(processes[0].terminated)
            self.assertTrue(processes[0].stdin.closed)
            self.assertTrue(processes[0].stdout.closed)
            self.assertIsNone(client._proc)
        finally:
            collector.subprocess.Popen = original_popen

    def test_app_server_rate_limits_are_normalized_as_used_percent_source(self):
        collector = load_collector_module()
        account = {"account": {"planType": "pro"}}
        rates = {
            "rateLimitsByLimitId": {
                "codex_bengalfox": {
                    "limitId": "codex_bengalfox",
                    "planType": "prolite",
                    "primary": {"usedPercent": 0, "resetsAt": 1783107164},
                    "secondary": {"usedPercent": 5, "resetsAt": 1783401277},
                },
                "codex": {
                    "limitId": "codex",
                    "planType": "prolite",
                    "primary": {
                        "usedPercent": 87,
                        "resetsAt": 1783095826,
                        "windowDurationMins": 300,
                    },
                    "secondary": {
                        "usedPercent": 49,
                        "resetsAt": 1783594415,
                        "windowDurationMins": 10080,
                    },
                },
            },
            "rateLimits": {
                "limitId": "codex_bengalfox",
                "primary": {"usedPercent": 0, "resetsAt": 1783107164},
                "secondary": {"usedPercent": 5, "resetsAt": 1783401277},
            },
        }

        event = collector.app_server_rate_limit_event(account, rates, "codex", now=1783090000)

        self.assertIsNotNone(event)
        self.assertEqual(event.source, "app-server:account/rateLimits/read")
        self.assertEqual(event.payload["plan_type"], "prolite")
        self.assertEqual(event.payload["limit_id"], "codex")
        self.assertEqual(event.payload["rate_limits"]["primary"]["used_percent"], 87)
        self.assertEqual(event.payload["rate_limits"]["primary"]["reset_at"], 1783095826)
        self.assertEqual(event.payload["rate_limits"]["primary"]["window_minutes"], 300)
        self.assertEqual(event.payload["rate_limits"]["secondary"]["used_percent"], 49)
        self.assertEqual(event.payload["rate_limits"]["secondary"]["reset_at"], 1783594415)
        self.assertEqual(event.payload["rate_limits"]["secondary"]["window_minutes"], 10080)

    def test_snapshot_maps_a_lone_seven_day_primary_window_to_weekly_quota(self):
        collector = load_collector_module()
        fixed_now = datetime.fromtimestamp(1783900000).astimezone()
        collector.local_now = lambda: fixed_now
        collector.find_today_tokens_from_logs = lambda codex_home, now: (12345, "test.tokens", 1)
        app_event = collector.RateLimitEvent(
            1783900000,
            "app-server:account/rateLimits/read",
            {
                "type": "codex.rate_limits",
                "plan_type": "pro",
                "limit_id": "codex",
                "rate_limits": {
                    "primary": {
                        "used_percent": 0,
                        "window_minutes": 10080,
                        "reset_at": 1784506739,
                    },
                },
            },
        )
        collector.should_query_app_server_rate_limits = lambda codex_home: True
        collector.find_latest_rate_limits_from_app_server = lambda **kwargs: app_event

        with tempfile.TemporaryDirectory() as temp_dir:
            snapshot = collector.build_snapshot(Path(temp_dir), reset_credits_mode="disabled")

        self.assertEqual(snapshot["five_hour_display"], "--")
        self.assertIsNone(snapshot["five_hour_used_percent"])
        self.assertIsNone(snapshot["five_hour_remaining_percent"])
        self.assertEqual(snapshot["weekly_display"], "100%")
        self.assertEqual(snapshot["weekly_used_percent"], 0)
        self.assertEqual(snapshot["weekly_remaining_percent"], 100)
        self.assertTrue(snapshot["reset_display"].startswith("5h -- / 周 "))

    def test_snapshot_prefers_app_server_rate_limits_but_still_displays_remaining_percent(self):
        collector = load_collector_module()
        fixed_now = datetime.fromtimestamp(1783090000).astimezone()
        collector.local_now = lambda: fixed_now
        collector.find_today_tokens_from_logs = lambda codex_home, now: (12345, "test.tokens", 1)
        app_event = collector.RateLimitEvent(
            1783090000,
            "app-server:account/rateLimits/read",
            {
                "type": "codex.rate_limits",
                "plan_type": "prolite",
                "limit_id": "codex",
                "rate_limits": {
                    "primary": {
                        "used_percent": 87,
                        "window_minutes": 300,
                        "reset_at": 1783095826,
                    },
                    "secondary": {
                        "used_percent": 49,
                        "window_minutes": 10080,
                        "reset_at": 1783594415,
                    },
                },
            },
        )
        collector.should_query_app_server_rate_limits = lambda codex_home: True
        collector.find_latest_rate_limits_from_app_server = lambda **kwargs: app_event

        with tempfile.TemporaryDirectory() as temp_dir:
            snapshot = collector.build_snapshot(Path(temp_dir), reset_credits_mode="disabled")

        self.assertEqual(snapshot["rate_limits_source"], "app-server:account/rateLimits/read")
        self.assertEqual(snapshot["five_hour_display"], "13%")
        self.assertEqual(snapshot["five_hour_used_percent"], 87)
        self.assertEqual(snapshot["five_hour_remaining_percent"], 13)
        self.assertEqual(snapshot["weekly_display"], "51%")
        self.assertEqual(snapshot["weekly_used_percent"], 49)
        self.assertEqual(snapshot["weekly_remaining_percent"], 51)

    def test_reads_rate_limits_from_codex_session_jsonl(self):
        collector = load_collector_module()
        with tempfile.TemporaryDirectory() as temp_dir:
            codex_home = Path(temp_dir)
            session_dir = codex_home / "sessions" / "2026" / "06" / "30"
            session_dir.mkdir(parents=True)
            session_file = session_dir / "rollout-2026-06-30T19-24-59-example.jsonl"
            payload = {
                "timestamp": "2026-06-30T11:24:59.000Z",
                "type": "event_msg",
                "payload": {
                    "type": "token_count",
                    "info": {"total_token_usage": {"total_tokens": 123}},
                    "rate_limits": {
                        "limit_id": "codex",
                        "primary": {
                            "remaining_percent": 8,
                            "window_minutes": 300,
                            "resets_at": 1782818694,
                        },
                        "secondary": {
                            "used_percent": 26,
                            "window_minutes": 10080,
                            "resets_at": 1783389180,
                        },
                        "plan_type": "prolite",
                    },
                },
            }
            session_file.write_text(json.dumps(payload, ensure_ascii=False) + "\n", encoding="utf-8")

            event = collector.find_latest_rate_limits(codex_home)

            self.assertIsNotNone(event)
            self.assertEqual(event.source, "sessions:rollout-2026-06-30T19-24-59-example.jsonl")
            self.assertEqual(event.ts, 1782818699)
            self.assertEqual(event.payload["plan_type"], "prolite")
            self.assertEqual(event.payload["rate_limits"]["primary"]["used_percent"], 92)
            self.assertEqual(event.payload["rate_limits"]["primary"]["reset_at"], 1782818694)
        self.assertEqual(event.payload["rate_limits"]["secondary"]["used_percent"], 26)
        self.assertEqual(event.payload["rate_limits"]["secondary"]["reset_at"], 1783389180)

    def test_session_scan_stops_before_opening_files_older_than_best_event(self):
        collector = load_collector_module()
        with tempfile.TemporaryDirectory() as temp_dir:
            codex_home = Path(temp_dir)
            newest = codex_home / "newest.jsonl"
            older = codex_home / "older.jsonl"
            newest_payload = {
                "timestamp": "2026-07-01T10:00:00+00:00",
                "type": "event_msg",
                "payload": {
                    "type": "token_count",
                    "rate_limits": {
                        "primary": {
                            "remaining_percent": 50,
                            "window_minutes": 300,
                            "resets_at": 1782921600,
                        }
                    },
                },
            }
            newest.write_text(json.dumps(newest_payload) + "\n", encoding="utf-8")
            older.write_text("this file should not be opened\n", encoding="utf-8")
            newest_ts = int(datetime(2026, 7, 1, 10, 0, tzinfo=timezone.utc).timestamp())
            os.utime(newest, (newest_ts, newest_ts))
            os.utime(older, (newest_ts - 3600, newest_ts - 3600))

            collector.candidate_session_jsonl_files = lambda codex_home: [newest, older]
            original_open = Path.open

            def guarded_open(self, *args, **kwargs):
                if self == older:
                    raise AssertionError("older session file should not be opened")
                return original_open(self, *args, **kwargs)

            Path.open = guarded_open
            try:
                event = collector.find_latest_rate_limits_from_sessions(codex_home)
            finally:
                Path.open = original_open

        self.assertIsNotNone(event)
        self.assertEqual(event.ts, newest_ts)

    def test_ignores_model_specific_session_rate_limits_when_main_codex_quota_exists(self):
        collector = load_collector_module()
        with tempfile.TemporaryDirectory() as temp_dir:
            codex_home = Path(temp_dir)
            newer_model_limit = codex_home / "newer-model-limit.jsonl"
            older_codex_limit = codex_home / "older-codex-limit.jsonl"
            newer_model_payload = {
                "timestamp": "2026-07-03T14:32:26+00:00",
                "type": "event_msg",
                "payload": {
                    "type": "token_count",
                    "rate_limits": {
                        "limit_id": "codex_bengalfox",
                        "limit_name": "GPT-5.3-Codex-Spark",
                        "primary": {
                            "used_percent": 0,
                            "window_minutes": 300,
                            "resets_at": 1783107164,
                        },
                        "secondary": {
                            "used_percent": 5,
                            "window_minutes": 10080,
                            "resets_at": 1783401277,
                        },
                    },
                },
            }
            older_codex_payload = {
                "timestamp": "2026-07-03T14:32:08+00:00",
                "type": "event_msg",
                "payload": {
                    "type": "token_count",
                    "rate_limits": {
                        "limit_id": "codex",
                        "plan_type": "prolite",
                        "primary": {
                            "used_percent": 83,
                            "window_minutes": 300,
                            "resets_at": 1783095826,
                        },
                        "secondary": {
                            "used_percent": 49,
                            "window_minutes": 10080,
                            "resets_at": 1783594415,
                        },
                    },
                },
            }
            newer_model_limit.write_text(json.dumps(newer_model_payload) + "\n", encoding="utf-8")
            older_codex_limit.write_text(json.dumps(older_codex_payload) + "\n", encoding="utf-8")
            newer_ts = int(datetime(2026, 7, 3, 14, 32, 26, tzinfo=timezone.utc).timestamp())
            older_ts = int(datetime(2026, 7, 3, 14, 32, 8, tzinfo=timezone.utc).timestamp())
            os.utime(newer_model_limit, (newer_ts, newer_ts))
            os.utime(older_codex_limit, (older_ts, older_ts))

            collector.candidate_session_jsonl_files = lambda codex_home: [newer_model_limit, older_codex_limit]

            event = collector.find_latest_rate_limits_from_sessions(codex_home)

        self.assertIsNotNone(event)
        self.assertEqual(event.source, "sessions:older-codex-limit.jsonl")
        self.assertEqual(event.payload["plan_type"], "prolite")
        self.assertEqual(event.payload["rate_limits"]["primary"]["used_percent"], 83)
        self.assertEqual(event.payload["rate_limits"]["secondary"]["used_percent"], 49)

    def test_snapshot_redacts_unique_ids_from_rate_limit_source(self):
        collector = load_collector_module()
        fixed_now = datetime.fromtimestamp(1782818400).astimezone()
        collector.local_now = lambda: fixed_now
        collector.find_today_tokens_from_logs = lambda codex_home, now: (12345, "test.tokens", 1)

        with tempfile.TemporaryDirectory() as temp_dir:
            codex_home = Path(temp_dir)
            session_dir = codex_home / "sessions" / "2026" / "06" / "30"
            session_dir.mkdir(parents=True)
            session_file = session_dir / "rollout-2026-06-30T19-24-59-11111111-2222-3333-4444-555555555555.jsonl"
            payload = {
                "timestamp": "2026-06-30T11:24:59.000Z",
                "type": "event_msg",
                "payload": {
                    "type": "token_count",
                    "rate_limits": {
                        "primary": {
                            "remaining_percent": 80,
                            "window_minutes": 300,
                            "resets_at": 1782818694,
                        }
                    },
                },
            }
            session_file.write_text(json.dumps(payload, ensure_ascii=False) + "\n", encoding="utf-8")

            snapshot = collector.build_snapshot(codex_home)

        self.assertEqual(
            snapshot["rate_limits_source"],
            "sessions:rollout-2026-06-30T19-24-59-<id>.jsonl",
        )
        self.assertNotIn("11111111-2222-3333-4444-555555555555", json.dumps(snapshot))


if __name__ == "__main__":
    unittest.main()
