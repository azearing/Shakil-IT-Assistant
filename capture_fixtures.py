#!/usr/bin/env python3
"""Shakil fixture capture: collects real, read-only Windows diagnostic output for parser testing.

Safety
- Runs only the fixed commands in CAPTURE_COMMANDS (and DEEP_COMMANDS with --deep).
- Every command passes assert_read_only() before it runs. Repair and change verbs are refused.
- Never repairs, never changes settings or the registry, never deletes anything.

Privacy
- Asks for consent first. Redacts before anything is written. Keeps no raw bytes.
- Lets you exclude outputs and only creates a zip after you type EXPORT.

Usage (Windows; Administrator gives fuller output):
    python capture_fixtures.py --list     # show what would run; runs nothing
    python capture_fixtures.py            # consent, capture, review, optional export
    python capture_fixtures.py --deep     # also DISM /ScanHealth (can take 10+ minutes)
"""
import argparse
import json
import os
import re
import subprocess
import sys
import time
import zipfile
from collections import Counter
from datetime import datetime
from pathlib import Path

from parsers import (parse_chkdsk, parse_cpu, parse_defender, parse_dism, parse_dns, parse_events,
                     parse_firewall, parse_gpu, parse_internet, parse_minidumps, parse_os,
                     parse_physical_disks, parse_ram, parse_result, parse_services, parse_sfc,
                     parse_startup, parse_volumes)
from powershell_agent import ENCODING_PREFIX

VERSION = "0.1"
DEFAULT_OUT = Path.home() / ".shakil" / "fixtures"
# Outputs where an empty result is a valid answer.
VALID_EMPTY_IDS = {"events_critical", "minidumps"}
NATIVE_READ_ONLY = {"sfc /verifyonly", "DISM /Online /Cleanup-Image /CheckHealth",
                    "DISM /Online /Cleanup-Image /ScanHealth", "chkdsk C: /scan",
                    "$PSVersionTable.PSVersion.ToString(); [System.Environment]::OSVersion.VersionString"}

CAPTURE_COMMANDS = [
    ("os", "Get-CimInstance Win32_OperatingSystem | Select-Object Caption,Version,LastBootUpTime | Format-List", parse_os),
    ("cpu", "Get-CimInstance Win32_Processor | Select-Object Name,LoadPercentage,NumberOfCores | Format-List", parse_cpu),
    ("ram", "Get-CimInstance Win32_OperatingSystem | Select-Object @{n='FreeGB';e={[math]::Round($_.FreePhysicalMemory/1MB,2)}},@{n='TotalGB';e={[math]::Round($_.TotalVisibleMemorySize/1MB,2)}} | Format-List", parse_ram),
    ("gpu", "Get-CimInstance Win32_VideoController | Select-Object Name,DriverVersion,Status | Format-List", parse_gpu),
    ("disks", "Get-PhysicalDisk | Select-Object FriendlyName,MediaType,HealthStatus,OperationalStatus | Format-Table -AutoSize", parse_physical_disks),
    ("volumes", "Get-Volume | Select-Object DriveLetter,FileSystemLabel,SizeRemaining,Size | Format-Table -AutoSize", parse_volumes),
    ("defender", "Get-MpComputerStatus | Select-Object AMServiceEnabled,AntivirusEnabled,RealTimeProtectionEnabled,AntivirusSignatureLastUpdated,AntivirusSignatureAge | Format-List", parse_defender),
    ("firewall", "Get-NetFirewallProfile | Select-Object Name,Enabled | Format-Table -AutoSize", parse_firewall),
    ("services", "Get-Service -Name WinDefend,mpssvc,Dhcp,Dnscache,BFE,EventLog,wuauserv,Winmgmt,Schedule | Select-Object Name,Status,StartType | Format-Table -AutoSize", parse_services),
    ("startup", "Get-CimInstance Win32_StartupCommand | Select-Object Name,Command,Location | Format-Table -Wrap", parse_startup),
    ("events_critical", "Get-WinEvent -FilterHashtable @{LogName='System';Level=1,2} -MaxEvents 10 -ErrorAction SilentlyContinue | Select-Object TimeCreated,Id,ProviderName | Format-Table -AutoSize", parse_events),
    ("minidumps", "Get-ChildItem C:\\Windows\\Minidump -ErrorAction SilentlyContinue | Select-Object Name,LastWriteTime | Format-Table -AutoSize", parse_minidumps),
    ("internet", "Test-Connection 1.1.1.1 -Count 2 -Quiet", parse_internet),
    ("dns", "Resolve-DnsName microsoft.com -ErrorAction SilentlyContinue | Select-Object -First 1 Name,IPAddress | Format-Table -AutoSize", parse_dns),
    ("sfc_verifyonly", "sfc /verifyonly", parse_sfc),
    ("dism_checkhealth", "DISM /Online /Cleanup-Image /CheckHealth", parse_dism),
    ("chkdsk_scan", "chkdsk C: /scan", parse_chkdsk),
    ("system_versions", "$PSVersionTable.PSVersion.ToString(); [System.Environment]::OSVersion.VersionString", None),
]
DEEP_COMMANDS = [
    ("dism_scanhealth", "DISM /Online /Cleanup-Image /ScanHealth", parse_dism),
]

# Anything that could change state. Checked before every run, in addition to the fixed list.
FORBIDDEN = re.compile(
    r"/scannow|/RestoreHealth|\s/f\b|\bSet-|\bStart-|\bStop-|\bRestart-|\bRemove-|\bNew-|\bClear-|"
    r"\bUpdate-|\bInvoke-|Checkpoint-|reg\s+(add|delete|import)|\bnetsh\b|\bFormat-Volume|"
    r"\bdiskpart\b|\bbcdedit\b|\bshutdown\b|\biex\b", re.I)

CONSENT = (
    "This tool collects read-only Windows diagnostic output (disks, services, firewall, Defender,\n"
    "startup entries, event-log summaries, and version info) and saves it in a local folder.\n"
    "It changes no settings, runs no repairs, and deletes nothing. The only network activity is one\n"
    "ping to 1.1.1.1 and one DNS lookup for microsoft.com. Usernames, computer names, IP addresses,\n"
    "email addresses, MAC addresses and secrets are redacted before anything is saved. Nothing is\n"
    "exported unless you review the list and type EXPORT.")


class UnsafeCommandError(RuntimeError):
    pass


def allowed_commands(deep=False):
    return CAPTURE_COMMANDS + (DEEP_COMMANDS if deep else [])


def assert_read_only(command, deep=True):
    """Refuse anything forbidden, and anything not in the fixed list."""
    if FORBIDDEN.search(command):
        raise UnsafeCommandError(f"refusing forbidden command: {command}")
    if command not in {c for _, c, _ in allowed_commands(deep)}:
        raise UnsafeCommandError(f"command is not in the capture list: {command}")


# ---------- encoding ----------

def detect_encoding(raw):
    """Return (codec, basis) for raw command bytes. Basis says how the codec was chosen."""
    if raw.startswith(b"\xff\xfe"):
        return "utf-16-le", "BOM"
    if raw.startswith(b"\xfe\xff"):
        return "utf-16-be", "BOM"
    if raw.startswith(b"\xef\xbb\xbf"):
        return "utf-8", "UTF-8 BOM"
    if b"\x00" in raw[:200]:
        return "utf-16-le", "inferred from NUL bytes"
    try:
        raw.decode("utf-8")
        return "utf-8", "valid UTF-8"
    except UnicodeDecodeError:
        return "cp437", "fallback (OEM code page)"


def decode_bytes(raw):
    codec, basis = detect_encoding(raw)
    return raw.decode(codec, errors="replace").lstrip("\ufeff"), codec, basis


# ---------- redaction ----------

USER_PATH = re.compile(r"([A-Za-z]:\\Users\\)([^\\\s]+)", re.I)
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
MAC = re.compile(r"\b(?:[0-9A-F]{2}[:-]){5}[0-9A-F]{2}\b", re.I)
IPV4 = re.compile(r"(?<![\d.])(?!127\.)(?!0\.0\.0\.0\b)(?!255\.255\.255\.255\b)(?:\d{1,3}\.){3}\d{1,3}(?![\d.])")
SECRET = re.compile(r"^([ \t]*(?:password|passwd|pwd|token|api[_-]?key|secret)[ \t]*[:=][ \t]*).+$",
                    re.I | re.M)


class Redactor:
    """Replaces personal data with stable placeholders. The same IP always maps to the same
    RFC 5737 documentation address, so parsers still see a well-formed IPv4 value."""

    def __init__(self, username=None, computer=None):
        self.ips = {}
        self.names = [(n, ph) for n, ph in ((username, "<USERNAME>"), (computer, "<COMPUTER>"))
                      if n and len(n) > 1]
        self.totals = Counter()

    @classmethod
    def from_environment(cls):
        return cls(os.environ.get("USERNAME"), os.environ.get("COMPUTERNAME"))

    def _ip(self, m):
        ip = m.group(0)
        if ip not in self.ips:
            self.ips[ip] = f"198.51.100.{min(len(self.ips) + 1, 254)}"
        return self.ips[ip]

    def redact(self, text):
        counts = Counter()

        def sub(pattern, repl, label, s):
            new, n = pattern.subn(repl, s)
            counts[label] += n
            return new

        text = sub(SECRET, r"\1<REDACTED-SECRET>", "secrets", text)
        text = sub(USER_PATH, r"\1<USERNAME>", "user_paths", text)
        text = sub(EMAIL, "<EMAIL>", "emails", text)
        text = sub(MAC, "<MAC>", "mac_addresses", text)
        text = sub(IPV4, self._ip, "ip_addresses", text)
        for name, ph in self.names:
            text, n = re.subn(re.escape(name), ph, text, flags=re.I)
            counts[ph] += n
        self.totals.update(counts)
        return text, dict(counts)


# ---------- running ----------

def run_command(command, timeout=120):
    """Run one command and return raw bytes plus metadata. Never raises."""
    start = time.monotonic()
    try:
        proc = subprocess.Popen(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", ENCODING_PREFIX + command],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    except FileNotFoundError:
        return {"stdout": b"", "stderr": b"powershell.exe not found", "returncode": -1,
                "timed_out": False, "duration": 0.0}
    try:
        out, err = proc.communicate(timeout=timeout)
        timed_out, rc = False, proc.returncode
    except subprocess.TimeoutExpired:
        proc.kill()
        out, err = proc.communicate()
        timed_out, rc = True, None
    return {"stdout": out or b"", "stderr": err or b"", "returncode": rc, "timed_out": timed_out,
            "duration": round(time.monotonic() - start, 2)}


def parse_versions(text):
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    ps = next((l for l in lines if re.fullmatch(r"\d+(?:\.\d+){1,3}", l)), None)
    win = next((l for l in lines if l.startswith("Microsoft Windows")), None)
    return {"powershell": ps, "windows_version": win}


def capture(commands, session_dir, runner=run_command, timeout=120, redactor=None):
    """Run each command, redact, classify and write the session. Returns the manifest dict."""
    redactor = redactor or Redactor.from_environment()
    session_dir = Path(session_dir)
    session_dir.mkdir(parents=True, exist_ok=True)
    entries, versions, caption = [], {}, None
    for cid, command, parser in commands:
        assert_read_only(command)
        started = datetime.now().isoformat(timespec="seconds")
        raw = runner(command, timeout=timeout)
        out_text, codec, basis = decode_bytes(raw.get("stdout", b""))
        err_text = decode_bytes(raw.get("stderr", b""))[0]
        text = out_text + ("\n[stderr]\n" + err_text if err_text.strip() else "")
        redacted, counts = redactor.redact(text)
        if cid == "system_versions":
            versions = parse_versions(redacted)
            status, errors, data = "not_parsed", [], {}
        else:
            res = parse_result(cid, redacted, {"returncode": raw.get("returncode"),
                                               "timed_out": raw.get("timed_out")}, parser=parser)
            status, errors, data = res.status, res.errors, res.data
            if cid == "os":
                caption = data.get("Caption")
        filename = f"{cid}.txt"
        (session_dir / filename).write_text(redacted, encoding="utf-8")
        entries.append({
            "id": cid, "command": command, "file": filename, "started": started,
            "duration_s": raw.get("duration", 0.0), "returncode": raw.get("returncode"),
            "timed_out": bool(raw.get("timed_out")), "status": status, "errors": errors,
            "complete": (cid == "system_versions" or status == "ok"
                         or (status == "empty" and cid in VALID_EMPTY_IDS)),
            "access_denied": status == "access_denied",
            "encoding": codec, "encoding_basis": basis,
            "bytes_stdout": len(raw.get("stdout", b"")), "bytes_stderr": len(raw.get("stderr", b"")),
            "redactions": counts,
        })
    manifest = {
        "tool": "capture_fixtures", "version": VERSION, "created": datetime.now().isoformat(timespec="seconds"),
        "windows": {"caption": caption, **versions},
        "synthetic": False, "commands": entries,
        "redaction_totals": dict(redactor.totals),
        "incomplete_count": sum(1 for e in entries if not e["complete"]),
    }
    (session_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest


# ---------- review and export ----------

def review_text(manifest):
    lines = [f"{'id':<20}{'status':<15}{'exit':<6}{'secs':<8}{'redacted':<10}"]
    for e in manifest["commands"]:
        lines.append(f"{e['id']:<20}{e['status']:<15}{str(e['returncode']):<6}{e['duration_s']:<8}"
                     f"{sum(e['redactions'].values()):<10}")
    lines.append(f"Incomplete: {manifest['incomplete_count']}   Windows: {manifest['windows'].get('windows_version')}"
                 f"   PowerShell: {manifest['windows'].get('powershell')}")
    return "\n".join(lines)


def remove_entries(session_dir, manifest, ids):
    session_dir = Path(session_dir)
    for e in list(manifest["commands"]):
        if e["id"] in ids:
            (session_dir / e["file"]).unlink(missing_ok=True)
            manifest["commands"].remove(e)
    manifest["excluded_by_reviewer"] = sorted(ids)
    (session_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest


def export_zip(session_dir):
    session_dir = Path(session_dir)
    zip_path = session_dir.with_suffix(".zip")
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as z:
        for p in sorted(session_dir.iterdir()):
            z.write(p, arcname=f"{session_dir.name}/{p.name}")
    return zip_path


def interactive(out_dir, deep=False, timeout=120, input_fn=input, runner=run_command, print_fn=print):
    print_fn(CONSENT)
    if input_fn("\nType YES to continue, anything else to cancel: ").strip() != "YES":
        print_fn("Cancelled. Nothing was collected.")
        return None
    session = Path(out_dir) / datetime.now().strftime("%Y%m%d-%H%M%S")
    manifest = capture(allowed_commands(deep), session, runner=runner, timeout=timeout)
    print_fn(review_text(manifest))
    print_fn(f"Files are in: {session}")
    ids = {i.strip() for i in input_fn("Exclude ids from the export (comma separated, Enter for none): ").split(",")
           if i.strip()}
    if ids:
        remove_entries(session, manifest, ids)
    if input_fn("Type EXPORT to create a zip of these files, or press Enter to keep them local only: ").strip() == "EXPORT":
        zip_path = export_zip(session)
        print_fn(f"Exported: {zip_path}")
        return zip_path
    print_fn("Kept local only.")
    return session


def main(argv=None):
    ap = argparse.ArgumentParser(description="Collect read-only Windows diagnostic output for Shakil fixtures.")
    ap.add_argument("--list", action="store_true", help="show the commands that would run, and exit")
    ap.add_argument("--deep", action="store_true", help="also run DISM /ScanHealth (slow)")
    ap.add_argument("--timeout", type=int, default=120, help="seconds per command (default 120)")
    ap.add_argument("--out", default=str(DEFAULT_OUT), help="output folder")
    args = ap.parse_args(argv)
    if args.list:
        for cid, cmd, _ in allowed_commands(args.deep):
            print(f"{cid:<18} {cmd}")
        return 0
    if not sys.platform.startswith("win"):
        print("capture_fixtures must run on Windows. Use --list to see the commands.")
        return 2
    interactive(args.out, deep=args.deep, timeout=args.timeout)
    return 0


if __name__ == "__main__":
    sys.exit(main())
