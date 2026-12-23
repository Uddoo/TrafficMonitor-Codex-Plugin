from datetime import datetime, timedelta, timezone
import importlib.util
import json
import sqlite3
import sys
import tempfile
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


def write_jsonl(path: Path, payload: dict) -> None:
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(payload, ensure_ascii=False) + "\n")


def write_turn_context(path: Path, timestamp: str, model: str) -> None:
    write_jsonl(path, {"timestamp": timestamp, "type": "turn_context", "payload": {"model": model}})


def write_token_count(
    path: Path,
    timestamp: str,
    input_tokens: int,
    cached_tokens: int,
    cache_write_tokens: int,
    output_tokens: int,
) -> None:
    write_jsonl(
        path,
        {
            "timestamp": timestamp,
            "type": "event_msg",
            "payload": {
                "type": "token_count",
                "info": {
                    "total_token_usage": {
                        "input_tokens": input_tokens,
                        "cached_input_tokens": cached_tokens,
                        "cache_write_input_tokens": cache_write_tokens,
                        "output_tokens": output_tokens,
                    }
                },
            },
        },
    )


class ModelUsageCostEstimateTest(unittest.TestCase):
    def test_scan_attributes_cumulative_deltas_to_the_active_turn_model(self):
        collector = load_collector_module()
        day = datetime(2026, 8, 24, 12, 0, tzinfo=timezone(timedelta(hours=8)))
        start = datetime(day.year, day.month, day.day, tzinfo=day.tzinfo)
        start_ms = int(start.timestamp() * 1000)
        end_ms = int((start + timedelta(days=1)).timestamp() * 1000)

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temp_dir:
            rollout = Path(temp_dir) / "thread.jsonl"
            write_turn_context(rollout, "2026-08-24T00:01:00+08:00", "gpt-5.6-sol")
            write_token_count(rollout, "2026-08-24T00:02:00+08:00", 1_000, 500, 100, 200)
            write_turn_context(rollout, "2026-08-24T00:03:00+08:00", "codex-auto-review")
            write_token_count(rollout, "2026-08-24T00:04:00+08:00", 1_500, 600, 100, 300)

            usage, event_count = collector.scan_rollout_model_usage(
                rollout, start_ms, end_ms, created_ms=start_ms
            )

        self.assertEqual(event_count, 2)
        self.assertEqual(
            usage,
            {
                "gpt-5.6-sol": {"input": 1_000, "cached": 500, "cache_write": 100, "output": 200},
                "codex-auto-review": {"input": 500, "cached": 100, "cache_write": 0, "output": 100},
            },
        )

    def test_cost_estimate_pricing_is_exact_and_unknown_models_are_not_free(self):
        collector = load_collector_module()
        usage = {"input": 1_000, "cached": 500, "cache_write": 100, "output": 200}
        expected_costs = {
            "gpt-6.3-astra": 0.0124,
            "codex/gpt-6.3-astra": 0.0124,
            "gpt-6.2-astra": 0.0124,
            "gpt-6.2-sol": 0.0031,
            "codex/gpt-6.2-sol": 0.0031,
            "gpt-6.1-sol": 0.0031,
            "gpt-6.1-terra": 0.00155,
            "gpt-6-astra": 0.01575,
            "gpt-6-sol": 0.00315,
            "gpt-6-luna": 0.0001575,
            "gpt-5.6-sol": 0.008875,
            "gpt-5.6": 0.008875,
        }
        for model, expected_cost in expected_costs.items():
            with self.subTest(model=model):
                priced = collector.estimate_model_usage(model, usage)
                self.assertEqual(priced["pricing_status"], "priced")
                self.assertEqual(priced["priced_tokens"], 1_200)
                self.assertEqual(priced["unpriced_tokens"], 0)
                self.assertAlmostEqual(priced["api_cost_usd"], expected_cost, places=9)

        unknown = collector.estimate_model_usage(
            "codex-auto-review", {"input": 500, "cached": 100, "cache_write": 0, "output": 100}
        )

        self.assertEqual(unknown["pricing_status"], "unpriced")
        self.assertIsNone(unknown["api_cost_usd"])
        self.assertEqual(unknown["priced_tokens"], 0)
        self.assertEqual(unknown["unpriced_tokens"], 600)

    def test_missing_cache_write_price_is_reported_as_partial_coverage(self):
        collector = load_collector_module()
        estimate = collector.estimate_model_usage(
            "gpt-5.5", {"input": 1_000, "cached": 500, "cache_write": 100, "output": 100}
        )

        self.assertEqual(estimate["pricing_status"], "partial")
        self.assertEqual(estimate["priced_tokens"], 1_000)
        self.assertEqual(estimate["unpriced_tokens"], 100)
        self.assertAlmostEqual(estimate["api_cost_usd"], 0.00525, places=9)

    def test_snapshot_keeps_account_total_separate_from_local_model_cost(self):
        collector = load_collector_module()
        day = datetime(2026, 12, 11, 12, 0, tzinfo=timezone(timedelta(hours=8)))
        collector.local_now = lambda: day
        collector.find_latest_rate_limits = lambda codex_home, **kwargs: None
        collector.find_today_tokens_from_app_server_usage = lambda codex_home, now, **kwargs: (
            9_999,
            "app-server:account/usage/read",
            1,
            "2026-12-11",
        )

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temp_dir:
            codex_home = Path(temp_dir)
            rollout = codex_home / "rollouts" / "thread.jsonl"
            rollout.parent.mkdir(parents=True)
            write_turn_context(rollout, "2026-12-11T00:01:00+08:00", "codex/gpt-6.2-sol")
            write_token_count(rollout, "2026-12-11T00:02:00+08:00", 1_000, 500, 100, 200)
            with sqlite3.connect(codex_home / "state_5.sqlite") as con:
                con.execute(
                    """
                    create table threads (
                        id text,
                        rollout_path text,
                        created_at integer,
                        updated_at integer,
                        created_at_ms integer,
                        updated_at_ms integer
                    )
                    """
                )
                con.execute(
                    "insert into threads values (?, ?, ?, ?, ?, ?)",
                    (
                        "thread",
                        str(rollout),
                        int(day.timestamp()),
                        int(day.timestamp()),
                        int(day.timestamp() * 1000),
                        int(day.timestamp() * 1000),
                    ),
                )
            snapshot = collector.build_snapshot(codex_home, reset_credits_mode="disabled")

        self.assertEqual(snapshot["today_token_mode"], "account")
        self.assertEqual(snapshot["today_tokens"], 9_999)
        self.assertEqual(snapshot["today_model_usage_source"], "rollouts.token_count")
        self.assertEqual(snapshot["today_model_usage_rows"], 1)
        self.assertEqual(snapshot["today_model_usage_threads"], 1)
        self.assertEqual(snapshot["today_model_usage"][0]["model"], "codex/gpt-6.2-sol")
        self.assertAlmostEqual(snapshot["today_api_cost_usd"], 0.0031, places=9)
        self.assertEqual(snapshot["today_api_cost_catalog_as_of"], "2026-12-11")
        self.assertEqual(snapshot["today_api_cost_coverage_percent"], 100)
        self.assertIn("API 等价成本（本机 JSONL）", snapshot["today_model_usage_tooltip"])
        self.assertIn("短上下文、30 分钟缓存写入", snapshot["today_model_usage_tooltip"])
        self.assertIn("非 OpenAI 账单或订阅额度", snapshot["today_model_usage_tooltip"])

    def test_plugin_reads_the_preformatted_model_usage_tooltip(self):
        source = (ROOT / "src" / "CodexUsagePlugin.cpp").read_text(encoding="utf-8")

        self.assertIn('today_model_usage_tooltip', source)
        self.assertIn('ExtractJsonString(json, "today_model_usage_tooltip", L"")', source)
        self.assertIn('snapshot.today_model_usage_tooltip', source)


if __name__ == "__main__":
    unittest.main()
