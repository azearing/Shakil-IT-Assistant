"""Parser tests. Every fixture is run through the real parsers; nothing here touches Windows."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import fixtures as fx  # noqa: E402
from parsers import (check_completeness, parse_chkdsk, parse_date, parse_defender, parse_dism,  # noqa: E402
                     parse_dns, parse_events, parse_firewall, parse_internet, parse_minidumps,
                     parse_os, parse_physical_disks, parse_result, parse_services, parse_sfc,
                     parse_startup, parse_table, parse_volumes)
from powershell_agent import decode_output  # noqa: E402


class TestSfc(unittest.TestCase):
    def test_clean_is_ok(self):
        self.assertEqual(parse_sfc(fx.SFC_CLEAN).status, "ok")
        self.assertEqual(parse_sfc(fx.SFC_CLEAN).data["result"], "clean")

    def test_repaired_is_ok_with_warning(self):
        res = parse_sfc(fx.SFC_REPAIRED)
        self.assertEqual((res.status, res.data["result"]), ("ok", "repaired"))
        self.assertTrue(res.warnings)

    def test_unfixed_is_partial(self):
        self.assertEqual(parse_sfc(fx.SFC_UNFIXED).status, "partial")

    def test_access_denied(self):
        self.assertEqual(parse_sfc(fx.SFC_DENIED).status, "access_denied")

    def test_unknown_english_text_is_unexpected_not_ok(self):
        self.assertEqual(parse_sfc(fx.SFC_UNKNOWN_EN).status, "unexpected")

    def test_utf16_redirected_output_decodes_and_parses(self):
        raw = b"\xff\xfe" + fx.SFC_CLEAN.encode("utf-16-le")
        self.assertEqual(parse_sfc(decode_output(raw)).status, "ok")


class TestDism(unittest.TestCase):
    def test_success_with_progress_bar_is_ok(self):
        self.assertEqual(parse_dism(fx.DISM_OK).status, "ok")

    def test_healthy_check(self):
        self.assertEqual(parse_dism(fx.DISM_HEALTHY).data["result"], "healthy")

    def test_error_740_is_access_denied(self):
        self.assertEqual(parse_dism(fx.DISM_740).status, "access_denied")

    def test_missing_source_is_error(self):
        self.assertEqual(parse_dism(fx.DISM_NO_SOURCE).status, "error")

    def test_german_success_is_localized_not_ok(self):
        self.assertEqual(parse_dism(fx.DISM_GERMAN).status, "localized")


class TestChkdsk(unittest.TestCase):
    def test_clean(self):
        self.assertEqual(parse_chkdsk(fx.CHKDSK_CLEAN).status, "ok")

    def test_problems_are_partial(self):
        self.assertEqual(parse_chkdsk(fx.CHKDSK_PROBLEMS).status, "partial")


class TestStorage(unittest.TestCase):
    def test_disks_parse_with_single_space_columns(self):
        res = parse_physical_disks(fx.DISKS_OK)
        self.assertEqual(res.status, "ok")
        self.assertEqual(res.data["not_healthy"], ["WDC WD10EZEX-00BN5A0"])
        self.assertEqual(res.data["disks"][0]["FriendlyName"], "Samsung SSD 980 PRO 1TB")

    def test_disk_with_null_health_is_partial(self):
        self.assertEqual(parse_physical_disks(fx.DISKS_MISSING_HEALTH).status, "partial")

    def test_disk_empty_output(self):
        self.assertEqual(parse_physical_disks("").status, "empty")

    def test_disk_access_denied(self):
        self.assertEqual(parse_physical_disks("Access is denied.").status, "access_denied")

    def test_volumes(self):
        res = parse_volumes(fx.VOLUMES_OK)
        self.assertEqual(res.status, "ok")
        self.assertEqual(len(res.data["volumes"]), 2)


class TestSystemInfo(unittest.TestCase):
    def test_os_ok_computes_uptime(self):
        res = parse_os(fx.OS_OK)
        self.assertEqual(res.status, "ok")
        self.assertIn("uptime_days", res.data)

    def test_os_null_caption_is_partial(self):
        res = parse_os(fx.OS_NULL_CAPTION)
        self.assertEqual(res.status, "partial")
        self.assertIsNone(res.data["Caption"])

    def test_os_unrecognized_date_is_partial(self):
        self.assertEqual(parse_os(fx.OS_NUMERIC_DATE_ONLY).status, "partial")


class TestSecurity(unittest.TestCase):
    def test_defender_ok(self):
        res = parse_defender(fx.DEFENDER_OK)
        self.assertEqual(res.status, "ok")
        self.assertTrue(res.data["realtime"])
        self.assertEqual(res.data["signature_age_days"], 1)

    def test_defender_iso_dates_and_realtime_off(self):
        res = parse_defender(fx.DEFENDER_ISO)
        self.assertFalse(res.data["realtime"])
        self.assertEqual(res.data["signature_updated"], "2026-12-20T08:15:00")

    def test_defender_not_installed_is_error_not_ok(self):
        self.assertEqual(parse_defender(fx.DEFENDER_NOT_INSTALLED).status, "error")

    def test_firewall_ok_and_partial(self):
        self.assertEqual(parse_firewall(fx.FIREWALL_OK).data["profiles"],
                         {"Domain": True, "Private": True, "Public": True})
        self.assertEqual(parse_firewall(fx.FIREWALL_PARTIAL).status, "partial")


class TestServicesAndStartup(unittest.TestCase):
    def test_services_all_reported(self):
        res = parse_services(fx.SERVICES_FULL)
        self.assertEqual(res.status, "ok")
        self.assertEqual(res.data["stopped"], ["WinDefend"])

    def test_services_missing_names_are_partial(self):
        res = parse_services(fx.SERVICES_PARTIAL)
        self.assertEqual(res.status, "partial")
        self.assertTrue(any("mpssvc" in w for w in res.warnings))

    def test_startup_temp_entry_found(self):
        res = parse_startup(fx.STARTUP_OK)
        self.assertEqual(res.status, "ok")
        self.assertEqual(res.data["temp_entries"][0]["Name"], "Updater")

    def test_startup_wrapped_line_is_partial_not_a_fake_entry(self):
        res = parse_startup(fx.STARTUP_WRAPPED)
        self.assertEqual(res.status, "partial")
        self.assertEqual(res.data["count"], 2)


class TestEventsDumpsAndCrashes(unittest.TestCase):
    def test_no_events_is_empty_not_error(self):
        self.assertEqual(parse_events(fx.EVENTS_NONE).status, "empty")

    def test_kernel_power_counted(self):
        res = parse_events(fx.EVENTS_KERNEL_POWER)
        self.assertEqual(res.data["kernel_power_41"], 1)

    def test_minidumps_listed(self):
        res = parse_minidumps(fx.MINIDUMPS)
        self.assertEqual(res.status, "ok")
        self.assertTrue(res.data["dumps"][0]["name"].endswith(".dmp"))

    def test_minidumps_empty_is_valid(self):
        self.assertEqual(parse_minidumps("").status, "empty")


class TestNetwork(unittest.TestCase):
    def test_internet_true_false(self):
        self.assertTrue(parse_internet(fx.INTERNET_TRUE).data["connected"])
        self.assertFalse(parse_internet(fx.INTERNET_FALSE).data["connected"])

    def test_internet_garbage_is_not_a_result(self):
        self.assertNotEqual(parse_internet("maybe\n").status, "ok")

    def test_dns_answer_and_failure(self):
        self.assertEqual(parse_dns(fx.DNS_OK).data["resolved_to"], "20.112.52.29")
        self.assertIsNone(parse_dns(fx.DNS_NO_ANSWER).data["resolved_to"])


class TestDates(unittest.TestCase):
    def test_formats(self):
        self.assertEqual(parse_date("12/28/2026 9:10:00 AM").hour, 9)            # PS 5.1 en-US
        self.assertEqual(parse_date("2026-12-28T09:10:00.1234567+00:00").day, 28)  # PS 7 ISO
        self.assertEqual(parse_date("28.12.2026 09:10:00").month, 12)           # German style
        self.assertIsNone(parse_date("not a date"))
        self.assertIsNone(parse_date(None))


class TestTableAndResults(unittest.TestCase):
    def test_wrapped_row_is_skipped_with_warning(self):
        rows, warnings = parse_table(fx.STARTUP_WRAPPED, ["Name", "Command", "Location"])
        self.assertEqual(len(rows), 2)
        self.assertTrue(warnings)

    def test_missing_header_returns_none(self):
        self.assertEqual(parse_table("random text", ["Name"]), (None, []))

    def test_nonzero_exit_code_downgrades_ok(self):
        res = parse_result("Internet", fx.INTERNET_TRUE, {"returncode": 1})
        self.assertEqual(res.status, "error")

    def test_timeout_and_cancel_are_reported_not_parsed(self):
        self.assertEqual(parse_result("Internet", "True", {"timed_out": True}).status, "timeout")
        self.assertEqual(parse_result("Internet", "True", {"cancelled": True}).status, "error")

    def test_completeness_flags_partial_but_not_valid_empty(self):
        outputs = {"Services": fx.SERVICES_PARTIAL, "Minidumps (BSOD)": "", "Internet": fx.INTERNET_TRUE}
        names = [r.name for r in check_completeness(outputs)]
        self.assertEqual(names, ["Services"])

    def test_empty_required_output_is_flagged(self):
        names = [r.name for r in check_completeness({"Disks": ""})]
        self.assertEqual(names, ["Disks"])


if __name__ == "__main__":
    unittest.main()
