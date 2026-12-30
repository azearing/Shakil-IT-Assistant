"""Capture tool tests. Commands are never run: a fake runner returns canned bytes, and Popen is mocked."""
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import fixtures as fx  # noqa: E402
import capture_fixtures as cf  # noqa: E402
from parsers import parse_dns  # noqa: E402
from policy import validate  # noqa: E402

READ_VERBS = re.compile(r"^(Get|Test|Resolve|Select|Format|Where|Measure)-")
POLICY_VERIFY_OVERLAP = {"sfc /verifyonly", "DISM /Online /Cleanup-Image /CheckHealth", "chkdsk C: /scan"}
PS_NATIVE_PREFIX = ("sfc ", "DISM ", "chkdsk ", "$PSVersionTable")


def fake_runner(responses):
    def runner(command, timeout=120):
        r = responses.get(command, {})
        return {"stdout": r.get("stdout", b""), "stderr": r.get("stderr", b""),
                "returncode": r.get("returncode", 0), "timed_out": r.get("timed_out", False),
                "duration": r.get("duration", 0.5)}
    return runner


def pick(*ids):
    return [c for c in cf.allowed_commands(deep=True) if c[0] in ids]


class TestGuard(unittest.TestCase):
    def test_every_capture_command_is_read_only_in_form(self):
        for cid, cmd, _ in cf.allowed_commands(deep=True):
            cf.assert_read_only(cmd)
            if validate(cmd)[0]:
                # The repair policy also approves these as read-only verification steps. Pin the set
                # so a new overlap (a repair-only command slipping into capture) fails the test.
                self.assertIn(cmd, POLICY_VERIFY_OVERLAP, f"{cid} is on the repair policy")
            if cmd.startswith(PS_NATIVE_PREFIX):
                continue
            for segment in cmd.split("|"):
                self.assertRegex(segment.strip(), READ_VERBS, f"{cid}: non-read segment {segment!r}")

    def test_forbidden_and_unlisted_commands_are_refused(self):
        for bad in ["sfc /scannow", "DISM /Online /Cleanup-Image /RestoreHealth",
                    "Set-Service -Name Dhcp -StartupType Disabled", "Remove-Item C:\\temp\\x",
                    "reg add HKLM\\Software\\x", "chkdsk C: /f", "netsh winsock reset",
                    "Get-Service | Stop-Service", "Get-Process"]:
            with self.assertRaises(cf.UnsafeCommandError, msg=bad):
                cf.assert_read_only(bad)


class TestConsentReviewExport(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.out = Path(self.tmp.name)
        self.quiet = lambda *a, **k: None

    def tearDown(self):
        self.tmp.cleanup()

    def test_no_consent_runs_nothing(self):
        runner = mock.Mock()
        result = cf.interactive(self.out, input_fn=lambda p="": "no", runner=runner, print_fn=self.quiet)
        self.assertIsNone(result)
        runner.assert_not_called()
        self.assertEqual(list(self.out.iterdir()), [])

    def test_exclude_then_keep_local_creates_no_zip(self):
        answers = iter(["YES", "disks", ""])
        runner = fake_runner({})
        with mock.patch.object(cf, "allowed_commands", return_value=pick("disks", "os", "system_versions")):
            session = cf.interactive(self.out, input_fn=lambda p="": next(answers), runner=runner,
                                     print_fn=self.quiet)
        self.assertTrue(session.is_dir())
        self.assertFalse((session / "disks.txt").exists())
        self.assertTrue((session / "os.txt").exists())
        self.assertEqual(list(self.out.glob("*.zip")), [])
        manifest = json.loads((session / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["excluded_by_reviewer"], ["disks"])

    def test_zip_only_after_typing_export(self):
        answers = iter(["YES", "", "EXPORT"])
        with mock.patch.object(cf, "allowed_commands", return_value=pick("os", "system_versions")):
            zip_path = cf.interactive(self.out, input_fn=lambda p="": next(answers), runner=fake_runner({}),
                                      print_fn=self.quiet)
        self.assertEqual(zip_path.suffix, ".zip")
        self.assertTrue(zip_path.exists())


class TestPermissionAndTimeout(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def test_access_denied_is_flagged_incomplete(self):
        runner = fake_runner({"sfc /verifyonly": {"stdout": fx.SFC_DENIED.encode(), "returncode": 1}})
        m = cf.capture(pick("sfc_verifyonly"), Path(self.tmp.name) / "s", runner=runner,
                       redactor=cf.Redactor("alice", "PC1"))
        entry = m["commands"][0]
        self.assertEqual(entry["status"], "access_denied")
        self.assertTrue(entry["access_denied"])
        self.assertFalse(entry["complete"])

    def test_timeout_is_recorded_not_parsed(self):
        runner = fake_runner({"chkdsk C: /scan": {"timed_out": True, "returncode": None}})
        m = cf.capture(pick("chkdsk_scan"), Path(self.tmp.name) / "s", runner=runner,
                       redactor=cf.Redactor())
        entry = m["commands"][0]
        self.assertEqual(entry["status"], "timeout")
        self.assertTrue(entry["timed_out"])
        self.assertIsNone(entry["returncode"])

    def test_run_command_kills_process_on_timeout(self):
        proc = mock.MagicMock(returncode=None)
        proc.communicate.side_effect = [subprocess.TimeoutExpired("x", 1), (b"", b"")]
        with mock.patch("capture_fixtures.subprocess.Popen", return_value=proc):
            res = cf.run_command("sfc /verifyonly", timeout=1)
        self.assertTrue(res["timed_out"])
        proc.kill.assert_called_once()

    def test_missing_powershell_is_reported(self):
        with mock.patch("capture_fixtures.subprocess.Popen", side_effect=FileNotFoundError):
            res = cf.run_command("Get-Date")
        self.assertEqual(res["returncode"], -1)
        self.assertIn(b"not found", res["stderr"])


class TestEncoding(unittest.TestCase):
    def test_detection(self):
        self.assertEqual(cf.detect_encoding(b"\xff\xfe" + "ok".encode("utf-16-le"))[0], "utf-16-le")
        self.assertEqual(cf.detect_encoding(b"\xef\xbb\xbfhi")[0], "utf-8")
        self.assertEqual(cf.detect_encoding("plain ascii".encode("utf-8"))[1], "valid UTF-8")
        self.assertEqual(cf.detect_encoding("ok".encode("utf-16-le"))[1], "inferred from NUL bytes")
        self.assertEqual(cf.detect_encoding(b"\x82\x83\x84")[0], "cp437")

    def test_decode_strips_bom_and_reports_codec(self):
        text, codec, basis = cf.decode_bytes(b"\xff\xfe" + fx.SFC_CLEAN.encode("utf-16-le"))
        self.assertFalse(text.startswith("\ufeff"))
        self.assertIn("did not find any integrity violations", text)
        self.assertEqual(codec, "utf-16-le")


class TestRedaction(unittest.TestCase):
    def test_personal_data_is_removed(self):
        r = cf.Redactor(username="alice", computer="DESKTOP-ABC123")
        text = ("Path : C:\\Users\\alice\\AppData\\Local\\x\n"
                "Mail : alice@contoso.com\n"
                "Gateway 10.0.0.5 and 10.0.0.5 again, loopback 127.0.0.1, version 10.0.26100.1\n"
                "MAC  : AA:BB:CC:DD:EE:FF\n"
                "password = hunter2\n"
                "Host DESKTOP-ABC123 signed in as alice\n")
        out, counts = r.redact(text)
        for secret in ["alice", "contoso.com", "10.0.0.5", "AA:BB:CC", "hunter2", "DESKTOP-ABC123"]:
            self.assertNotIn(secret, out, secret)
        self.assertIn("127.0.0.1", out)
        self.assertIn("10.0.26100.1", out)
        self.assertEqual(out.count("198.51.100.1"), 2)  # same IP, same placeholder
        self.assertEqual(counts["ip_addresses"], 2)
        self.assertGreaterEqual(counts["secrets"], 1)

    def test_redacted_dns_still_parses(self):
        out, _ = cf.Redactor().redact(fx.DNS_OK)
        self.assertEqual(parse_dns(out).data["resolved_to"], "198.51.100.1")

    def test_totals_accumulate(self):
        r = cf.Redactor()
        r.redact("a@b.com")
        r.redact("c@d.org")
        self.assertEqual(r.totals["emails"], 2)


class TestManifest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def test_manifest_records_versions_exit_code_duration_and_encoding(self):
        os_text = "Caption : Microsoft Windows 11 Pro\nVersion : 10.0.26100\nLastBootUpTime : 12/28/2026 9:10:00 AM\n"
        versions = "5.1.26100.2454\r\nMicrosoft Windows NT 10.0.26100.0\r\n"
        runner = fake_runner({
            "Get-CimInstance Win32_OperatingSystem | Select-Object Caption,Version,LastBootUpTime | Format-List":
                {"stdout": os_text.encode("utf-16-le"), "returncode": 0, "duration": 1.25},
            cf.CAPTURE_COMMANDS[-1][1]: {"stdout": versions.encode("utf-8"), "returncode": 0},
        })
        m = cf.capture(pick("os", "system_versions"), Path(self.tmp.name) / "s", runner=runner,
                       redactor=cf.Redactor())
        self.assertEqual(m["windows"]["caption"], "Microsoft Windows 11 Pro")
        self.assertEqual(m["windows"]["powershell"], "5.1.26100.2454")
        os_entry = m["commands"][0]
        self.assertEqual((os_entry["returncode"], os_entry["duration_s"]), (0, 1.25))
        self.assertEqual(os_entry["encoding"], "utf-16-le")
        self.assertIn("started", os_entry)
        self.assertEqual(m["incomplete_count"], 0)

    def test_incomplete_output_is_flagged(self):
        runner = fake_runner({"Get-PhysicalDisk | Select-Object FriendlyName,MediaType,HealthStatus,"
                              "OperationalStatus | Format-Table -AutoSize": {"stdout": b""}})
        m = cf.capture(pick("disks"), Path(self.tmp.name) / "s", runner=runner, redactor=cf.Redactor())
        self.assertEqual(m["commands"][0]["status"], "empty")
        self.assertFalse(m["commands"][0]["complete"])
        self.assertEqual(m["incomplete_count"], 1)

    def test_session_files_are_utf8_and_manifest_is_valid_json(self):
        session = Path(self.tmp.name) / "s"
        runner = fake_runner({"sfc /verifyonly": {"stdout": fx.SFC_CLEAN.encode("utf-16-le"), "returncode": 0}})
        cf.capture(pick("sfc_verifyonly"), session, runner=runner, redactor=cf.Redactor())
        text = (session / "sfc_verifyonly.txt").read_text(encoding="utf-8")
        self.assertIn("did not find any integrity violations", text)
        json.loads((session / "manifest.json").read_text(encoding="utf-8"))

    def test_raw_bytes_are_not_saved(self):
        session = Path(self.tmp.name) / "s"
        cf.capture(pick("os"), session, runner=fake_runner({}), redactor=cf.Redactor())
        self.assertEqual(sorted(p.suffix for p in session.iterdir()), [".json", ".txt"])


if __name__ == "__main__":
    unittest.main()
