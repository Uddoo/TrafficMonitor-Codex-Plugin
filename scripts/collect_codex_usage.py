#!/usr/bin/env python3
"""Collect a small Codex usage snapshot for the TrafficMonitor plugin."""

from __future__ import annotations

import argparse
import json
import os
import queue
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable


STALE_RATE_LIMIT_SECONDS = 6 * 60 * 60
FIVE_HOUR_WINDOW_MINUTES = 5 * 60
WEEKLY_WINDOW_MINUTES = 7 * 24 * 60
MAX_SESSION_JSONL_BYTES = 25 * 1024 * 1024
MAX_SESSION_JSONL_FILES = 300
RESET_CREDITS_URL = "https://chatgpt.com/backend-api/wham/rate-limit-reset-credits"
RESET_CREDITS_TIMEOUT_SECONDS = 6.0
RESET_CREDITS_CACHE_TTL_SECONDS = 60 * 60
UNIQUE_ID_RE = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")
DEFAULT_LANGUAGE = "zh-CN"
API_PRICING_CATALOG_AS_OF = "2026-12-11"
MAX_MODEL_ROWS_IN_TOOLTIP = 5

# Standard API text rates in USD per 1M tokens, using short-context and
# 30-minute cache-write rates where applicable. See the official pricing table.
# https://developers.openai.com/api/docs/pricing#text-pricing
API_PRICING_USD_PER_MILLION: dict[str, dict[str, float | None]] = {
    "gpt-6.3-astra": {"input": 8.00, "cached": 0.40, "cache_write": 10.00, "output": 40.00},
    "gpt-6.2-astra": {"input": 8.00, "cached": 0.40, "cache_write": 10.00, "output": 40.00},
    "gpt-6.2-sol": {"input": 2.00, "cached": 0.10, "cache_write": 2.50, "output": 10.00},
    "gpt-6.1-sol": {"input": 2.00, "cached": 0.10, "cache_write": 2.50, "output": 10.00},
    "gpt-6.1-terra": {"input": 1.00, "cached": 0.05, "cache_write": 1.25, "output": 5.00},
    "gpt-6-astra": {"input": 10.00, "cached": 1.00, "cache_write": 12.50, "output": 50.00},
    "gpt-6-sol": {"input": 2.00, "cached": 0.20, "cache_write": 2.50, "output": 10.00},
    "gpt-6-luna": {"input": 0.10, "cached": 0.01, "cache_write": 0.125, "output": 0.50},
    "gpt-5.6-sol": {"input": 5.00, "cached": 0.50, "cache_write": 6.25, "output": 30.00},
    "gpt-5.6-terra": {"input": 2.00, "cached": 0.20, "cache_write": 2.50, "output": 12.00},
    "gpt-5.6-luna": {"input": 0.20, "cached": 0.02, "cache_write": 0.25, "output": 1.20},
    "gpt-5.5": {"input": 5.00, "cached": 0.50, "cache_write": None, "output": 30.00},
    "gpt-5.4": {"input": 2.50, "cached": 0.25, "cache_write": None, "output": 15.00},
    "gpt-5.4-mini": {"input": 0.75, "cached": 0.075, "cache_write": None, "output": 4.50},
    "gpt-5.3-codex": {"input": 1.75, "cached": 0.175, "cache_write": None, "output": 14.00},
    "gpt-5.2-codex": {"input": 1.75, "cached": 0.175, "cache_write": None, "output": 14.00},
}
API_PRICING_ALIASES = {"gpt-5.6": "gpt-5.6-sol"}


LOCALIZED_TEXT = {
    "zh-CN": {
        "old_prefix": "旧: ",
        "old_suffix": " 旧",
        "weekly_reset_label": "周",
        "reset_done": "已重置",
        "reset_credits_header": "重置卡: {count} 张可用",
        "reset_credit_granted": "获取",
        "reset_credit_expires": "过期",
        "unauthorized": "401: 凭证失效或未携带 Authorization header",
        "ok": "正常",
        "no_rate_limits": "未找到 codex.rate_limits 日志事件；额度显示为空",
        "stale_rate_limits": "额度事件较旧，百分比仅供参考",
        "five_hour_resets": "5h 重置 {duration}",
        "weekly_resets": "周重置 {duration}",
        "no_tokens": "未能统计今日 Token",
        "model_usage_header": "本机模型统计（今日）",
        "api_cost_summary": "API 等价成本（本机 JSONL）: {cost}（定价覆盖率 {coverage}%）",
        "api_cost_price_note": (
            "Standard API 文本单价快照 {catalog_as_of}（短上下文、30 分钟缓存写入）。非 OpenAI 账单或订阅额度"
        ),
        "unpriced": "未定价",
        "partial": "部分定价",
        "unknown_model": "未知模型",
        "more_models": "另有 {count} 个模型，完整列表见状态 JSON",
        "collection_failed": "采集失败",
        "live_quota_failed": "实时额度查询失败，正在使用本地记录（{reason}）；记录时间：{recorded_at}",
        "live_quota_missing": "实时额度查询失败，且无可用本地记录（{reason}）",
        "live_tokens_failed": "账号 Token 查询失败，已回退本地统计（{reason}）",
        "app_server_not_found": "找不到 Codex 程序",
        "app_server_invalid_override": "指定的 Codex 程序路径无效",
        "app_server_launch_failed": "Codex 启动失败或提前退出",
        "app_server_timeout": "实时查询超时",
        "app_server_api_error": "额度或用量接口返回错误",
        "app_server_invalid_response": "接口未返回可用数据",
    },
    "en-US": {
        "old_prefix": "Stale: ",
        "old_suffix": " stale",
        "weekly_reset_label": "wk",
        "reset_done": "reset",
        "reset_credits_header": "Reset credits: {count} available",
        "reset_credit_granted": "Granted",
        "reset_credit_expires": "Expires",
        "unauthorized": "401: credentials expired or Authorization header was not included",
        "ok": "OK",
        "no_rate_limits": "No codex.rate_limits log event was found; quota display is empty",
        "stale_rate_limits": "Rate-limit event is old; percentages are for reference only",
        "five_hour_resets": "5h resets in {duration}",
        "weekly_resets": "Weekly resets in {duration}",
        "no_tokens": "Could not count today's tokens",
        "model_usage_header": "Local model usage (today)",
        "api_cost_summary": "API-equivalent cost (local JSONL): {cost} ({coverage}% price coverage)",
        "api_cost_price_note": (
            "Standard API text rates {catalog_as_of} (short context, 30-minute cache writes). "
            "Not an OpenAI bill or subscription quota"
        ),
        "unpriced": "unpriced",
        "partial": "partial",
        "unknown_model": "unknown model",
        "more_models": "{count} more models; see the status JSON for the complete list",
        "collection_failed": "collection failed",
        "live_quota_failed": "Live quota query failed; using local records ({reason}); recorded at: {recorded_at}",
        "live_quota_missing": "Live quota query failed; no local records available ({reason})",
        "live_tokens_failed": "Account token query failed; using local statistics ({reason})",
        "app_server_not_found": "Codex executable not found",
        "app_server_invalid_override": "Configured Codex executable path is invalid",
        "app_server_launch_failed": "Codex failed to start or exited early",
        "app_server_timeout": "Live query timed out",
        "app_server_api_error": "Quota or usage API returned an error",
        "app_server_invalid_response": "API returned no usable data",
    },
}


def normalize_language(value: str | None) -> str:
    if value and value.lower().startswith("en"):
        return "en-US"
    return "zh-CN"


def localized_text(language: str, key: str) -> str:
    normalized = normalize_language(language)
    return LOCALIZED_TEXT[normalized][key]


@dataclass
class RateLimitEvent:
    ts: int
    source: str
    payload: dict[str, Any]


@dataclass(frozen=True)
class SessionJsonlCandidate:
    path: Path
    mtime: float


class ResetCreditsUnauthorizedError(Exception):
    pass


class ResetCreditsRequestError(Exception):
    pass


class CodexAppServerError(Exception):
    def __init__(self, message: str, code: str = "api_error", rpc_code: int | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.rpc_code = rpc_code


def is_codex_executable(path: Path) -> bool:
    """Reject missing/partial desktop installations without executing candidates."""
    try:
        if not path.is_file() or path.stat().st_size == 0:
            return False
        if sys.platform != "win32":
            return os.access(path, os.X_OK)
        if path.suffix.lower() in {".cmd", ".bat"}:
            return True  # Preserve PATH-based CLI launchers.
        if path.suffix.lower() != ".exe":
            return False
        with path.open("rb") as handle:
            header = handle.read(64)
            if len(header) != 64 or header[:2] != b"MZ":
                return False
            pe_offset = int.from_bytes(header[60:64], "little")
            if not 64 <= pe_offset <= min(path.stat().st_size - 4, 1024 * 1024):
                return False
            handle.seek(pe_offset)
            return handle.read(4) == b"PE\0\0"
    except OSError:
        return False


def resolve_codex_binary() -> tuple[str, str]:
    """Resolve once per query; do not cache a versioned desktop installation path."""
    override = os.environ.get("CODEX_TRAFFICMONITOR_CODEX_BIN")
    if override:
        path = Path(os.path.expandvars(override)).expanduser()
        if not is_codex_executable(path):
            raise CodexAppServerError("Invalid Codex override", "invalid_override")
        return str(path.resolve()), "override"

    on_path = shutil.which("codex")
    if on_path and is_codex_executable(Path(on_path)):
        return str(Path(on_path).resolve()), "path"

    if sys.platform == "win32":
        local_app_data = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
        root = local_app_data / "OpenAI" / "Codex" / "bin"
        candidates: list[tuple[float, str]] = []
        try:
            for path in root.glob("*/codex.exe"):
                if is_codex_executable(path):
                    try:
                        candidates.append((path.stat().st_mtime, str(path.resolve())))
                    except OSError:
                        continue  # An updater may remove a candidate while scanning.
        except OSError:
            pass
        if candidates:
            # Installation directories are hashes, not sortable version numbers.
            return max(candidates)[1], "desktop"
    raise CodexAppServerError("Codex executable not found", "not_found")


def app_server_error_diagnostic(exc: Exception) -> dict[str, Any]:
    # Never persist str(exc), RPC messages, stderr, or response bodies: these can
    # contain credentials, request headers, or personal account information.
    code = "api_error"
    if isinstance(exc, CodexAppServerError):
        code = exc.code
    elif isinstance(exc, OSError):
        code = "launch_failed"
    elif isinstance(exc, ValueError):
        code = "invalid_response"
    if code not in {"not_found", "invalid_override", "launch_failed", "timeout", "api_error", "invalid_response"}:
        code = "api_error"
    result: dict[str, Any] = {"status": "error", "error_code": code}
    if isinstance(exc, OSError):
        system_code = getattr(exc, "winerror", None) or exc.errno
        if type(system_code) is int:
            result["system_error_code"] = system_code
    if isinstance(exc, CodexAppServerError) and type(exc.rpc_code) is int:
        result["rpc_error_code"] = exc.rpc_code
    return result


def app_server_skip_reason(codex_home: Path) -> str:
    return "custom_codex_home" if not equivalent_paths(codex_home, default_codex_home()) else "disabled"


class CodexAppServerClient:
    def __init__(self, codex_bin: str = "codex", timeout_seconds: float = 6.0) -> None:
        self.codex_bin = codex_bin
        self.timeout_seconds = timeout_seconds
        self._proc: subprocess.Popen[str] | None = None
        self._queue: queue.Queue[dict[str, Any]] = queue.Queue()
        self._reader: threading.Thread | None = None
        self._next_id = 1

    def __enter__(self) -> "CodexAppServerClient":
        self.start()
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        self.close()

    def start(self) -> None:
        if self._proc is not None:
            return
        self._proc = subprocess.Popen(
            [self.codex_bin, "app-server", "--listen", "stdio://"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            bufsize=1,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        try:
            self._reader = threading.Thread(target=self._read_stdout, daemon=True)
            self._reader.start()
            self.request(
                "initialize",
                {
                    "clientInfo": {
                        "name": "trafficmonitor-codex-usage",
                        "title": "TrafficMonitor Codex Usage",
                        "version": "0.1.14",
                    },
                    "capabilities": {"experimentalApi": True},
                },
            )
            self.notify("initialized")
        except Exception:
            self.close()
            raise

    def close(self) -> None:
        proc = self._proc
        self._proc = None
        if proc is None:
            return
        # Stop the child before closing a stream held by the reader thread.
        proc.terminate()
        try:
            proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=2)
        if self._reader is not None:
            self._reader.join(timeout=2)
        for stream in (proc.stdin, proc.stdout):
            try:
                if stream is not None:
                    stream.close()
            except OSError:
                pass

    def notify(self, method: str) -> None:
        if self._proc is None or self._proc.stdin is None:
            raise CodexAppServerError("app-server is not running", "launch_failed")
        self._proc.stdin.write(json.dumps({"method": method}) + "\n")
        self._proc.stdin.flush()

    def _read_stdout(self) -> None:
        proc = self._proc
        if proc is None or proc.stdout is None:
            return
        for line in proc.stdout:
            line = line.strip()
            if not line:
                continue
            try:
                payload = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(payload, dict):
                self._queue.put(payload)

    def request(self, method: str, params: Any = None) -> Any:
        if self._proc is None or self._proc.stdin is None:
            raise CodexAppServerError("app-server is not running", "launch_failed")
        req_id = self._next_id
        self._next_id += 1
        message: dict[str, Any] = {"id": req_id, "method": method}
        if params is not None:
            message["params"] = params
        self._proc.stdin.write(json.dumps(message, separators=(",", ":")) + "\n")
        self._proc.stdin.flush()

        deadline = time.monotonic() + self.timeout_seconds
        while time.monotonic() < deadline:
            try:
                reply = self._queue.get(timeout=0.25)
            except queue.Empty:
                if self._proc.poll() is not None:
                    raise CodexAppServerError("app-server exited before replying", "launch_failed")
                continue
            if reply.get("id") != req_id:
                continue
            if "error" in reply:
                error = reply["error"]
                rpc_code = error.get("code") if isinstance(error, dict) else None
                raise CodexAppServerError(f"{method} failed", "api_error", rpc_code=rpc_code)
            return reply.get("result")
        raise CodexAppServerError(f"{method} timed out", "timeout")

    def read_account(self) -> dict[str, Any]:
        result = self.request("account/read", {"refreshToken": False})
        return result if isinstance(result, dict) else {}

    def read_rate_limits(self) -> dict[str, Any]:
        result = self.request("account/rateLimits/read")
        return result if isinstance(result, dict) else {}

    def read_usage(self) -> dict[str, Any]:
        result = self.request("account/usage/read")
        return result if isinstance(result, dict) else {}


def local_now() -> datetime:
    return datetime.now().astimezone()


def sanitize_unique_ids(value: str) -> str:
    return UNIQUE_ID_RE.sub("<id>", value)


def from_epoch(seconds: int | float | None) -> datetime | None:
    if seconds is None:
        return None
    try:
        return datetime.fromtimestamp(float(seconds)).astimezone()
    except (OSError, OverflowError, ValueError):
        return None


def iso_timestamp_to_epoch_seconds(value: str | None) -> int | None:
    if not value:
        return None
    try:
        normalized = value[:-1] + "+00:00" if value.endswith("Z") else value
        return int(datetime.fromisoformat(normalized).timestamp())
    except ValueError:
        return None


def format_dt(dt: datetime | None) -> str:
    if dt is None:
        return "--"
    now = local_now()
    if dt.date() == now.date():
        return dt.strftime("%H:%M")
    return dt.strftime("%m-%d %H:%M")


def default_reset_credits_snapshot(status: str = "not_found", message: str = "") -> dict[str, Any]:
    return {
        "reset_credits_status": status,
        "reset_credits_message": message,
        "reset_credits_available_count": None,
        "reset_credits": [],
        "reset_credits_tooltip": "",
    }


def default_reset_credits_cache_path(codex_home: Path) -> Path:
    return codex_home / "trafficmonitor" / "reset_credits_cache.json"


def reset_credits_snapshot_from_cache(cache_payload: dict[str, Any], language: str) -> dict[str, Any] | None:
    if cache_payload.get("schema_version") != 1:
        return None
    available_count_raw = cache_payload.get("reset_credits_available_count")
    try:
        available_count = int(available_count_raw)
    except (TypeError, ValueError):
        available_count = None

    raw_credits = cache_payload.get("reset_credits")
    if not isinstance(raw_credits, list):
        return None
    credits: list[dict[str, str]] = []
    for item in raw_credits:
        if not isinstance(item, dict):
            continue
        credits.append(
            {
                "status": str(item.get("status") or "--"),
                "title": str(item.get("title") or "--"),
                "granted_at": str(item.get("granted_at") or "--"),
                "expires_at": str(item.get("expires_at") or "--"),
            }
        )
    if available_count is None:
        available_count = len([credit for credit in credits if credit["status"] == "available"]) if credits else None

    return {
        "reset_credits_status": "ok",
        "reset_credits_message": localized_text(language, "ok"),
        "reset_credits_available_count": available_count,
        "reset_credits": credits,
        "reset_credits_tooltip": build_reset_credits_tooltip(available_count, credits, language),
    }


def read_fresh_reset_credits_cache(path: Path, ttl_seconds: int, language: str) -> dict[str, Any] | None:
    if ttl_seconds <= 0:
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(payload, dict):
        return None
    try:
        cached_at = float(payload.get("cached_at_epoch"))
    except (TypeError, ValueError):
        return None
    if local_now().timestamp() - cached_at > ttl_seconds:
        return None
    return reset_credits_snapshot_from_cache(payload, language)


def write_reset_credits_cache(path: Path, snapshot: dict[str, Any]) -> None:
    payload = {
        "schema_version": 1,
        "cached_at_epoch": int(local_now().timestamp()),
        "reset_credits_available_count": snapshot.get("reset_credits_available_count"),
        "reset_credits": snapshot.get("reset_credits") if isinstance(snapshot.get("reset_credits"), list) else [],
    }
    try:
        write_json_atomic(path, payload)
    except OSError:
        pass


def read_codex_access_token(codex_home: Path) -> str | None:
    auth_path = codex_home / "auth.json"
    try:
        payload = json.loads(auth_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None

    tokens = payload.get("tokens")
    if not isinstance(tokens, dict):
        return None
    access_token = tokens.get("access_token")
    if not isinstance(access_token, str) or not access_token.strip():
        return None
    return access_token


def fetch_reset_credits_response(access_token: str, timeout_seconds: float = RESET_CREDITS_TIMEOUT_SECONDS) -> dict[str, Any]:
    request = urllib.request.Request(
        RESET_CREDITS_URL,
        headers={
            "Accept": "application/json",
            "Authorization": f"Bearer {access_token}",
            "User-Agent": "TrafficMonitor-CodexUsage/0.1",
        },
        method="GET",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout_seconds) as response:
            charset = response.headers.get_content_charset() or "utf-8"
            body = response.read(1024 * 1024).decode(charset, errors="replace")
    except urllib.error.HTTPError as exc:
        if exc.code == 401:
            raise ResetCreditsUnauthorizedError() from None
        raise ResetCreditsRequestError(f"http_status:{exc.code}") from None
    except (OSError, TimeoutError) as exc:
        raise ResetCreditsRequestError(type(exc).__name__) from None

    try:
        payload = json.loads(body)
    except json.JSONDecodeError as exc:
        raise ResetCreditsRequestError(type(exc).__name__) from None
    if not isinstance(payload, dict):
        raise ResetCreditsRequestError("unexpected_response")
    return payload


def local_datetime_from_utc_value(value: Any) -> datetime | None:
    if value is None or value == "":
        return None

    seconds: float | None = None
    if isinstance(value, int | float):
        seconds = float(value)
    elif isinstance(value, str) and re.fullmatch(r"\d+(\.\d+)?", value.strip()):
        seconds = float(value.strip())

    if seconds is not None:
        if seconds > 100_000_000_000:
            seconds /= 1000
        try:
            return datetime.fromtimestamp(seconds, tz=timezone.utc).astimezone()
        except (OSError, OverflowError, ValueError):
            return None

    try:
        text = str(value).strip()
        normalized = text[:-1] + "+00:00" if text.endswith("Z") else text
        dt = datetime.fromisoformat(normalized)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone()


def format_reset_credit_dt(value: Any) -> str:
    dt = local_datetime_from_utc_value(value)
    if dt is None:
        return "--"
    return dt.strftime("%Y-%m-%d %H:%M")


def normalize_reset_credit(credit: Any) -> dict[str, str] | None:
    if not isinstance(credit, dict):
        return None
    return {
        "status": str(credit.get("status") or "--"),
        "title": str(credit.get("title") or "--"),
        "granted_at": format_reset_credit_dt(credit.get("granted_at")),
        "expires_at": format_reset_credit_dt(credit.get("expires_at")),
    }


def build_reset_credits_tooltip(
    available_count: int | None,
    credits: list[dict[str, str]],
    language: str = DEFAULT_LANGUAGE,
) -> str:
    if available_count is None:
        return ""

    lines = [localized_text(language, "reset_credits_header").format(count=available_count)]
    for index, credit in enumerate(credits, start=1):
        lines.append(f"  {index}. {credit['status']} | {credit['title']}")
        lines.append(
            f"     {localized_text(language, 'reset_credit_granted')} {credit['granted_at']}"
            f"    {localized_text(language, 'reset_credit_expires')} {credit['expires_at']}"
        )
    return "\r\n".join(lines) + "\r\n"


def collect_reset_credits(
    codex_home: Path,
    language: str = DEFAULT_LANGUAGE,
    mode: str = "enabled",
    cache_path: Path | None = None,
    cache_ttl_seconds: int = RESET_CREDITS_CACHE_TTL_SECONDS,
) -> dict[str, Any]:
    if mode != "enabled":
        return default_reset_credits_snapshot("disabled")

    cache_path = cache_path or default_reset_credits_cache_path(codex_home)
    cached = read_fresh_reset_credits_cache(cache_path, cache_ttl_seconds, language)
    if cached is not None:
        return cached

    access_token = read_codex_access_token(codex_home)
    if access_token is None:
        return default_reset_credits_snapshot("missing_auth")

    try:
        payload = fetch_reset_credits_response(access_token, RESET_CREDITS_TIMEOUT_SECONDS)
    except ResetCreditsUnauthorizedError:
        return default_reset_credits_snapshot("unauthorized", localized_text(language, "unauthorized"))
    except ResetCreditsRequestError as exc:
        return default_reset_credits_snapshot("error", str(exc))

    raw_credits = payload.get("credits")
    if not isinstance(raw_credits, list):
        raw_credits = []
    credits = [credit for credit in (normalize_reset_credit(item) for item in raw_credits) if credit is not None]

    raw_available_count = payload.get("available_count")
    available_count: int | None
    try:
        available_count = int(raw_available_count)
    except (TypeError, ValueError):
        available_count = len([credit for credit in credits if credit["status"] == "available"]) if credits else None

    snapshot = {
        "reset_credits_status": "ok",
        "reset_credits_message": localized_text(language, "ok"),
        "reset_credits_available_count": available_count,
        "reset_credits": credits,
        "reset_credits_tooltip": build_reset_credits_tooltip(available_count, credits, language),
    }
    write_reset_credits_cache(cache_path, snapshot)
    return snapshot


def format_dt_relative_to(dt: datetime | None, now: datetime) -> str:
    if dt is None:
        return "--"
    if dt.date() == now.date():
        return dt.strftime("%H:%M")
    return dt.strftime("%m-%d %H:%M")


def reset_display_for_limits(
    primary_reset: datetime | None,
    secondary_reset: datetime | None,
    stale: bool,
    now: datetime,
    language: str = DEFAULT_LANGUAGE,
) -> str:
    both_resets_expired = (
        primary_reset is not None
        and primary_reset <= now
        and secondary_reset is not None
        and secondary_reset <= now
    )
    prefix = localized_text(language, "old_prefix") if stale or both_resets_expired else ""
    return (
        f"{prefix}5h {format_dt_relative_to(primary_reset, now)}"
        f" / {localized_text(language, 'weekly_reset_label')} {format_dt_relative_to(secondary_reset, now)}"
    )


def format_duration(seconds: int | float | None, language: str = DEFAULT_LANGUAGE) -> str:
    if seconds is None:
        return "--"
    seconds = int(seconds)
    if seconds <= 0:
        return localized_text(language, "reset_done")
    days, rem = divmod(seconds, 86400)
    hours, rem = divmod(rem, 3600)
    minutes = rem // 60
    if days:
        return f"{days}d{hours}h"
    if hours:
        return f"{hours}h{minutes}m"
    return f"{minutes}m"


def format_tokens(value: int | float | None) -> str:
    if value is None:
        return "--"
    value = int(value)
    sign = "-" if value < 0 else ""
    value = abs(value)
    if value >= 1_000_000_000:
        return f"{sign}{value / 1_000_000_000:.2f}B"
    if value >= 1_000_000:
        return f"{sign}{value / 1_000_000:.1f}M"
    if value >= 10_000:
        return f"{sign}{value / 1_000:.0f}K"
    if value >= 1_000:
        return f"{sign}{value / 1_000:.1f}K"
    return f"{sign}{value}"


def brace_json_objects(text: str) -> Iterable[dict[str, Any]]:
    for start in [m.start() for m in re.finditer(r"\{", text)]:
        depth = 0
        in_string = False
        escaped = False
        for offset, ch in enumerate(text[start:], start=start):
            if in_string:
                if escaped:
                    escaped = False
                elif ch == "\\":
                    escaped = True
                elif ch == '"':
                    in_string = False
                continue
            if ch == '"':
                in_string = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    candidate = text[start : offset + 1]
                    try:
                        yield json.loads(candidate)
                    except json.JSONDecodeError:
                        pass
                    break


def sqlite_connect_ro(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"file:{path}?mode=ro", uri=True)


def candidate_log_dbs(codex_home: Path) -> list[Path]:
    return [
        codex_home / "logs_2.sqlite",
        codex_home / "sqlite" / "logs_2.sqlite",
    ]


def candidate_state_dbs(codex_home: Path) -> list[Path]:
    return [
        codex_home / "state_5.sqlite",
        codex_home / "sqlite" / "state_5.sqlite",
    ]


def iso_timestamp_to_epoch_milliseconds(value: str | None) -> int | None:
    if not value:
        return None
    try:
        normalized = value[:-1] + "+00:00" if value.endswith("Z") else value
        return int(datetime.fromisoformat(normalized).timestamp() * 1000)
    except ValueError:
        return None


def normalize_rollout_path(codex_home: Path, value: Any) -> Path | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    if text.startswith("\\\\?\\"):
        text = text[4:]
    path = Path(text).expanduser()
    if not path.is_absolute():
        path = codex_home / path
    return path


def token_usage_totals(payload: dict[str, Any]) -> dict[str, int]:
    info = payload.get("info") or {}
    usage = info.get("total_token_usage") or {}

    def token_int(key: str) -> int:
        try:
            return int(usage.get(key) or 0)
        except (TypeError, ValueError):
            return 0

    return {
        "input": token_int("input_tokens"),
        "output": token_int("output_tokens"),
        "cached": token_int("cached_input_tokens"),
    }


def detailed_token_usage_totals(payload: dict[str, Any]) -> dict[str, int]:
    """Return cumulative token categories needed for local model cost estimates."""
    info = payload.get("info") or {}
    usage = info.get("total_token_usage") or {}

    def token_int(key: str) -> int:
        try:
            return max(0, int(usage.get(key) or 0))
        except (TypeError, ValueError):
            return 0

    return {
        "input": token_int("input_tokens"),
        "cached": token_int("cached_input_tokens"),
        "cache_write": token_int("cache_write_input_tokens"),
        "output": token_int("output_tokens"),
    }


def zero_detailed_token_usage() -> dict[str, int]:
    return {"input": 0, "cached": 0, "cache_write": 0, "output": 0}


def model_from_turn_context(obj: dict[str, Any]) -> str | None:
    if obj.get("type") != "turn_context":
        return None
    payload = obj.get("payload") or {}
    if not isinstance(payload, dict):
        return None
    model = payload.get("model")
    if not isinstance(model, str):
        return None
    model = model.strip()
    if not model or any(ch in model for ch in "\r\n\x00"):
        return None
    return model


def model_pricing(model: str) -> dict[str, float | None] | None:
    normalized = model.strip().lower().removeprefix("codex/")
    normalized = API_PRICING_ALIASES.get(normalized, normalized)
    if normalized in API_PRICING_USD_PER_MILLION:
        return API_PRICING_USD_PER_MILLION[normalized]
    for canonical, prices in API_PRICING_USD_PER_MILLION.items():
        suffix = normalized.removeprefix(canonical + "-")
        if suffix != normalized and re.fullmatch(r"\d{4}-\d{2}-\d{2}", suffix):
            return prices
    return None


def format_usd(value: float | None) -> str:
    if value is None:
        return "--"
    if value < 0.01:
        return f"${value:.4f}"
    return f"${value:.2f}"


def estimate_model_usage(model: str, usage: dict[str, int]) -> dict[str, Any]:
    """Estimate one model's Standard API text cost without treating unknown data as free."""
    input_tokens = max(0, int(usage.get("input") or 0))
    cached_tokens = max(0, int(usage.get("cached") or 0))
    cache_write_tokens = max(0, int(usage.get("cache_write") or 0))
    output_tokens = max(0, int(usage.get("output") or 0))
    total_tokens = input_tokens + output_tokens
    result: dict[str, Any] = {
        "model": model,
        "input_tokens": input_tokens,
        "cached_input_tokens": cached_tokens,
        "cache_write_input_tokens": cache_write_tokens,
        "output_tokens": output_tokens,
        "total_tokens": total_tokens,
        "api_cost_usd": None,
        "api_cost_display": "--",
        "priced_tokens": 0,
        "unpriced_tokens": total_tokens,
        "pricing_status": "unpriced",
    }
    if cached_tokens + cache_write_tokens > input_tokens:
        return result

    prices = model_pricing(model)
    if prices is None:
        return result

    regular_tokens = input_tokens - cached_tokens - cache_write_tokens
    cost = (
        regular_tokens * float(prices["input"] or 0.0)
        + cached_tokens * float(prices["cached"] or 0.0)
        + output_tokens * float(prices["output"] or 0.0)
    ) / 1_000_000
    priced_tokens = regular_tokens + cached_tokens + output_tokens
    if cache_write_tokens:
        cache_write_price = prices["cache_write"]
        if cache_write_price is not None:
            cost += cache_write_tokens * cache_write_price / 1_000_000
            priced_tokens += cache_write_tokens

    unpriced_tokens = total_tokens - priced_tokens
    result.update(
        {
            "api_cost_usd": round(cost, 9),
            "api_cost_display": format_usd(cost),
            "priced_tokens": priced_tokens,
            "unpriced_tokens": unpriced_tokens,
            "pricing_status": "priced" if unpriced_tokens == 0 else "partial",
        }
    )
    return result


def model_usage_totals(model_usage: dict[str, dict[str, int]]) -> dict[str, int]:
    totals = zero_detailed_token_usage()
    for usage in model_usage.values():
        for key in totals:
            totals[key] += max(0, int(usage.get(key) or 0))
    return totals


def estimate_model_usage_summary(model_usage: dict[str, dict[str, int]]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    rows = [estimate_model_usage(model, usage) for model, usage in model_usage.items()]
    rows.sort(key=lambda row: (-int(row["total_tokens"]), str(row["model"]).lower()))
    total_tokens = sum(int(row["total_tokens"]) for row in rows)
    priced_tokens = sum(int(row["priced_tokens"]) for row in rows)
    unpriced_tokens = sum(int(row["unpriced_tokens"]) for row in rows)
    total_cost = sum(float(row["api_cost_usd"] or 0.0) for row in rows)
    coverage_percent = round(priced_tokens * 100 / total_tokens) if total_tokens else 0
    return rows, {
        "api_cost_usd": round(total_cost, 9),
        "api_cost_display": format_usd(total_cost),
        "priced_tokens": priced_tokens,
        "unpriced_tokens": unpriced_tokens,
        "coverage_percent": coverage_percent,
    }


def build_model_usage_tooltip(
    rows: list[dict[str, Any]], summary: dict[str, Any], language: str
) -> str:
    if not rows:
        return ""
    lines = [localized_text(language, "model_usage_header")]
    for row in rows[:MAX_MODEL_ROWS_IN_TOOLTIP]:
        model = str(row["model"] or localized_text(language, "unknown_model"))
        status = str(row["pricing_status"])
        if status == "priced":
            cost = str(row["api_cost_display"])
        elif status == "partial":
            cost = f"{row['api_cost_display']} ({localized_text(language, 'partial')})"
        else:
            cost = localized_text(language, "unpriced")
        lines.append(f"  {model}: {format_tokens(row['total_tokens'])} Token | {cost}")
    hidden_count = len(rows) - MAX_MODEL_ROWS_IN_TOOLTIP
    if hidden_count > 0:
        lines.append("  " + localized_text(language, "more_models").format(count=hidden_count))
    lines.append(
        localized_text(language, "api_cost_summary").format(
            cost=summary["api_cost_display"], coverage=summary["coverage_percent"]
        )
    )
    lines.append(
        localized_text(language, "api_cost_price_note").format(catalog_as_of=API_PRICING_CATALOG_AS_OF)
    )
    return "\r\n".join(lines)


def scan_rollout_token_usage(
    path: Path,
    start_ms: int,
    end_ms: int,
    created_ms: int | None,
) -> tuple[dict[str, int] | None, int]:
    if not path.exists():
        return None, 0

    baseline: dict[str, int] | None = None
    latest: dict[str, int] | None = None
    latest_before_start: dict[str, int] | None = None
    event_count = 0
    try:
        with path.open("rb") as handle:
            for raw_line in handle:
                line = raw_line.decode("utf-8", errors="replace")
                if '"token_count"' not in line:
                    continue
                try:
                    obj = json.loads(line)
                except json.JSONDecodeError:
                    continue
                payload = obj.get("payload") or {}
                if payload.get("type") != "token_count":
                    continue
                event_ms = iso_timestamp_to_epoch_milliseconds(obj.get("timestamp"))
                if event_ms is None or event_ms >= end_ms:
                    continue
                totals = token_usage_totals(payload)
                if event_ms < start_ms:
                    latest_before_start = totals
                    continue
                event_count += 1
                if baseline is None:
                    baseline = {"input": 0, "output": 0, "cached": 0}
                    if created_ms is None or created_ms < start_ms:
                        baseline = latest_before_start or totals
                latest = totals
    except OSError:
        return None, event_count

    if latest is None or baseline is None:
        return None, event_count
    return {
        "input": max(0, latest["input"] - baseline["input"]),
        "output": max(0, latest["output"] - baseline["output"]),
        "cached": max(0, latest["cached"] - baseline["cached"]),
    }, event_count


def scan_rollout_model_usage(
    path: Path,
    start_ms: int,
    end_ms: int,
    created_ms: int | None,
) -> tuple[dict[str, dict[str, int]] | None, int]:
    """Attribute each daily cumulative-token delta to the active turn-context model."""
    if not path.exists():
        return None, 0

    current_model = ""
    latest_before_start: dict[str, int] | None = None
    previous: dict[str, int] | None = None
    by_model: dict[str, dict[str, int]] = {}
    event_count = 0
    try:
        with path.open("rb") as handle:
            for raw_line in handle:
                line = raw_line.decode("utf-8", errors="replace")
                if '"turn_context"' not in line and '"token_count"' not in line:
                    continue
                try:
                    obj = json.loads(line)
                except json.JSONDecodeError:
                    continue
                turn_model = model_from_turn_context(obj)
                if turn_model is not None:
                    current_model = turn_model
                    continue

                payload = obj.get("payload") or {}
                if not isinstance(payload, dict) or payload.get("type") != "token_count":
                    continue
                event_ms = iso_timestamp_to_epoch_milliseconds(obj.get("timestamp"))
                if event_ms is None or event_ms >= end_ms:
                    continue
                totals = detailed_token_usage_totals(payload)
                if event_ms < start_ms:
                    latest_before_start = totals
                    continue

                event_count += 1
                if previous is None:
                    if created_ms is None or created_ms < start_ms:
                        previous = latest_before_start or totals
                    else:
                        previous = zero_detailed_token_usage()
                delta = {key: max(0, totals[key] - previous[key]) for key in totals}
                previous = totals
                model = current_model or ""
                model_totals = by_model.setdefault(model, zero_detailed_token_usage())
                for key, value in delta.items():
                    model_totals[key] += value
    except OSError:
        return None, event_count

    if previous is None:
        return None, event_count
    return by_model, event_count


def find_today_model_usage_from_rollouts(
    codex_home: Path, day: datetime
) -> tuple[dict[str, dict[str, int]] | None, str, int]:
    start = datetime(day.year, day.month, day.day, tzinfo=day.tzinfo)
    end = start + timedelta(days=1)
    start_ms = int(start.timestamp() * 1000)
    end_ms = int(end.timestamp() * 1000)
    best_updated = -1
    best_result: tuple[dict[str, dict[str, int]] | None, str, int] = (None, "rollouts:no_state_db", 0)

    for db in candidate_state_dbs(codex_home):
        if not db.exists():
            continue
        try:
            con = sqlite_connect_ro(db)
            try:
                max_updated = con.execute("select coalesce(max(updated_at), 0) from threads").fetchone()[0] or 0
                rows = con.execute(
                    """
                    select id, rollout_path, created_at_ms, created_at, updated_at_ms, updated_at
                    from threads
                    where coalesce(updated_at_ms, updated_at * 1000) >= ?
                      and coalesce(updated_at_ms, updated_at * 1000) < ?
                    """,
                    (start_ms, end_ms),
                ).fetchall()
            finally:
                con.close()
        except sqlite3.Error:
            continue

        if max_updated < best_updated:
            continue
        best_updated = max_updated
        model_usage: dict[str, dict[str, int]] = {}
        threads_with_tokens = 0
        for _thread_id, rollout_path, created_at_ms, created_at, _updated_at_ms, _updated_at in rows:
            path = normalize_rollout_path(codex_home, rollout_path)
            if path is None:
                continue
            try:
                created_ms = int(created_at_ms) if created_at_ms is not None else None
            except (TypeError, ValueError):
                created_ms = None
            if created_ms is None and created_at is not None:
                try:
                    created_ms = int(created_at) * 1000
                except (TypeError, ValueError):
                    created_ms = None
            usage, _event_count = scan_rollout_model_usage(path, start_ms, end_ms, created_ms)
            if usage is None:
                continue
            threads_with_tokens += 1
            for model, totals in usage.items():
                aggregate = model_usage.setdefault(model, zero_detailed_token_usage())
                for key in aggregate:
                    aggregate[key] += int(totals.get(key) or 0)

        if threads_with_tokens > 0:
            best_result = (model_usage, "rollouts.token_count", threads_with_tokens)
        else:
            best_result = (None, "rollouts:no_token_count", 0)
    return best_result


def find_today_token_breakdown_from_rollouts(codex_home: Path, day: datetime) -> tuple[dict[str, int] | None, str, int]:
    model_usage, source, thread_count = find_today_model_usage_from_rollouts(codex_home, day)
    if model_usage is None:
        return None, source, thread_count
    totals = model_usage_totals(model_usage)
    return {
        "input": totals["input"],
        "output": totals["output"],
        "cached": totals["cached"],
    }, source, thread_count


def account_usage_tokens_for_day(payload: dict[str, Any], day: datetime) -> tuple[int, str] | None:
    buckets = payload.get("dailyUsageBuckets")
    if not isinstance(buckets, list) or not buckets:
        return None

    target_date = day.date()
    selected: tuple[date, str, int] | None = None
    latest_past_bucket: tuple[date, str, int] | None = None
    for bucket in buckets:
        if not isinstance(bucket, dict):
            continue
        start_date = bucket.get("startDate")
        if not isinstance(start_date, str) or not start_date:
            continue
        try:
            bucket_date = date.fromisoformat(start_date)
            tokens = int(bucket.get("tokens"))
        except (TypeError, ValueError):
            continue
        if bucket_date == target_date:
            selected = (bucket_date, start_date, tokens)
            break
        if bucket_date <= target_date and (
            latest_past_bucket is None or bucket_date > latest_past_bucket[0]
        ):
            latest_past_bucket = (bucket_date, start_date, tokens)
    if selected is None:
        selected = latest_past_bucket
    if selected is None:
        return None
    return selected[2], selected[1]


def normalize_token_usage_mode(value: str | None) -> str:
    if value is None:
        return "account"
    normalized = value.strip().lower()
    if normalized in {"local", "rollout", "rollouts", "split", "breakdown"}:
        return "local"
    return "account"


def should_query_app_server_token_usage(codex_home: Path) -> bool:
    return should_query_app_server_rate_limits(codex_home)


def find_today_tokens_from_app_server_usage(
    codex_home: Path, day: datetime, diagnostics: dict[str, Any] | None = None,
) -> tuple[int | None, str, int, str | None]:
    diagnostics = diagnostics if diagnostics is not None else {}
    if not should_query_app_server_token_usage(codex_home):
        diagnostics.update(status="skipped", reason=app_server_skip_reason(codex_home))
        return None, "app-server:account/usage/read:skipped", 0, None
    diagnostics["attempted_at_local"] = local_now().isoformat(timespec="seconds")
    try:
        codex_bin, binary_source = resolve_codex_binary()
        diagnostics.update(binary_source=binary_source, binary_path=sanitize_unique_ids(codex_bin))
        with CodexAppServerClient(codex_bin=codex_bin, timeout_seconds=6.0) as client:
            usage = client.read_usage()
    except (CodexAppServerError, OSError, RuntimeError, ValueError) as exc:
        diagnostics.update(app_server_error_diagnostic(exc))
        return None, "app-server:account/usage/read:error", 0, None
    selected = account_usage_tokens_for_day(usage, day)
    if selected is None:
        diagnostics.update(status="error", error_code="invalid_response")
        return None, "app-server:account/usage/read:no_bucket", 0, None
    diagnostics["status"] = "ok"
    tokens, bucket_date = selected
    return tokens, "app-server:account/usage/read", 1, bucket_date


def find_today_tokens_from_local_sources(
    codex_home: Path,
    day: datetime,
    rollout_model_usage: tuple[dict[str, dict[str, int]] | None, str, int] | None = None,
) -> tuple[int | None, str, int, dict[str, int] | None]:
    if rollout_model_usage is None:
        rollout_model_usage = find_today_model_usage_from_rollouts(codex_home, day)
    model_usage, token_source, token_count = rollout_model_usage
    if model_usage is not None:
        totals = model_usage_totals(model_usage)
        token_breakdown = {
            "input": totals["input"],
            "output": totals["output"],
            "cached": totals["cached"],
        }
        return token_breakdown["input"] + token_breakdown["output"], token_source, token_count, token_breakdown

    tokens, token_source, token_count = find_today_tokens_from_logs(codex_home, day)
    if tokens is None:
        tokens, token_source, token_count = find_today_tokens_from_state(codex_home, day)
    return tokens, token_source, token_count, None


def normalize_session_limit(limit: dict[str, Any]) -> dict[str, Any] | None:
    normalized = dict(limit)
    if "used_percent" not in normalized and "remaining_percent" in normalized:
        try:
            normalized["used_percent"] = 100 - float(normalized["remaining_percent"])
        except (TypeError, ValueError):
            return None
    if "used_percent" not in normalized:
        return None
    if "reset_at" not in normalized and "resets_at" in normalized:
        normalized["reset_at"] = normalized["resets_at"]
    return normalized


def is_main_codex_rate_limit(payload: dict[str, Any]) -> bool:
    limit_id = payload.get("limit_id") or payload.get("limitId")
    nested_limits = payload.get("rate_limits")
    if limit_id is None and isinstance(nested_limits, dict):
        limit_id = nested_limits.get("limit_id") or nested_limits.get("limitId")
    if limit_id is None:
        return True
    return str(limit_id).strip().lower() == "codex"


def normalize_app_server_limit(limit: dict[str, Any]) -> dict[str, Any] | None:
    normalized: dict[str, Any] = {}
    if "usedPercent" in limit:
        normalized["used_percent"] = limit.get("usedPercent")
    if "remainingPercent" in limit:
        normalized["remaining_percent"] = limit.get("remainingPercent")
    if "resetsAt" in limit:
        normalized["reset_at"] = limit.get("resetsAt")
    if "windowDurationMins" in limit:
        normalized["window_minutes"] = limit.get("windowDurationMins")
    elif "windowMinutes" in limit:
        normalized["window_minutes"] = limit.get("windowMinutes")
    return normalize_session_limit(normalized)


def rate_limit_window_minutes(limit: dict[str, Any]) -> int | None:
    try:
        return int(limit.get("window_minutes"))
    except (TypeError, ValueError):
        return None


def classify_rate_limit_windows(limits: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    primary = limits.get("primary") if isinstance(limits.get("primary"), dict) else {}
    secondary = limits.get("secondary") if isinstance(limits.get("secondary"), dict) else {}
    positioned = (("primary", primary), ("secondary", secondary))
    five_hour: dict[str, Any] = {}
    weekly: dict[str, Any] = {}
    recognized_duration = False

    for _, limit in positioned:
        minutes = rate_limit_window_minutes(limit)
        if minutes == FIVE_HOUR_WINDOW_MINUTES:
            five_hour = limit
            recognized_duration = True
        elif minutes == WEEKLY_WINDOW_MINUTES:
            weekly = limit
            recognized_duration = True

    if not recognized_duration:
        return primary, secondary

    # Preserve positional compatibility only for older limits without duration metadata.
    if not five_hour and primary and rate_limit_window_minutes(primary) is None:
        five_hour = primary
    if not weekly and secondary and rate_limit_window_minutes(secondary) is None:
        weekly = secondary
    return five_hour, weekly


def select_app_server_limit(rate_result: dict[str, Any], limit_id: str) -> dict[str, Any] | None:
    by_id = rate_result.get("rateLimitsByLimitId")
    if isinstance(by_id, dict):
        selected = by_id.get(limit_id)
        if isinstance(selected, dict):
            return selected
    fallback = rate_result.get("rateLimits")
    if isinstance(fallback, dict) and is_main_codex_rate_limit(fallback):
        return fallback
    return None


def app_server_rate_limit_event(
    account_result: dict[str, Any],
    rate_result: dict[str, Any],
    limit_id: str = "codex",
    now: int | float | None = None,
) -> RateLimitEvent | None:
    snapshot = select_app_server_limit(rate_result, limit_id)
    if not snapshot:
        return None

    normalized_limits: dict[str, Any] = {}
    primary = snapshot.get("primary")
    if isinstance(primary, dict):
        normalized_primary = normalize_app_server_limit(primary)
        if normalized_primary is not None:
            normalized_limits["primary"] = normalized_primary
    secondary = snapshot.get("secondary")
    if isinstance(secondary, dict):
        normalized_secondary = normalize_app_server_limit(secondary)
        if normalized_secondary is not None:
            normalized_limits["secondary"] = normalized_secondary
    if not normalized_limits:
        return None

    account = account_result.get("account") if isinstance(account_result.get("account"), dict) else {}
    actual_limit_id = str(snapshot.get("limitId") or limit_id)
    payload = {
        "type": "codex.rate_limits",
        "plan_type": snapshot.get("planType") or account.get("planType") or "--",
        "limit_id": actual_limit_id,
        "rate_limits": normalized_limits,
        "code_review_rate_limits": None,
        "rate_limit_reached_type": snapshot.get("rateLimitReachedType"),
        "credits": snapshot.get("credits"),
    }
    event_ts = int(now if now is not None else local_now().timestamp())
    return RateLimitEvent(event_ts, "app-server:account/rateLimits/read", payload)


def session_rate_limit_payload(obj: dict[str, Any]) -> dict[str, Any] | None:
    if obj.get("type") != "event_msg":
        return None
    payload = obj.get("payload")
    if not isinstance(payload, dict) or payload.get("type") != "token_count":
        return None
    rate_limits = obj.get("rate_limits")
    if not isinstance(rate_limits, dict):
        rate_limits = payload.get("rate_limits")
    if not isinstance(rate_limits, dict):
        return None
    if not is_main_codex_rate_limit(rate_limits):
        return None

    primary = rate_limits.get("primary")
    secondary = rate_limits.get("secondary")
    if not isinstance(primary, dict) and not isinstance(secondary, dict):
        return None

    normalized_limits: dict[str, Any] = {}
    if isinstance(primary, dict):
        normalized_primary = normalize_session_limit(primary)
        if normalized_primary is not None:
            normalized_limits["primary"] = normalized_primary
    if isinstance(secondary, dict):
        normalized_secondary = normalize_session_limit(secondary)
        if normalized_secondary is not None:
            normalized_limits["secondary"] = normalized_secondary
    if not normalized_limits:
        return None

    return {
        "type": "codex.rate_limits",
        "plan_type": obj.get("plan_type") or rate_limits.get("plan_type") or "--",
        "rate_limits": normalized_limits,
        "code_review_rate_limits": None,
        "credits": rate_limits.get("credits"),
    }


def candidate_session_jsonl_files(codex_home: Path) -> list[SessionJsonlCandidate]:
    sessions_dir = codex_home / "sessions"
    if not sessions_dir.exists():
        return []
    files: list[SessionJsonlCandidate] = []
    for path in sessions_dir.rglob("*.jsonl"):
        try:
            stat = path.stat()
            if path.is_file() and stat.st_size <= MAX_SESSION_JSONL_BYTES:
                files.append(SessionJsonlCandidate(path=path, mtime=stat.st_mtime))
        except OSError:
            continue
    files.sort(key=lambda candidate: candidate.mtime, reverse=True)
    return files[:MAX_SESSION_JSONL_FILES]


def find_latest_rate_limits_from_sessions(codex_home: Path) -> RateLimitEvent | None:
    best: RateLimitEvent | None = None
    for candidate in candidate_session_jsonl_files(codex_home):
        if isinstance(candidate, SessionJsonlCandidate):
            path = candidate.path
            mtime = candidate.mtime
        else:
            path = candidate
            try:
                mtime = path.stat().st_mtime
            except OSError:
                mtime = 0
        if best is not None and mtime <= best.ts:
            break
        try:
            with path.open("r", encoding="utf-8", errors="ignore") as handle:
                for line in handle:
                    if '"event_msg"' not in line or '"rate_limits"' not in line:
                        continue
                    try:
                        obj = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    payload = session_rate_limit_payload(obj)
                    if payload is None:
                        continue
                    ts = iso_timestamp_to_epoch_seconds(obj.get("timestamp"))
                    if ts is None:
                        try:
                            ts = int(path.stat().st_mtime)
                        except OSError:
                            ts = 0
                    event = RateLimitEvent(ts, f"sessions:{path.name}", payload)
                    if best is None or event.ts > best.ts:
                        best = event
        except OSError:
            continue
    return best


def equivalent_paths(left: Path, right: Path) -> bool:
    try:
        left_text = os.path.normcase(str(left.expanduser().resolve()))
        right_text = os.path.normcase(str(right.expanduser().resolve()))
    except OSError:
        return False
    return left_text == right_text


def should_query_app_server_rate_limits(codex_home: Path) -> bool:
    mode = os.environ.get("CODEX_TRAFFICMONITOR_APP_SERVER", "enabled").strip().lower()
    if mode in {"0", "false", "no", "off", "disabled"}:
        return False
    return equivalent_paths(codex_home, default_codex_home())


def find_latest_rate_limits_from_app_server(diagnostics: dict[str, Any] | None = None) -> RateLimitEvent | None:
    diagnostics = diagnostics if diagnostics is not None else {}
    diagnostics["attempted_at_local"] = local_now().isoformat(timespec="seconds")
    try:
        codex_bin, binary_source = resolve_codex_binary()
        diagnostics.update(binary_source=binary_source, binary_path=sanitize_unique_ids(codex_bin))
        with CodexAppServerClient(codex_bin=codex_bin, timeout_seconds=6.0) as client:
            account = client.read_account()
            rates = client.read_rate_limits()
        event = app_server_rate_limit_event(account, rates, "codex")
    except (CodexAppServerError, OSError, RuntimeError, ValueError) as exc:
        diagnostics.update(app_server_error_diagnostic(exc))
        return None
    if event is None:
        diagnostics.update(status="error", error_code="invalid_response")
    else:
        diagnostics["status"] = "ok"
    return event


def find_latest_rate_limits(codex_home: Path, diagnostics: dict[str, Any] | None = None) -> RateLimitEvent | None:
    diagnostics = diagnostics if diagnostics is not None else {}
    if should_query_app_server_rate_limits(codex_home):
        app_server_event = find_latest_rate_limits_from_app_server(diagnostics=diagnostics)
        if app_server_event is not None:
            return app_server_event
    else:
        diagnostics.update(status="skipped", reason=app_server_skip_reason(codex_home))

    session_event = find_latest_rate_limits_from_sessions(codex_home)
    if session_event is not None:
        return session_event

    best: RateLimitEvent | None = None
    query = """
        select id, ts, feedback_log_body
        from logs
        where feedback_log_body like '%codex.rate_limits%'
           or feedback_log_body like '%usage_limit_reached%'
        order by id desc
        limit 400
    """
    for db in candidate_log_dbs(codex_home):
        if not db.exists():
            continue
        try:
            with sqlite_connect_ro(db) as con:
                for row_id, ts, body in con.execute(query):
                    if not body:
                        continue
                    for obj in brace_json_objects(body):
                        payload: dict[str, Any] | None = None
                        if obj.get("type") == "codex.rate_limits":
                            if not is_main_codex_rate_limit(obj):
                                continue
                            payload = obj
                        elif obj.get("type") == "error" and (obj.get("error") or {}).get("type") == "usage_limit_reached":
                            resets_at = obj.get("resets_at") or (obj.get("error") or {}).get("resets_at")
                            payload = {
                                "type": "codex.rate_limits",
                                "plan_type": obj.get("plan_type") or obj.get("headers", {}).get("X-Codex-Plan-Type"),
                                "rate_limits": {
                                    "allowed": False,
                                    "limit_reached": True,
                                    "primary": {
                                        "used_percent": 100,
                                        "window_minutes": 300,
                                        "reset_at": resets_at,
                                        "reset_after_seconds": obj.get("resets_in_seconds")
                                        or (obj.get("error") or {}).get("resets_in_seconds"),
                                    },
                                    "secondary": {},
                                },
                            }
                        if payload is None:
                            continue
                        event = RateLimitEvent(int(ts or 0), f"{db.name}#{row_id}", payload)
                        if best is None or event.ts > best.ts:
                            best = event
                        break
        except sqlite3.Error:
            continue
    return best


def find_today_tokens_from_logs(codex_home: Path, day: datetime) -> tuple[int | None, str, int]:
    start = datetime(day.year, day.month, day.day, tzinfo=day.tzinfo).timestamp()
    end = (datetime(day.year, day.month, day.day, tzinfo=day.tzinfo) + timedelta(days=1)).timestamp()
    per_turn: dict[str, int] = {}
    pattern = re.compile(r"turn_id=([0-9a-f-]+).*?total_usage_tokens=(\d+)")
    for db in candidate_log_dbs(codex_home):
        if not db.exists():
            continue
        try:
            with sqlite_connect_ro(db) as con:
                rows = con.execute(
                    """
                    select feedback_log_body
                    from logs
                    where ts >= ? and ts < ?
                      and feedback_log_body like '%post sampling token usage%'
                    """,
                    (int(start), int(end)),
                )
                for (body,) in rows:
                    if not body:
                        continue
                    match = pattern.search(body)
                    if not match:
                        continue
                    turn_id, total = match.group(1), int(match.group(2))
                    per_turn[turn_id] = max(per_turn.get(turn_id, 0), total)
        except sqlite3.Error:
            continue
    if not per_turn:
        return None, "logs.post_sampling:no_rows", 0
    return sum(per_turn.values()), "logs.post_sampling", len(per_turn)


def find_today_tokens_from_state(codex_home: Path, day: datetime) -> tuple[int | None, str, int]:
    start = int(datetime(day.year, day.month, day.day, tzinfo=day.tzinfo).timestamp())
    end = int((datetime(day.year, day.month, day.day, tzinfo=day.tzinfo) + timedelta(days=1)).timestamp())
    best_updated = -1
    best_result: tuple[int | None, str, int] = (None, "threads:no_state_db", 0)

    for db in candidate_state_dbs(codex_home):
        if not db.exists():
            continue
        try:
            with sqlite_connect_ro(db) as con:
                max_updated = con.execute("select coalesce(max(updated_at), 0) from threads").fetchone()[0] or 0
                created_rows = con.execute(
                    """
                    select coalesce(sum(tokens_used), 0), count(*)
                    from threads
                    where created_at >= ? and created_at < ?
                    """,
                    (start, end),
                ).fetchone()
                updated_rows = con.execute(
                    """
                    select coalesce(sum(tokens_used), 0), count(*)
                    from threads
                    where updated_at >= ? and updated_at < ?
                    """,
                    (start, end),
                ).fetchone()
        except sqlite3.Error:
            continue

        if max_updated < best_updated:
            continue
        best_updated = max_updated
        created_total, created_count = int(created_rows[0] or 0), int(created_rows[1] or 0)
        updated_total, updated_count = int(updated_rows[0] or 0), int(updated_rows[1] or 0)
        if created_count > 0:
            best_result = (created_total, "threads.created_today", created_count)
        elif updated_count > 0:
            best_result = (updated_total, "threads.updated_today_fallback", updated_count)
        else:
            best_result = (0, "threads.no_today_rows", 0)
    return best_result


def bounded_percent(value: Any) -> int | None:
    try:
        return max(0, min(100, int(round(float(value)))))
    except (TypeError, ValueError):
        return None


def quota_percent_display(
    limit: dict[str, Any] | None,
    stale: bool,
    now: datetime,
    language: str = DEFAULT_LANGUAGE,
) -> tuple[str, int | None, int | None]:
    if not limit:
        return "--", None, None

    used_int = bounded_percent(limit.get("used_percent"))
    remaining_int = bounded_percent(limit.get("remaining_percent"))
    if remaining_int is None and used_int is not None:
        remaining_int = max(0, min(100, 100 - used_int))
    if used_int is None and remaining_int is not None:
        used_int = max(0, min(100, 100 - remaining_int))
    if remaining_int is None:
        return "--", used_int, None

    reset_at = from_epoch(limit.get("reset_at"))
    old = stale or (reset_at is not None and reset_at <= now)
    suffix = localized_text(language, "old_suffix") if old else ""
    return f"{remaining_int}%{suffix}", used_int, remaining_int


def build_snapshot(
    codex_home: Path,
    language: str = DEFAULT_LANGUAGE,
    reset_credits_mode: str = "enabled",
    reset_credits_cache_path: Path | None = None,
    reset_credits_cache_ttl_seconds: int = RESET_CREDITS_CACHE_TTL_SECONDS,
    token_usage_mode: str = "account",
) -> dict[str, Any]:
    language = normalize_language(language)
    requested_token_usage_mode = normalize_token_usage_mode(token_usage_mode)
    quota_diagnostics: dict[str, Any] = {}
    token_diagnostics: dict[str, Any] = {"status": "skipped", "reason": "local_mode"}
    now = local_now()
    generated_at = now.isoformat(timespec="seconds")
    reset_credits = collect_reset_credits(
        codex_home,
        language,
        mode=reset_credits_mode,
        cache_path=reset_credits_cache_path,
        cache_ttl_seconds=reset_credits_cache_ttl_seconds,
    )

    rollout_model_usage = find_today_model_usage_from_rollouts(codex_home, now)
    model_usage, model_usage_source, model_usage_thread_count = rollout_model_usage
    if model_usage is None:
        model_usage_rows_payload: list[dict[str, Any]] = []
        model_cost_summary = {
            "api_cost_usd": 0.0,
            "api_cost_display": format_usd(0.0),
            "priced_tokens": 0,
            "unpriced_tokens": 0,
            "coverage_percent": 0,
        }
        model_usage_tooltip = ""
    else:
        model_usage_rows_payload, model_cost_summary = estimate_model_usage_summary(model_usage)
        model_usage_tooltip = build_model_usage_tooltip(
            model_usage_rows_payload, model_cost_summary, language
        )

    token_breakdown: dict[str, int] | None = None
    token_bucket_date: str | None = None
    actual_token_usage_mode = "local"
    tokens: int | None
    token_source: str
    token_count: int
    if requested_token_usage_mode == "account":
        token_diagnostics = {}
        tokens, token_source, token_count, token_bucket_date = find_today_tokens_from_app_server_usage(
            codex_home, now, diagnostics=token_diagnostics,
        )
        if tokens is not None:
            actual_token_usage_mode = "account"
        else:
            tokens, token_source, token_count, token_breakdown = find_today_tokens_from_local_sources(
                codex_home, now, rollout_model_usage
            )
    else:
        tokens, token_source, token_count, token_breakdown = find_today_tokens_from_local_sources(
            codex_home, now, rollout_model_usage
        )

    event = find_latest_rate_limits(codex_home, diagnostics=quota_diagnostics)
    status = "ok"
    messages: list[str] = []
    plan_type = "--"
    rate_source = "not_found"
    five_display = "--"
    week_display = "--"
    reset_display = "--"
    five_used: int | None = None
    week_used: int | None = None
    five_remaining: int | None = None
    week_remaining: int | None = None
    rate_age_seconds: int | None = None
    rate_recorded_at: str | None = None

    if event is None:
        status = "partial"
        messages.append(localized_text(language, "no_rate_limits"))
    else:
        payload = event.payload
        recorded_at = from_epoch(event.ts)
        rate_recorded_at = recorded_at.isoformat(timespec="seconds") if recorded_at else None
        plan_type = str(payload.get("plan_type") or "--")
        rate_source = sanitize_unique_ids(event.source)
        rate_age_seconds = max(0, int(now.timestamp()) - event.ts)
        stale = rate_age_seconds > STALE_RATE_LIMIT_SECONDS
        if stale:
            status = "stale"
            messages.append(localized_text(language, "stale_rate_limits"))

        limits = payload.get("rate_limits") or {}
        five_hour, weekly = classify_rate_limit_windows(limits)
        five_display, five_used, five_remaining = quota_percent_display(five_hour, stale, now, language)
        week_display, week_used, week_remaining = quota_percent_display(weekly, stale, now, language)

        primary_reset = from_epoch(five_hour.get("reset_at"))
        secondary_reset = from_epoch(weekly.get("reset_at"))
        primary_reset_in = None if primary_reset is None else (primary_reset - now).total_seconds()
        secondary_reset_in = None if secondary_reset is None else (secondary_reset - now).total_seconds()
        reset_display = reset_display_for_limits(primary_reset, secondary_reset, stale, now, language)
        if primary_reset and primary_reset > now:
            messages.append(localized_text(language, "five_hour_resets").format(duration=format_duration(primary_reset_in, language)))
        if secondary_reset and secondary_reset > now:
            messages.append(localized_text(language, "weekly_resets").format(duration=format_duration(secondary_reset_in, language)))

    if tokens is None:
        today_tokens_display = "--"
        if status == "ok":
            status = "partial"
        messages.append(localized_text(language, "no_tokens"))
    else:
        today_tokens_display = format_tokens(tokens)

    if token_breakdown is None:
        today_input_tokens = None
        today_output_tokens = None
        today_cached_input_tokens = None
        today_input_tokens_display = "--"
        today_output_tokens_display = "--"
        today_cached_input_tokens_display = "--"
    else:
        today_input_tokens = token_breakdown["input"]
        today_output_tokens = token_breakdown["output"]
        today_cached_input_tokens = token_breakdown["cached"]
        today_input_tokens_display = format_tokens(today_input_tokens)
        today_output_tokens_display = format_tokens(today_output_tokens)
        today_cached_input_tokens_display = format_tokens(today_cached_input_tokens)

    diagnostic_messages: list[str] = []
    for diagnostic in (quota_diagnostics, token_diagnostics):
        if diagnostic.get("status") == "error":
            diagnostic["message"] = localized_text(language, "app_server_" + diagnostic["error_code"])
    if quota_diagnostics.get("status") == "error":
        key = "live_quota_failed" if event is not None else "live_quota_missing"
        diagnostic_messages.append(localized_text(language, key).format(
            reason=quota_diagnostics["message"], recorded_at=rate_recorded_at or "--",
        ))
    if token_diagnostics.get("status") == "error":
        diagnostic_messages.append(localized_text(language, "live_tokens_failed").format(
            reason=token_diagnostics["message"],
        ))
    if diagnostic_messages and status == "ok":
        status = "partial"
    messages = diagnostic_messages + messages
    message_separator = "; " if language == "en-US" else "；"
    message = message_separator.join(messages) if messages else localized_text(language, "ok")
    snapshot = {
        "schema_version": 1,
        "status": status,
        "message": message,
        "generated_at_local": generated_at,
        "codex_home": str(codex_home),
        "plan_type": plan_type,
        "rate_limits_source": rate_source,
        "rate_limits_recorded_at_local": rate_recorded_at,
        "app_server_rate_limits": quota_diagnostics,
        "app_server_token_usage": token_diagnostics,
        "collection_diagnostics_tooltip": "\r\n".join(diagnostic_messages),
        "rate_limits_age_seconds": rate_age_seconds,
        "rate_limits_age_minutes": None if rate_age_seconds is None else round(rate_age_seconds / 60, 1),
        "five_hour_display": five_display,
        "five_hour_used_percent": five_used,
        "five_hour_remaining_percent": five_remaining,
        "weekly_display": week_display,
        "weekly_used_percent": week_used,
        "weekly_remaining_percent": week_remaining,
        "reset_display": reset_display,
        "today_tokens": tokens,
        "today_tokens_display": today_tokens_display,
        "today_token_mode": actual_token_usage_mode,
        "today_token_source": token_source,
        "today_token_rows": token_count,
        "today_token_bucket_date": token_bucket_date,
        "today_input_tokens": today_input_tokens,
        "today_input_tokens_display": today_input_tokens_display,
        "today_output_tokens": today_output_tokens,
        "today_output_tokens_display": today_output_tokens_display,
        "today_cached_input_tokens": today_cached_input_tokens,
        "today_cached_input_tokens_display": today_cached_input_tokens_display,
        "today_model_usage_source": model_usage_source,
        "today_model_usage_rows": len(model_usage_rows_payload),
        "today_model_usage_threads": model_usage_thread_count,
        "today_model_usage": model_usage_rows_payload,
        "today_model_usage_tooltip": model_usage_tooltip,
        "today_api_cost_currency": "USD",
        "today_api_cost_catalog_as_of": API_PRICING_CATALOG_AS_OF,
        "today_api_cost_usd": model_cost_summary["api_cost_usd"],
        "today_api_cost_display": model_cost_summary["api_cost_display"],
        "today_api_cost_priced_tokens": model_cost_summary["priced_tokens"],
        "today_api_cost_unpriced_tokens": model_cost_summary["unpriced_tokens"],
        "today_api_cost_coverage_percent": model_cost_summary["coverage_percent"],
    }
    snapshot.update(reset_credits)
    return snapshot


def write_json_atomic(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
        os.replace(tmp_name, path)
    finally:
        try:
            if os.path.exists(tmp_name):
                os.unlink(tmp_name)
        except OSError:
            pass


def default_codex_home() -> Path:
    env_home = os.environ.get("CODEX_HOME")
    if env_home:
        return Path(env_home).expanduser()
    return Path.home() / ".codex"


def default_output_path(codex_home: Path) -> Path:
    override = os.environ.get("CODEX_TRAFFICMONITOR_USAGE_JSON")
    if override:
        return Path(override).expanduser()
    return codex_home / "trafficmonitor" / "codex_usage_status.json"


def write_collection_diagnostics(path: Path, snapshot: dict[str, Any]) -> None:
    """Write only structured diagnostics produced by this collector, not raw errors."""
    entries = {
        key: snapshot[key] for key in ("app_server_rate_limits", "app_server_token_usage")
        if snapshot.get(key)
    }
    if not entries:
        return
    entries["rate_limits_source"] = snapshot.get("rate_limits_source")
    entries["rate_limits_recorded_at_local"] = snapshot.get("rate_limits_recorded_at_local")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(f"{local_now():%Y-%m-%d %H:%M:%S} collector " + json.dumps(entries, ensure_ascii=False) + "\n")
    except OSError:
        pass  # A locked/unwritable log must not prevent the status update.


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--codex-home", default=None)
    parser.add_argument("--output", default=None)
    parser.add_argument("--log-path", default=None)
    parser.add_argument("--language", default=DEFAULT_LANGUAGE, choices=["zh-CN", "en-US", "auto"])
    parser.add_argument("--reset-credits-mode", default="enabled", choices=["enabled", "disabled"])
    parser.add_argument("--reset-credits-cache", default=None)
    parser.add_argument("--reset-credits-cache-ttl-seconds", default=RESET_CREDITS_CACHE_TTL_SECONDS, type=int)
    parser.add_argument("--token-usage-mode", default="account", choices=["account", "local"])
    args = parser.parse_args()

    codex_home = Path(args.codex_home).expanduser() if args.codex_home else default_codex_home()
    output = Path(args.output).expanduser() if args.output else default_output_path(codex_home)
    log_path = Path(args.log_path).expanduser() if args.log_path else output.with_name("codex_usage_plugin.log")
    language = normalize_language(args.language)
    reset_credits_cache = Path(args.reset_credits_cache).expanduser() if args.reset_credits_cache else None

    try:
        payload = build_snapshot(
            codex_home,
            language,
            reset_credits_mode=args.reset_credits_mode,
            reset_credits_cache_path=reset_credits_cache,
            reset_credits_cache_ttl_seconds=args.reset_credits_cache_ttl_seconds,
            token_usage_mode=args.token_usage_mode,
        )
    except Exception as exc:  # noqa: BLE001 - this is a background status writer.
        payload = {
            "schema_version": 1,
            "status": "error",
            "message": f"{type(exc).__name__}: {exc}",
            "generated_at_local": local_now().isoformat(timespec="seconds"),
            "five_hour_display": "--",
            "weekly_display": "--",
            "reset_display": localized_text(language, "collection_failed"),
            "today_tokens_display": "--",
            "today_token_mode": normalize_token_usage_mode(args.token_usage_mode),
            "rate_limits_source": "error",
            "today_token_source": "error",
            "today_token_bucket_date": None,
            "today_model_usage_source": "error",
            "today_model_usage_rows": 0,
            "today_model_usage_threads": 0,
            "today_model_usage": [],
            "today_model_usage_tooltip": "",
            "today_api_cost_currency": "USD",
            "today_api_cost_catalog_as_of": API_PRICING_CATALOG_AS_OF,
            "today_api_cost_usd": 0.0,
            "today_api_cost_display": "$0.0000",
            "today_api_cost_priced_tokens": 0,
            "today_api_cost_unpriced_tokens": 0,
            "today_api_cost_coverage_percent": 0,
            "reset_credits_status": "error",
            "reset_credits_message": localized_text(language, "collection_failed"),
            "reset_credits_available_count": None,
            "reset_credits": [],
            "reset_credits_tooltip": "",
        }
    write_json_atomic(output, payload)
    write_collection_diagnostics(log_path, payload)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
