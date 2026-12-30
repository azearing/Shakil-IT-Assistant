"""Approved repair policy. A command may run as a repair only if it fully matches one of these
patterns. AI-generated text and user input are never executed directly: they are checked here first.
Read-only diagnostics are classified separately by powershell_agent.classify."""
import re

SERVICE = r"(WinDefend|mpssvc|Dhcp|Dnscache|BFE|EventLog|wuauserv|Winmgmt|Schedule)"
# Must stay identical to the temp-cleanup command in repair_modules._temp (a test checks this).
TEMP_CLEAN = ("Get-ChildItem -LiteralPath $env:TEMP -Force -ErrorAction SilentlyContinue | "
              "Where-Object { $_.LastWriteTime -lt (Get-Date).AddDays(-7) } | "
              "Remove-Item -Recurse -Force -ErrorAction SilentlyContinue")

APPROVED = [
    r"DISM /Online /Cleanup-Image /RestoreHealth",
    r"DISM /Online /Cleanup-Image /CheckHealth",
    r"sfc /scannow",
    r"sfc /verifyonly",
    r"chkdsk C: /scan",
    r"Clear-DnsClientCache",
    r"netsh winsock reset; netsh int ip reset",
    rf"Start-Service -Name {SERVICE}",
    rf"Set-Service -Name (?P<svc>{SERVICE}) -StartupType Manual; Start-Service -Name (?P=svc)",
    r"Set-NetFirewallProfile -Profile (Domain|Private|Public) -Enabled True",
    r"Update-MpSignature",
    re.escape(TEMP_CLEAN),
]
MAX_LENGTH = 500
_COMPILED = [re.compile(p) for p in APPROVED]


def validate(command):
    """Return (True, 'approved') or (False, reason). Never raises."""
    if not isinstance(command, str) or not command.strip():
        return False, "empty command"
    cmd = command.strip()
    if len(cmd) > MAX_LENGTH:
        return False, "command is too long"
    if re.search(r"[\r\n`]|\$\(|@\(", cmd):
        return False, "line breaks, backticks and sub-expressions are not allowed"
    if any(p.fullmatch(cmd) for p in _COMPILED):
        return True, "approved"
    return False, "command is not on the approved repair list"
