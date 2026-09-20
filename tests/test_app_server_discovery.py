import errno
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch, MagicMock

from test_session_rate_limits import load_collector_module


class AppServerDiscoveryTest(unittest.TestCase):
    def setUp(self):
        self.collector = load_collector_module()
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.home = self.root / 'codex-home'
        self.home.mkdir()
        self.desktop = self.root / 'OpenAI' / 'Codex' / 'bin'
        self.now = datetime(2026, 9, 20, 10, tzinfo=timezone(timedelta(hours=8)))
        self.addCleanup(patch.stopall)
        patch.dict(os.environ, {
            'CODEX_HOME': str(self.home), 'LOCALAPPDATA': str(self.root),
            'CODEX_TRAFFICMONITOR_CODEX_BIN': '', 'CODEX_TRAFFICMONITOR_APP_SERVER': 'enabled',
        }).start()
        patch.object(self.collector.sys, 'platform', 'win32').start()
        patch.object(self.collector.shutil, 'which', return_value=None).start()
        patch.object(self.collector, 'local_now', return_value=self.now).start()

    def executable(self, path, mtime=100):
        path.parent.mkdir(parents=True, exist_ok=True)
        # Minimal DOS/PE signature fixture; candidates are inspected, never run.
        path.write_bytes(b'MZ' + bytes(58) + (64).to_bytes(4, 'little') + b'PE\0\0' + bytes(64))
        os.utime(path, (mtime, mtime))
        return path

    def write_local_quota(self, age_hours):
        recorded = self.now - timedelta(hours=age_hours)
        path = self.home / 'sessions' / '2026' / '09' / '18' / 'rollout-example.jsonl'
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps({
            'timestamp': recorded.isoformat(), 'type': 'event_msg',
            'payload': {'type': 'token_count', 'rate_limits': {
                'limit_id': 'codex',
                'primary': {'used_percent': 88, 'window_minutes': 10080,
                            'resets_at': int((self.now + timedelta(days=4)).timestamp())},
            }},
        }) + '\n', encoding='utf-8')
        return recorded

    def snapshot(self, language='zh-CN', token_mode='account'):
        with patch.object(self.collector, 'find_today_tokens_from_local_sources',
                          return_value=(42, 'rollouts.token_count', 1, {'input': 40, 'output': 2, 'cached': 0})):
            return self.collector.build_snapshot(
                self.home, language=language, reset_credits_mode='disabled', token_usage_mode=token_mode,
            )

    def test_explicit_override_precedes_path_and_desktop(self):
        explicit = self.executable(self.root / 'custom' / 'codex.exe')
        self.executable(self.desktop / 'newest' / 'codex.exe', 900)
        with patch.dict(os.environ, {'CODEX_TRAFFICMONITOR_CODEX_BIN': str(explicit)}):
            self.assertEqual(self.collector.resolve_codex_binary(), (str(explicit.resolve()), 'override'))
        self.collector.shutil.which.assert_not_called()

    def test_path_precedes_desktop(self):
        path_cli = self.executable(self.root / 'cli' / 'codex.exe')
        self.executable(self.desktop / 'newest' / 'codex.exe', 900)
        self.collector.shutil.which.return_value = str(path_cli)
        self.assertEqual(self.collector.resolve_codex_binary(), (str(path_cli.resolve()), 'path'))

    def test_missing_path_discovers_latest_valid_desktop_binary(self):
        self.executable(self.desktop / 'zz-old-hash' / 'codex.exe', 100)
        newest = self.executable(self.desktop / 'aa-new-hash' / 'codex.exe', 200)
        broken = self.desktop / 'partial-update' / 'codex.exe'
        broken.parent.mkdir()
        broken.write_bytes(b'MZ incomplete download')
        os.utime(broken, (300, 300))
        self.assertEqual(self.collector.resolve_codex_binary(), (str(newest.resolve()), 'desktop'))

    def test_discovers_replacement_after_desktop_update(self):
        old = self.executable(self.desktop / 'old' / 'codex.exe', 100)
        self.assertEqual(self.collector.resolve_codex_binary()[0], str(old.resolve()))
        new = self.executable(self.desktop / 'new' / 'codex.exe', 200)
        old.unlink()
        self.assertEqual(self.collector.resolve_codex_binary()[0], str(new.resolve()))

    def test_invalid_explicit_override_reports_error_without_silent_substitution(self):
        self.executable(self.desktop / 'valid' / 'codex.exe')
        for invalid in (self.root / 'missing.exe', self.root):
            with self.subTest(path=invalid), patch.dict(os.environ, {'CODEX_TRAFFICMONITOR_CODEX_BIN': str(invalid)}):
                diagnostic = {}
                self.assertIsNone(self.collector.find_latest_rate_limits_from_app_server(diagnostic))
                self.assertEqual(diagnostic['error_code'], 'invalid_override')
                self.assertNotIn('binary_path', diagnostic)

    def test_reproduces_old_12_percent_and_explains_fallback_in_both_languages(self):
        recorded = self.write_local_quota(39)
        recorded_local = recorded.astimezone().isoformat(timespec='seconds')
        for language, warning, quota in (
            ('zh-CN', '实时额度查询失败，正在使用本地记录', '12% 旧'),
            ('en-US', 'Live quota query failed; using local records', '12% stale'),
        ):
            with self.subTest(language=language):
                snapshot = self.snapshot(language)
                self.assertEqual(snapshot['weekly_display'], quota)
                self.assertEqual(snapshot['status'], 'stale')
                self.assertEqual(snapshot['app_server_rate_limits']['error_code'], 'not_found')
                self.assertEqual(snapshot['app_server_token_usage']['error_code'], 'not_found')
                self.assertIn(warning, snapshot['collection_diagnostics_tooltip'])
                self.assertIn(recorded_local, snapshot['collection_diagnostics_tooltip'])
                self.assertEqual(snapshot['rate_limits_recorded_at_local'], recorded_local)

    def test_recent_fallback_is_partial_even_when_local_quota_is_fresh(self):
        self.write_local_quota(1)
        snapshot = self.snapshot()
        self.assertEqual(snapshot['weekly_display'], '12%')
        self.assertEqual(snapshot['status'], 'partial')
        self.assertIn('找不到 Codex 程序', snapshot['message'])

    def test_no_local_record_is_not_claimed_as_successful_fallback(self):
        snapshot = self.snapshot()
        self.assertEqual(snapshot['weekly_display'], '--')
        self.assertIsNone(snapshot['rate_limits_recorded_at_local'])
        self.assertIn('且无可用本地记录', snapshot['collection_diagnostics_tooltip'])

    def test_disabled_and_local_mode_do_not_report_query_failure(self):
        self.write_local_quota(1)
        with patch.dict(os.environ, {'CODEX_TRAFFICMONITOR_APP_SERVER': 'disabled'}):
            snapshot = self.snapshot(token_mode='local')
        self.assertEqual(snapshot['app_server_rate_limits'], {'status': 'skipped', 'reason': 'disabled'})
        self.assertEqual(snapshot['app_server_token_usage'], {'status': 'skipped', 'reason': 'local_mode'})
        self.assertEqual(snapshot['collection_diagnostics_tooltip'], '')
        self.assertEqual(snapshot['status'], 'ok')

    def test_quota_and_account_usage_share_discovered_binary(self):
        executable = self.executable(self.desktop / 'current' / 'codex.exe')
        client = MagicMock()
        client.__enter__.return_value = client
        client.read_account.return_value = {'account': {'planType': 'pro'}}
        client.read_rate_limits.return_value = {'rateLimitsByLimitId': {'codex': {
            'limitId': 'codex', 'primary': {'usedPercent': 94, 'windowDurationMins': 10080,
                                         'resetsAt': int(self.now.timestamp()) + 86400},
        }}}
        client.read_usage.return_value = {'dailyUsageBuckets': [{'startDate': '2026-09-20', 'tokens': 1234}]}
        with patch.object(self.collector, 'CodexAppServerClient', return_value=client) as factory:
            snapshot = self.snapshot()
        self.assertEqual(factory.call_count, 2)
        for call in factory.call_args_list:
            self.assertEqual(call.kwargs['codex_bin'], str(executable.resolve()))
        self.assertEqual(snapshot['weekly_display'], '6%')
        self.assertEqual(snapshot['today_token_mode'], 'account')
        self.assertEqual(snapshot['today_tokens'], 1234)
        self.assertEqual(snapshot['app_server_rate_limits']['status'], 'ok')
        self.assertEqual(snapshot['app_server_token_usage']['binary_source'], 'desktop')
        self.assertEqual(snapshot['collection_diagnostics_tooltip'], '')

    def test_failure_categories_are_preserved_without_raw_secrets(self):
        self.write_local_quota(1)
        secret = 'Authorization: Bearer secret-token cookie=secret-cookie'
        errors = [
            (OSError(errno.ENOEXEC, secret), 'launch_failed'),
            (self.collector.CodexAppServerError(secret, 'timeout'), 'timeout'),
            (self.collector.CodexAppServerError(secret, 'api_error', -32000), 'api_error'),
            (ValueError(secret), 'invalid_response'),
        ]
        with patch.object(self.collector, 'resolve_codex_binary', return_value=('codex.exe', 'desktop')):
            for error, code in errors:
                with self.subTest(code=code), patch.object(self.collector, 'CodexAppServerClient', side_effect=error):
                    snapshot = self.snapshot()
                    for key in ('app_server_rate_limits', 'app_server_token_usage'):
                        self.assertEqual(snapshot[key]['error_code'], code)
                    log = self.root / 'diagnostics.log'
                    self.collector.write_collection_diagnostics(log, snapshot)
                    persisted = json.dumps(snapshot) + log.read_text(encoding='utf-8')
                    self.assertNotIn('secret-token', persisted)
                    self.assertNotIn('secret-cookie', persisted)
                    self.assertIn(code, persisted)

    def test_rpc_error_body_is_not_retained(self):
        client = self.collector.CodexAppServerClient()
        client._proc = SimpleNamespace(stdin=io.StringIO())
        client._queue.put({'id': 1, 'error': {'code': -32001, 'message': 'Bearer secret-token'}})
        with self.assertRaises(self.collector.CodexAppServerError) as raised:
            client.read_rate_limits()
        self.assertEqual(raised.exception.rpc_code, -32001)
        self.assertNotIn('secret-token', str(raised.exception))

    def test_empty_api_result_reports_invalid_response(self):
        client = MagicMock()
        client.__enter__.return_value = client
        client.read_account.return_value = {}
        client.read_rate_limits.return_value = {}
        client.read_usage.return_value = {}
        with patch.object(self.collector, 'resolve_codex_binary', return_value=('codex.exe', 'path')), \
                patch.object(self.collector, 'CodexAppServerClient', return_value=client):
            snapshot = self.snapshot()
        self.assertEqual(snapshot['app_server_rate_limits']['error_code'], 'invalid_response')
        self.assertEqual(snapshot['app_server_token_usage']['error_code'], 'invalid_response')

    def test_real_stdio_handshake_and_timeout_cleanup(self):
        # Exercise real pipes and a child that stays alive after replying, so an
        # incorrect close order cannot hide behind in-memory StringIO mocks.
        server = self.root / 'fake_server.py'
        server.write_text('''import json, sys
ready = False
for line in sys.stdin:
    req = json.loads(line)
    method = req['method']
    if method == 'initialized':
        ready = True
        continue
    if method == 'never-reply':
        continue
    result = {} if method == 'initialize' else {'ready': ready}
    print(json.dumps({'id': req['id'], 'result': result}), flush=True)
''', encoding='utf-8')
        real_popen = subprocess.Popen
        children = []

        def spawn(argv, **kwargs):
            child = real_popen([sys.executable, '-u', str(server)], **kwargs)
            children.append(child)
            return child

        with patch.object(self.collector.subprocess, 'Popen', side_effect=spawn):
            started = time.monotonic()
            with self.collector.CodexAppServerClient(timeout_seconds=2) as client:
                self.assertEqual(client.read_account(), {'ready': True})
            self.assertIsNotNone(children[-1].poll())
            self.assertLess(time.monotonic() - started, 6)
            with self.collector.CodexAppServerClient(timeout_seconds=2) as client:
                client.timeout_seconds = 0.1
                with self.assertRaises(self.collector.CodexAppServerError) as raised:
                    client.request('never-reply')
                self.assertEqual(raised.exception.code, 'timeout')
            self.assertIsNotNone(children[-1].poll())


if __name__ == '__main__':
    unittest.main()
