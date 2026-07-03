import importlib.util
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
