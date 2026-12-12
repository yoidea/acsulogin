"""Exercise the CLI with a fake Keychain and real curl against loopback only."""

import base64
import http.server
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import textwrap
import threading
import unittest
import urllib.parse


SCRIPT = Path(__file__).resolve().parents[1] / "acsu"
class Handler(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        self.server.posts.append((self.path, urllib.parse.parse_qs(
            body.decode("ascii"), keep_blank_values=True, strict_parsing=True)))
        status = self.server.login_status if self.path == "/login" else 200
        self.send_response(status)
        if self.path == "/ealps":
            self.send_header("Location", "/eALPS-Portal/;jsessionid=mock?0")
        self.end_headers()
        if self.path == "/login":
            self.wfile.write(self.server.login_body)

    def log_message(self, *args):
        pass


@unittest.skipUnless(sys.platform == "darwin", "Uses macOS base64 -D and curl")
class AcsuTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join()

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="acsu test ")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.install = self.root / "Cellar/acsulogin/HEAD/bin"
        self.install.mkdir(parents=True)
        shutil.copy2(SCRIPT, self.install / "acsu")
        (self.install / "acsu").chmod(0o555)
        self.script = self.bin / "acsu"
        self.script.symlink_to(self.install / "acsu")
        self.cwd = self.root / "working directory"
        self.cwd.mkdir()
        self.home = self.root / "home"
        self.home.mkdir()
        self.store = self.root / "fake-keychain.json"
        self.log = self.root / "commands.jsonl"
        self.server.posts = []
        self.server.login_status = 200
        self.server.login_body = b"Login Success\n"
        self.env = os.environ.copy()
        self.env.update({
            "HOME": str(self.home),
            "PATH": str(self.bin) + ":/usr/bin:/bin:/usr/sbin:/sbin",
            "ACSU_TEST_STORE": str(self.store),
            "ACSU_TEST_LOG": str(self.log),
            "ACSU_TEST_PORT": str(self.server.server_port),
        })
        for name in ("ACSU_TEST_SECURITY_FAIL", "ACSU_TEST_CURL_EXIT"):
            self.env.pop(name, None)
        self.stub("security", '''
            import shlex
            import sys
            args = sys.argv[1:]
            record = None
            if args == ['-q', '-i']:
                lines = sys.stdin.read().splitlines()
                assert len(lines) == 1, 'Expected one safe command'
                tokens = shlex.split(lines[0])
                command = tokens[0]
                record = tokens[tokens.index('-w') + 1]
            else:
                tokens = args
                command = args[0]
            assert tokens[tokens.index('-s') + 1] == 'com.github.yoidea.acsulogin'
            assert tokens[tokens.index('-a') + 1] == 'default'
            operations = {'add-generic-password': 'store',
                          'find-generic-password': 'read',
                          'delete-generic-password': 'delete'}
            if os.environ.get('ACSU_TEST_SECURITY_FAIL') == operations[command]:
                sys.exit(36)
            store = pathlib.Path(os.environ['ACSU_TEST_STORE'])
            if command == 'add-generic-password':
                assert '-U' in tokens
                assert '-A' not in tokens
                store.write_text(json.dumps(record))
            elif not store.exists():
                sys.exit(44)
            elif command == 'find-generic-password':
                print(json.loads(store.read_text()))
            elif command == 'delete-generic-password':
                store.unlink()
        ''')
        self.stub("curl", '''
            import subprocess
            import sys
            data = sys.stdin.buffer.read()
            if os.environ.get('ACSU_TEST_CURL_EXIT'):
                print('Login Success')
                sys.exit(int(os.environ['ACSU_TEST_CURL_EXIT']))
            endpoints = {
                'https://login.shinshu-u.ac.jp/cgi-bin/Login.cgi': '/login',
                'https://tool-cloud.ealps.shinshu-u.ac.jp/eALPS-Portal/': '/ealps',
            }
            args = sys.argv[1:]
            urls = [arg for arg in args if arg.startswith('https://')]
            assert len(urls) == 1 and urls[0] in endpoints, 'Unexpected endpoint'
            args = ['http://127.0.0.1:' + os.environ['ACSU_TEST_PORT'] + endpoints[arg]
                    if arg in endpoints else arg for arg in args]
            sys.exit(subprocess.run(['/usr/bin/curl', '--disable', '--noproxy', '*',
                                     *args], input=data).returncode)
        ''')
        self.stub("open", "")

    def stub(self, name, body):
        header = """\
import json
import os
import pathlib
import sys
with open(os.environ['ACSU_TEST_LOG'], 'a') as log:
    log.write(json.dumps({'tool': pathlib.Path(sys.argv[0]).name,
                          'args': sys.argv[1:]}) + '\\n')
"""
        target = self.bin / name
        target.write_text("#!" + sys.executable + "\n" + header + textwrap.dedent(body))
        target.chmod(0o755)

    def run_acsu(self, *args, data="", extra=None, trace=False):
        env = self.env.copy()
        env.update(extra or {})
        command = (["/bin/bash", "-x"] if trace else []) + [str(self.script), *args]
        return subprocess.run(command, input=data, text=True, encoding="utf-8",
                              capture_output=True, cwd=self.cwd, env=env, timeout=15)

    def commands(self):
        return [json.loads(line) for line in self.log.read_text().splitlines()] \
            if self.log.exists() else []

    def init(self, uid="dummy-id", pw="dummy-password", **kwargs):
        result = self.run_acsu("init", data=uid + "\n" + pw + "\n", **kwargs)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result

    def assert_login(self, uid, pw, *args):
        result = self.run_acsu(*args)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.server.posts[-2:], [
            ("/login", {"uid": [uid], "pwd": [pw]}),
            ("/ealps", {"j_username": [uid], "password": [pw]}),
        ])
        self.assertIn("ログイン成功", result.stdout)
        self.assertEqual(self.commands()[-1], {
            "tool": "open", "args": [
                "https://tool-cloud.ealps.shinshu-u.ac.jp/eALPS-Portal/;jsessionid=mock?0"]})
        self.assertNotIn(pw, result.stdout + result.stderr)

    def test_passwords_round_trip_through_keychain_and_real_http(self):
        for pw in ["  a  b\\c&d+e=f  ", "*?[abc]", "-n", "-e", "   ",
                   "ends-with-backslash\\", "\t tabs\t ",
                   "'\";$(touch SHOULD_NOT_EXIST)`echo injected`", "@file%=:#/",
                   "パスワード🔑é", "x" * 1000]:
            with self.subTest(password=pw):
                self.init(pw=pw)
                version, uid64, pw64 = json.loads(self.store.read_text()).split(":")
                self.assertEqual(version, "v1")
                self.assertEqual(base64.b64decode(uid64).decode(), "dummy-id")
                self.assertEqual(base64.b64decode(pw64).decode(), pw)
                self.assert_login("dummy-id", pw, "login")
        self.assertEqual(list(self.cwd.iterdir()), [])
        self.assertEqual(list(self.home.iterdir()), [])
        self.assertEqual([p.name for p in self.install.iterdir()], ["acsu"])
        self.assertFalse((self.cwd / "SHOULD_NOT_EXIST").exists())
    def test_id_is_data_and_default_command_logs_in(self):
        uid = "  日本語';&+=\\$(touch SHOULD_NOT_EXIST)  "
        self.init(uid=uid)
        self.assert_login(uid, "dummy-password")
        self.assertFalse((self.cwd / "SHOULD_NOT_EXIST").exists())

    def test_passwords_never_enter_process_arguments_or_trace(self):
        pw = "secret-with-'quotes'-\\-spaces &+="
        initialized = self.init(pw=pw, trace=True)
        self.assertNotIn(pw, initialized.stdout + initialized.stderr)
        self.assert_login("dummy-id", pw, "login")
        encoded = base64.b64encode(pw.encode()).decode()
        for call in self.commands():
            self.assertNotIn(pw, " ".join(call["args"]))
            self.assertNotIn(encoded, " ".join(call["args"]))
        traced = self.run_acsu("login", trace=True)
        self.assertEqual(traced.returncode, 0, traced.stderr)
        self.assertNotIn(pw, traced.stdout + traced.stderr)
        self.assertNotIn(encoded, traced.stdout + traced.stderr)

    def test_init_can_update_without_creating_files(self):
        self.init(pw="old-password")
        self.init(uid="new-id", pw="new-password")
        self.assert_login("new-id", "new-password", "login")
        self.assertEqual(list(self.install.iterdir()), [self.install / "acsu"])

    def test_missing_or_denied_keychain_stops_before_network(self):
        result = self.run_acsu("login")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("acsu init", result.stderr)
        self.init()
        result = self.run_acsu("login", extra={"ACSU_TEST_SECURITY_FAIL": "read"})
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.server.posts, [])

    def test_failed_save_does_not_report_success_or_replace_credentials(self):
        self.init()
        previous = self.store.read_text()
        result = self.run_acsu("init", data="new-id\nnew-password\n",
                               extra={"ACSU_TEST_SECURITY_FAIL": "store"})
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("初期設定が完了", result.stdout)
        self.assertEqual(self.store.read_text(), previous)

    def test_invalid_or_incomplete_input_does_not_save(self):
        for data in ["", "\n", "id\n", "id\n\n", "id\n" + "x" * 4000 + "\n"]:
            with self.subTest(input_size=len(data)):
                result = self.run_acsu("init", data=data)
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse(self.store.exists())
                self.assertEqual(self.commands(), [])

    def test_malformed_record_is_rejected_without_network(self):
        for record in ["not-a-record", "v2:aWQ=:cHc=", "v1::cHc=", "v1:aWQ=:@@@"]:
            with self.subTest(record=record):
                self.store.write_text(json.dumps(record))
                self.assertNotEqual(self.run_acsu("login").returncode, 0)
                self.assertEqual(self.server.posts, [])

    def test_curl_error_cannot_be_mistaken_for_success(self):
        self.init()
        result = self.run_acsu("login", extra={"ACSU_TEST_CURL_EXIT": "22"})
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("ログイン成功", result.stdout)
        self.assertFalse(any(c["tool"] == "open" for c in self.commands()))

    def test_http_error_cannot_be_mistaken_for_success(self):
        self.init()
        self.server.login_status = 500
        result = self.run_acsu("login")
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("ログイン成功", result.stdout)
        self.assertEqual(len(self.server.posts), 1)

    def test_reset_requires_explicit_confirmation_and_is_scoped(self):
        self.init()
        legacy = self.install / "acsu.conf"
        legacy.write_text("legacy setting")
        for data in ["", "\n", "n\n"]:
            self.assertNotEqual(self.run_acsu("reset", data=data).returncode, 0)
            self.assertTrue(self.store.exists())
        self.assertEqual(self.run_acsu("reset", data="yes\n").returncode, 0)
        self.assertFalse(self.store.exists())
        self.assertTrue(legacy.exists())
        self.assertEqual(self.run_acsu("reset", data="y\n").returncode, 0)

    def test_failed_reset_preserves_credentials(self):
        self.init()
        result = self.run_acsu("reset", data="y\n",
                               extra={"ACSU_TEST_SECURITY_FAIL": "delete"})
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("リセット完了", result.stdout)
        self.assertTrue(self.store.exists())

    def test_legacy_files_are_never_executed_or_used(self):
        marker = self.cwd / "LEGACY_EXECUTED"
        for directory in [self.install, self.cwd]:
            (directory / "acsu.conf").write_text('touch "' + str(marker) + '"\n')
            (directory / ".acsupw").write_text("not an encrypted password")
        self.init()
        self.assert_login("dummy-id", "dummy-password", "login")
        self.assertFalse(marker.exists())

    def test_help_and_invalid_arguments_do_not_touch_keychain_or_network(self):
        self.assertEqual(self.run_acsu("--help").returncode, 0)
        self.assertNotEqual(self.run_acsu("typo").returncode, 0)
        self.assertNotEqual(self.run_acsu("login", "extra").returncode, 0)
        self.assertEqual(self.commands(), [])
        self.assertEqual(self.server.posts, [])


if __name__ == "__main__":
    unittest.main()
