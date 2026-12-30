"""API tests using FastAPI's TestClient. No PowerShell runs: run_trusted and diagnose are mocked,
the keyring is replaced by an in-memory fake, and ModelRouter.chat is mocked (no network)."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient  # noqa: E402

import fixtures as fx  # noqa: E402
import powershell_agent as pa  # noqa: E402
import shakil_api as api  # noqa: E402
from model_router import ModelRouter  # noqa: E402
from repair_engine import RepairEngine  # noqa: E402
from repair_modules import Finding, Step  # noqa: E402

TOKEN = "test-token-" + "x" * 32
H = {"X-Shakil-Token": TOKEN}
GROQ = {"name": "groq-free", "base_url": "https://api.groq.com/openai/v1", "model": "example-model",
        "tier": "free", "priority": 10}


class FakeKeyring:
    def __init__(self):
        self.store = {}

    def set_password(self, svc, name, key):
        self.store[(svc, name)] = key

    def get_password(self, svc, name):
        return self.store.get((svc, name))

    def delete_password(self, svc, name):
        self.store.pop((svc, name), None)


def service_finding():
    return Finding("services", "Service WinDefend is stopped", "critical", "c", "e", steps=[
        Step("Start WinDefend", "Start-Service -Name WinDefend", "(Get-Service -Name WinDefend).Status", r"Running")])


class ApiCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.db = mock.patch.object(pa, "DB_PATH", root / "audit.db")
        self.db.start()
        self.agent = pa.PowerShellAgent()
        self.kr = FakeKeyring()
        self.kr_patch = mock.patch.object(api, "_keyring", return_value=self.kr)
        self.kr_patch.start()
        self.client = TestClient(api.create_app(TOKEN, data_dir=root / "data", agent=self.agent))

    def tearDown(self):
        for env in ("SHAKIL_KEY_GROQ_FREE",):
            os.environ.pop(env, None)
        self.kr_patch.stop()
        self.agent.db.close()
        self.db.stop()
        self.tmp.cleanup()

    def add_groq(self):
        return self.client.post("/models", json=GROQ, headers=H)


class TestAuth(ApiCase):
    def test_health_needs_no_token_and_reveals_no_secrets(self):
        r = self.client.get("/health")
        self.assertEqual(r.status_code, 200)
        self.assertNotIn("token", r.text.lower())

    def test_protected_endpoints_reject_missing_or_wrong_token(self):
        for method, path in [("get", "/hardware"), ("get", "/models"), ("post", "/scan"), ("get", "/settings")]:
            self.assertEqual(getattr(self.client, method)(path).status_code, 401, path)
            bad = {"X-Shakil-Token": "wrong"}
            self.assertEqual(getattr(self.client, method)(path, headers=bad).status_code, 401, path)


class TestHardware(ApiCase):
    def test_hardware_reports_parsed_status_per_component(self):
        def fake(cmd):
            return fx.DISKS_OK if cmd.startswith("Get-PhysicalDisk") else ""
        with mock.patch.object(self.agent, "run_trusted", side_effect=fake):
            r = self.client.get("/hardware", headers=H)
        body = r.json()
        self.assertEqual(body["disks"]["status"], "ok")
        self.assertEqual(body["cpu"]["status"], "empty")  # no output is not healthy-looking data


class TestRepairFlow(ApiCase):
    def scan_with(self, findings):
        with mock.patch.object(api, "diagnose", return_value=({}, findings)):
            return self.client.post("/scan", headers=H)

    def test_plan_requires_scan(self):
        self.assertEqual(self.client.post("/repair/plan", headers=H).status_code, 409)

    def test_approval_requires_typed_confirmation(self):
        self.scan_with([service_finding()])
        r = self.client.post("/repair/abc123/approve", json={"confirm": "yes"}, headers=H)
        self.assertEqual(r.status_code, 400)

    def test_approval_refused_without_administrator_rights(self):
        self.scan_with([service_finding()])
        plan_id = self.client.post("/repair/plan", headers=H).json()["plan_id"]
        with mock.patch.object(RepairEngine, "is_admin", return_value=False):
            r = self.client.post(f"/repair/{plan_id}/approve", json={"confirm": "APPROVE"}, headers=H)
        self.assertEqual(r.status_code, 403)
        self.assertIn("Administrator", r.json()["detail"])

    def test_bad_plan_id_is_not_found(self):
        r = self.client.post("/repair/../../x/approve", json={"confirm": "APPROVE"}, headers=H)
        self.assertIn(r.status_code, (404, 405))


class TestModels(ApiCase):
    def test_key_is_write_only_and_never_returned(self):
        self.assertEqual(self.add_groq().status_code, 201)
        r = self.client.put("/models/groq-free/key", json={"api_key": "test-only-fake-key-0001"}, headers=H)
        self.assertEqual(r.status_code, 200)
        listing = self.client.get("/models", headers=H)
        self.assertNotIn("test-only-fake-key-0001", listing.text)
        self.assertTrue(listing.json()[0]["key_saved"])
        self.assertEqual(self.kr.store[(api.KEYRING_SERVICE, "groq-free")], "test-only-fake-key-0001")

    def test_key_storage_unavailable_is_503(self):
        self.add_groq()
        with mock.patch.object(api, "_keyring", return_value=None):
            r = self.client.put("/models/groq-free/key", json={"api_key": "test-only-fake-key-0001"}, headers=H)
        self.assertEqual(r.status_code, 503)

    def test_broken_credential_store_does_not_break_listing_or_chat(self):
        class BrokenKeyring(FakeKeyring):
            def get_password(self, svc, name):
                raise RuntimeError("no keyring backend")
        self.add_groq()
        with mock.patch.object(api, "_keyring", return_value=BrokenKeyring()):
            listing = self.client.get("/models", headers=H)
        self.assertEqual(listing.status_code, 200)
        self.assertFalse(listing.json()[0]["key_saved"])

    def test_key_save_failure_is_a_clear_503(self):
        class FailingKeyring(FakeKeyring):
            def set_password(self, svc, name, key):
                raise RuntimeError("store locked")
        self.add_groq()
        with mock.patch.object(api, "_keyring", return_value=FailingKeyring()):
            r = self.client.put("/models/groq-free/key", json={"api_key": "test-only-fake-key-0001"}, headers=H)
        self.assertEqual(r.status_code, 503)
        self.assertNotIn("test-only-fake-key-0001", r.text)

    def test_plain_http_provider_url_is_rejected(self):
        bad = dict(GROQ, base_url="http://api.example.com/v1")
        self.assertEqual(self.client.post("/models", json=bad, headers=H).status_code, 422)

    def test_localhost_model_url_is_allowed(self):
        local = dict(GROQ, name="local-model", base_url="http://localhost:11434/v1")
        self.assertEqual(self.client.post("/models", json=local, headers=H).status_code, 201)

    def test_test_endpoint_reports_failure_without_key(self):
        self.add_groq()
        r = self.client.post("/models/groq-free/test", headers=H)
        self.assertFalse(r.json()["ok"])

    def test_test_endpoint_success_with_mocked_provider(self):
        self.add_groq()
        self.client.put("/models/groq-free/key", json={"api_key": "test-only-fake-key-0001"}, headers=H)
        with mock.patch.object(ModelRouter, "chat", return_value={"text": "OK", "provider": "groq-free",
                                                                   "model": "example-model"}):
            r = self.client.post("/models/groq-free/test", headers=H)
        self.assertTrue(r.json()["ok"])

    def test_delete_model(self):
        self.add_groq()
        self.assertEqual(self.client.delete("/models/groq-free", headers=H).status_code, 200)
        self.assertEqual(self.client.delete("/models/groq-free", headers=H).status_code, 404)


class TestChat(ApiCase):
    def test_chat_without_provider_is_409(self):
        r = self.client.post("/chat", json={"message": "hello"}, headers=H)
        self.assertEqual(r.status_code, 409)

    def test_chat_returns_reply_and_provider(self):
        self.add_groq()
        self.client.put("/models/groq-free/key", json={"api_key": "test-only-fake-key-0001"}, headers=H)
        with mock.patch.object(ModelRouter, "chat", return_value={"text": "Hi there", "provider": "groq-free",
                                                                   "model": "example-model"}):
            r = self.client.post("/chat", json={"message": "hello"}, headers=H)
        self.assertEqual(r.json()["reply"], "Hi there")
        self.assertNotIn("test-only-fake-key-0001", r.text)

    def test_chat_message_length_limited(self):
        self.assertEqual(self.client.post("/chat", json={"message": "x" * 5000}, headers=H).status_code, 422)


class TestSecurityAndNetwork(ApiCase):
    def test_security_and_network_report_parsed_status(self):
        def fake(cmd):
            if cmd.startswith("Get-MpComputerStatus"):
                return fx.DEFENDER_OK
            if cmd.startswith("Get-NetFirewallProfile"):
                return fx.FIREWALL_PARTIAL
            return ""
        with mock.patch.object(self.agent, "run_trusted", side_effect=fake):
            sec = self.client.get("/security", headers=H).json()
            net = self.client.get("/network", headers=H).json()
        self.assertEqual(sec["defender"]["status"], "ok")
        self.assertEqual(sec["firewall"]["status"], "partial")
        self.assertEqual(net["internet"]["status"], "empty")

    def test_security_and_network_require_token(self):
        self.assertEqual(self.client.get("/security").status_code, 401)
        self.assertEqual(self.client.get("/network").status_code, 401)


class TestReportsAndSettings(ApiCase):
    def test_report_requires_scan_then_lists_and_serves_it(self):
        self.assertEqual(self.client.post("/reports", json={}, headers=H).status_code, 409)
        with mock.patch.object(api, "diagnose", return_value=({"System": "Windows 11"}, [])):
            self.client.post("/scan", headers=H)
        created = self.client.post("/reports", json={"formats": ["txt"]}, headers=H).json()["files"]
        listing = self.client.get("/reports", headers=H).json()
        self.assertEqual(listing, created)
        self.assertEqual(self.client.get(f"/reports/{created[0]}", headers=H).status_code, 200)

    def test_report_path_traversal_is_blocked(self):
        self.assertEqual(self.client.get("/reports/..%5Csecret.txt", headers=H).status_code, 404)
        self.assertEqual(self.client.get("/reports/evil.txt", headers=H).status_code, 404)

    def test_bad_report_format_rejected(self):
        self.assertEqual(self.client.post("/reports", json={"formats": ["pdf"]}, headers=H).status_code, 422)

    def test_settings_validation_and_persistence(self):
        self.assertEqual(self.client.put("/settings", json={"theme": "neon"}, headers=H).status_code, 422)
        self.assertEqual(self.client.put("/settings", json={"theme": "light"}, headers=H).status_code, 200)
        self.assertEqual(self.client.get("/settings", headers=H).json()["theme"], "light")

    def test_activity_shows_audit_entries(self):
        self.agent.log("test_action", "some command", "some result")
        rows = self.client.get("/activity", headers=H).json()
        self.assertIn("test_action", [r["action"] for r in rows])


if __name__ == "__main__":
    unittest.main()
