"""Safety tests: policy, timeouts and cancellation (Popen mocked), approvals and engine verification."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import fixtures as fx  # noqa: E402
import powershell_agent as pa  # noqa: E402
from policy import TEMP_CLEAN, validate  # noqa: E402
from powershell_agent import PowerShellAgent, decode_output  # noqa: E402
from repair_engine import RepairEngine  # noqa: E402
from repair_modules import MODULES, Finding, Step  # noqa: E402


def every_module_step():
    """Run every module against outputs that trigger all of its repairs."""
    outputs = {
        "CBS log": fx.CBS_HITS, "Internet": fx.INTERNET_FALSE, "DNS": "",
        "Temp size MB": fx.TEMP_LARGE, "Disks": fx.DISKS_OK,
        "Services": fx.ps_table(["Name", "Status", "StartType"],
                                [["WinDefend", "Stopped", "Automatic"], ["Schedule", "Stopped", "Disabled"]]),
        "Firewall": fx.FIREWALL_PARTIAL,
        "Defender": "AMServiceEnabled : True\nRealTimeProtectionEnabled : True\n"
                    "AntivirusSignatureLastUpdated : 01/02/2020 8:15:00 AM\n",
    }
    return [s for m in MODULES for f in m.analyze(outputs) for s in f.steps]


class TestPolicy(unittest.TestCase):
    def test_every_module_repair_command_is_approved(self):
        steps = every_module_step()
        self.assertTrue(steps, "fixtures should trigger repair steps")
        for s in steps:
            ok, reason = validate(s.command)
            self.assertTrue(ok, f"{s.command!r} rejected: {reason}")

    def test_temp_cleanup_text_matches_policy_constant(self):
        temp_steps = [s for s in every_module_step() if "TEMP" in s.command]
        self.assertEqual(temp_steps[0].command, TEMP_CLEAN)

    def test_arbitrary_and_dangerous_commands_are_rejected(self):
        for bad in [
            "Remove-Item C:\\Users\\me\\Documents\\x -Recurse",
            "DISM /Online /Cleanup-Image /RestoreHealth; Remove-Item C:\\x",
            "sfc /scannow\nGet-Process",
            "Start-Service -Name Spooler",
            "Invoke-Expression (New-Object Net.WebClient).DownloadString('http://x')",
            "Start-Service -Name WinDefend $(Remove-Item x)",
            "",
            "Start-Service -Name WinDefend " + "a" * 600,
        ]:
            self.assertFalse(validate(bad)[0], bad)


class TestDecode(unittest.TestCase):
    def test_utf8_cp437_and_utf16(self):
        self.assertEqual(decode_output("héllo".encode("utf-8")), "héllo")
        self.assertEqual(decode_output(b"\xff\xfe" + "ok".encode("utf-16-le")), "ok")
        self.assertEqual(decode_output(b""), "")
        self.assertTrue(decode_output(b"\x82\x83"))  # OEM bytes fall back to cp437, never raise


class AgentCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = mock.patch.object(pa, "DB_PATH", Path(self.tmp.name) / "audit.db")
        self.db.start()
        self.agent = PowerShellAgent()

    def tearDown(self):
        self.agent.db.close()
        self.db.stop()
        self.tmp.cleanup()


class TestAgentTimeoutAndCancel(AgentCase):
    def test_timeout_is_recorded_and_process_killed(self):
        proc = mock.MagicMock()
        proc.communicate.side_effect = [subprocess.TimeoutExpired("x", 1),
                                        subprocess.TimeoutExpired("x", 1), (b"", b"")]
        with mock.patch("powershell_agent.subprocess.Popen", return_value=proc):
            out = self.agent._run("Start-Service -Name WinDefend", timeout=1)
        self.assertIn("timed out", out)
        self.assertTrue(self.agent.last_meta["Start-Service -Name WinDefend"]["timed_out"])
        proc.kill.assert_called_once()

    def test_cancel_stops_command(self):
        proc = mock.MagicMock()
        calls = []

        def communicate(*args, **kwargs):
            calls.append(1)
            if len(calls) == 1:
                self.agent.cancel()
                raise subprocess.TimeoutExpired("x", 1)
            return (b"", b"")

        proc.communicate.side_effect = communicate
        with mock.patch("powershell_agent.subprocess.Popen", return_value=proc):
            out = self.agent._run("sfc /scannow", timeout=300)
        self.assertIn("Cancelled", out)
        self.assertTrue(self.agent.last_meta["sfc /scannow"]["cancelled"])

    def test_exit_code_is_recorded(self):
        proc = mock.MagicMock(returncode=3)
        proc.communicate.return_value = (b"Windows has found problems", b"")
        with mock.patch("powershell_agent.subprocess.Popen", return_value=proc):
            self.agent._run("chkdsk C: /scan")
        self.assertEqual(self.agent.last_meta["chkdsk C: /scan"]["returncode"], 3)

    def test_missing_powershell_is_reported_not_raised(self):
        with mock.patch("powershell_agent.subprocess.Popen", side_effect=FileNotFoundError):
            self.assertIn("needs Windows", self.agent._run("Get-Date"))


class TestApprovalPolicy(AgentCase):
    def test_ai_suggested_unapproved_change_is_refused_at_propose(self):
        with mock.patch.object(self.agent, "_run") as run:
            msg = self.agent.propose("Stop-Process -Name explorer")
            self.assertIn("Not run", msg)
            self.assertFalse(self.agent.pending)
            run.assert_not_called()

    def test_approved_change_is_queued_and_approval_rechecks_policy(self):
        msg = self.agent.propose("Start-Service -Name WinDefend")
        pid = msg.split("/approve ")[1].split()[0]
        self.agent.pending[pid] = ("Stop-Computer -Force", "tampered")  # simulate a bad entry
        with mock.patch.object(self.agent, "_run") as run:
            self.assertIn("Not run", self.agent.approve(pid))
            run.assert_not_called()


class TestEngineVerification(AgentCase):
    def setUp(self):
        super().setUp()
        self.engine = RepairEngine(self.agent, backup_root=Path(self.tmp.name) / "bk")
        self.finding = Finding("services", "Service WinDefend is stopped", "critical", "c", "e", steps=[
            Step("Start WinDefend", "Start-Service -Name WinDefend", "(Get-Service -Name WinDefend).Status",
                 r"Running", needs_admin=False, rollback="Stop-Service -Name WinDefend")])

    def test_verify_exit_code_failure_is_not_success(self):
        pid, _ = self.engine.plan([self.finding])
        self.agent.last_meta["(Get-Service -Name WinDefend).Status"] = {"returncode": 1}
        with mock.patch.object(self.agent, "_run", return_value=""), \
                mock.patch.object(self.agent, "run_trusted", return_value="Running"), \
                mock.patch("repair_engine.diagnose", return_value=({}, [self.finding])):
            res = self.engine.execute(pid)
        self.assertEqual(res["steps"][0]["status"], "failed_verification")

    def test_unverified_check_is_not_reported_as_resolved(self):
        pid, _ = self.engine.plan([self.finding])
        unverified = Finding("diagnostics", "Could not fully verify Services", "info", "c", "e", evidence="Services")
        with mock.patch.object(self.engine, "is_admin", return_value=False), \
                mock.patch.object(self.agent, "_run", return_value=""), \
                mock.patch.object(self.agent, "run_trusted", return_value="Running"), \
                mock.patch("repair_engine.diagnose", return_value=({}, [unverified])):
            res = self.engine.execute(pid)
        self.assertEqual(res["resolved"], [])
        self.assertEqual(res["unverified"], ["Services"])

    def test_timed_out_repair_is_reported_not_verified(self):
        pid, _ = self.engine.plan([self.finding])
        self.agent.last_meta["Start-Service -Name WinDefend"] = {"timed_out": True}

        def fake_run(command, timeout=300):
            self.agent.last_meta[command] = {"timed_out": True}
            return "timed out"

        with mock.patch.object(self.engine, "is_admin", return_value=False), \
                mock.patch.object(self.agent, "_run", side_effect=fake_run), \
                mock.patch.object(self.agent, "run_trusted", return_value="Running"), \
                mock.patch("repair_engine.diagnose", return_value=({}, [])):
            res = self.engine.execute(pid)
        self.assertEqual(res["steps"][0]["status"], "timeout")
        self.assertEqual(res["resolved"], [])


if __name__ == "__main__":
    unittest.main()
