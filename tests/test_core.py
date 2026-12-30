"""Unit tests. Windows commands and HTTP calls are mocked, so these run on any OS."""
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import powershell_agent as pa  # noqa: E402
from model_router import ModelRouter, Provider  # noqa: E402
from powershell_agent import PowerShellAgent, classify  # noqa: E402
from repair_engine import RepairEngine, check_step_safety  # noqa: E402
from repair_modules import MODULES, Finding, Step  # noqa: E402
from reporting import build_report, save_reports, to_html, to_txt  # noqa: E402

OK = {"choices": [{"message": {"content": "hello"}}], "usage": {"prompt_tokens": 3, "completion_tokens": 2}}
MSGS = [{"role": "user", "content": "hi"}]


class FakeResp:
    def __init__(self, code, body=None):
        self.status_code = code
        self._body = body or {}

    def json(self):
        return self._body


def analyze_all(outputs):
    return [f for m in MODULES for f in m.analyze(outputs)]


class TestClassify(unittest.TestCase):
    def test_classes(self):
        self.assertEqual(classify("Get-Service wuauserv"), "read_only")
        self.assertEqual(classify("Start-Service -Name WinDefend"), "change")
        self.assertEqual(classify("Format-Volume -DriveLetter D"), "blocked")
        self.assertEqual(classify("Set-MpPreference -DisableRealtimeMonitoring $true"), "blocked")
        self.assertEqual(classify("reg add HKLM\\Software\\X /v a /d 1"), "blocked")


class TestAnalysis(unittest.TestCase):
    def test_firewall_profile_off_gets_enable_step(self):
        f = [x for x in analyze_all({"Firewall": "Name Enabled\nDomain False\nPrivate True\nPublic True"})
             if x.module == "firewall"]
        self.assertEqual(len(f), 1)
        self.assertEqual(f[0].severity, "high")
        self.assertIn("-Profile Domain -Enabled True", f[0].steps[0].command)

    def test_defender_realtime_off_is_manual_only(self):
        f = [x for x in analyze_all({"Defender": "RealTimeProtectionEnabled : False\nAMServiceEnabled : True"})
             if x.module == "defender"]
        self.assertEqual(f[0].severity, "high")
        self.assertEqual(f[0].steps, [])

    def test_stopped_critical_service_is_critical(self):
        f = [x for x in analyze_all({"Services": "Name Status StartType\nWinDefend Stopped Automatic\n"
                                                 "wuauserv Running Manual"}) if x.module == "services"]
        self.assertEqual(len(f), 1)
        self.assertEqual(f[0].severity, "critical")
        self.assertIn("Start-Service -Name WinDefend", f[0].steps[0].command)

    def test_no_internet_is_critical(self):
        f = [x for x in analyze_all({"Internet": "False", "DNS": ""}) if x.module == "network_dns"]
        self.assertEqual(f[0].severity, "critical")
        self.assertTrue(f[0].steps[1].reboot)

    def test_large_temp_folder_gets_scoped_cleanup(self):
        f = [x for x in analyze_all({"Temp size MB": "2048.5"}) if x.module == "temp_cleanup"]
        self.assertEqual(len(f), 1)
        self.assertIsNone(check_step_safety(f[0].steps[0]))

    def test_healthy_system_has_no_findings(self):
        healthy = {"Internet": "True", "DNS": "microsoft.com 20.1.2.3",
                   "Firewall": "Domain True\nPrivate True\nPublic True",
                   "Defender": "RealTimeProtectionEnabled : True\nAMServiceEnabled : True",
                   "Disks": "Healthy", "Temp size MB": "120", "Services": "",
                   "Startup items": "", "CBS log": "", "App crashes": "", "Minidumps (BSOD)": "",
                   "Recent critical errors": ""}
        self.assertEqual(analyze_all(healthy), [])


class TestRouter(unittest.TestCase):
    def setUp(self):
        self.env = mock.patch.dict(os.environ, {"K1": "a", "K2": "b"})
        self.env.start()
        self.router = ModelRouter(
            [Provider("p1", "https://a.test/v1", "m1", "K1", priority=1),
             Provider("p2", "https://b.test/v1", "m2", "K2", priority=2)],
            tiers=("free",), max_retries=3, base_delay=0)

    def tearDown(self):
        self.env.stop()

    @mock.patch("model_router.time.sleep")
    def test_429_is_retried_then_succeeds(self, _):
        self.router.http.post = mock.Mock(side_effect=[FakeResp(429), FakeResp(200, OK)])
        out = self.router.chat(MSGS)
        self.assertEqual(out["provider"], "p1")
        self.assertEqual(self.router.providers[0].prompt_tokens, 3)

    @mock.patch("model_router.time.sleep")
    def test_auth_error_falls_back_and_cools_down(self, _):
        self.router.http.post = mock.Mock(side_effect=[FakeResp(401), FakeResp(200, OK)])
        out = self.router.chat(MSGS)
        self.assertEqual(out["provider"], "p2")
        self.assertGreater(self.router.providers[0].cooldown_until, time.time())

    @mock.patch("model_router.time.sleep")
    def test_timeout_is_retried(self, _):
        self.router.http.post = mock.Mock(side_effect=[httpx.ConnectTimeout("slow"), FakeResp(200, OK)])
        self.assertEqual(self.router.chat(MSGS)["provider"], "p1")

    @mock.patch("model_router.time.sleep")
    def test_all_providers_failing_raises(self, _):
        self.router.http.post = mock.Mock(return_value=FakeResp(503))
        with self.assertRaises(RuntimeError):
            self.router.chat(MSGS)


class AgentTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = mock.patch.object(pa, "DB_PATH", Path(self.tmp.name) / "audit.db")
        self.db.start()
        self.agent = PowerShellAgent()

    def tearDown(self):
        self.agent.db.close()
        self.db.stop()
        self.tmp.cleanup()


class TestApproval(AgentTestCase):
    def test_change_needs_approval_and_creates_restore_point_first(self):
        with mock.patch.object(self.agent, "_run", return_value="ok") as run:
            msg = self.agent.propose("Start-Service -Name WinDefend")
            self.assertIn("/approve", msg)
            run.assert_not_called()
            pid = msg.split("/approve ")[1].split()[0]
            self.agent.approve(pid)
            cmds = [c.args[0] for c in run.call_args_list]
            self.assertIn("Checkpoint-Computer", cmds[0])
            self.assertIn("Start-Service", cmds[1])

    def test_unknown_approval_is_rejected(self):
        self.assertIn("No pending action", self.agent.approve("nope"))

    def test_blocked_command_never_runs(self):
        with mock.patch.object(self.agent, "_run") as run:
            self.assertIn("Blocked", self.agent.propose("Format-Volume -DriveLetter D"))
            run.assert_not_called()


def _service_finding():
    return Finding("services", "Service WinDefend is stopped", "critical", "c", "e", steps=[
        Step("Start WinDefend", "Start-Service -Name WinDefend", "(Get-Service -Name WinDefend).Status",
             r"Running", backup_command="Get-Service WinDefend | Format-List",
             rollback="Stop-Service -Name WinDefend")])


class TestRepairEngine(AgentTestCase):
    def setUp(self):
        super().setUp()
        self.engine = RepairEngine(self.agent, backup_root=Path(self.tmp.name) / "backups")
        self.finding = _service_finding()

    def test_execute_requires_admin_and_keeps_plan(self):
        pid, _ = self.engine.plan([self.finding])
        with mock.patch.object(self.engine, "is_admin", return_value=False), \
                mock.patch.object(self.agent, "_run") as run:
            res = self.engine.execute(pid)
            self.assertIn("Administrator", res["error"])
            run.assert_not_called()
        self.assertIn(pid, self.engine.plans)

    def test_successful_repair_is_verified_backed_up_and_resolved(self):
        pid, _ = self.engine.plan([self.finding])
        with mock.patch.object(self.engine, "is_admin", return_value=True), \
                mock.patch.object(self.agent, "_run", return_value=""), \
                mock.patch.object(self.agent, "run_trusted",
                                  side_effect=lambda c: "Running" if "Status" in c else "config backup"), \
                mock.patch("repair_engine.diagnose", return_value=({}, [])):
            res = self.engine.execute(pid)
        self.assertEqual(res["steps"][0]["status"], "verified")
        self.assertEqual(res["resolved"], [self.finding.key])
        self.assertTrue(Path(res["steps"][0]["backup"]).exists())
        self.assertIn("Stop-Service", " ".join(res["rollback"]))

    def test_failed_verification_is_reported_with_rollback(self):
        pid, _ = self.engine.plan([self.finding])
        with mock.patch.object(self.engine, "is_admin", return_value=True), \
                mock.patch.object(self.agent, "_run", return_value=""), \
                mock.patch.object(self.agent, "run_trusted",
                                  side_effect=lambda c: "Stopped" if "Status" in c else "x"), \
                mock.patch("repair_engine.diagnose", return_value=({}, [self.finding])):
            res = self.engine.execute(pid)
        self.assertEqual(res["steps"][0]["status"], "failed_verification")
        self.assertEqual(res["failed_operations"][0]["step"], "Start WinDefend")
        self.assertEqual(res["remaining"], [self.finding.key])

    def test_plan_can_only_be_approved_once(self):
        pid, _ = self.engine.plan([self.finding])
        with mock.patch.object(self.engine, "is_admin", return_value=True), \
                mock.patch.object(self.agent, "_run", return_value=""), \
                mock.patch.object(self.agent, "run_trusted", return_value="Running"), \
                mock.patch("repair_engine.diagnose", return_value=({}, [])):
            self.engine.execute(pid)
            self.assertIn("No approved plan", self.engine.execute(pid)["error"])

    def test_unsafe_deletion_is_refused_and_never_run(self):
        bad = Finding("temp_cleanup", "x", "low", "c", "e", steps=[
            Step("bad", "Remove-Item -Recurse C:\\Users\\me\\Documents\\old", "v", "x", needs_admin=False)])
        pid, _ = self.engine.plan([bad])
        with mock.patch.object(self.engine, "is_admin", return_value=True), \
                mock.patch.object(self.agent, "_run", return_value="") as run, \
                mock.patch.object(self.agent, "run_trusted", return_value=""), \
                mock.patch("repair_engine.diagnose", return_value=({}, [])):
            res = self.engine.execute(pid)
        self.assertEqual(res["steps"][0]["status"], "refused")
        self.assertFalse(any("Documents" in c.args[0] for c in run.call_args_list))


class TestReporting(unittest.TestCase):
    def test_html_escapes_evidence(self):
        f = Finding("crashes", "x", "high", "c", "e", evidence="<script>alert(1)</script>")
        out = to_html(build_report({}, [f]))
        self.assertNotIn("<script>alert", out)
        self.assertIn("&lt;script&gt;", out)

    def test_json_and_txt_show_severity(self):
        f = Finding("firewall", "Firewall is off", "high", "c", "Plain text.")
        r = build_report({"System": "Windows 11"}, [f])
        self.assertEqual(json.loads(json.dumps(r))["problems"][0]["severity"], "high")
        self.assertIn("[HIGH]", to_txt(r))

    def test_save_writes_all_three_formats(self):
        with tempfile.TemporaryDirectory() as d:
            paths = save_reports(build_report({}, []), folder=d)
            self.assertEqual(set(paths), {"json", "txt", "html"})
            for p in paths.values():
                self.assertTrue(Path(p).exists())


if __name__ == "__main__":
    unittest.main()
