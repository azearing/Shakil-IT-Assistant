"""Repair modules. Each module reads diagnostic output and returns findings with a severity,
a plain-language explanation and optional repair steps. Modules never run commands themselves;
the engine runs steps only after the user approves the plan."""
import re
from collections import Counter
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from typing import Callable, Optional

SEVERITY_RANK = {"critical": 0, "high": 1, "medium": 2, "low": 3, "info": 4}
CRITICAL_SERVICES = {"WinDefend": "critical", "mpssvc": "high", "Dhcp": "high", "Dnscache": "high",
                     "BFE": "high", "EventLog": "high", "wuauserv": "medium",
                     "Winmgmt": "medium", "Schedule": "medium"}


@dataclass
class Step:
    description: str
    command: str
    verify_command: str
    expect: str                      # regex the verify output must match
    needs_admin: bool = True
    backup_command: Optional[str] = None
    rollback: str = ""
    reboot: bool = False


@dataclass
class Finding:
    module: str
    title: str
    severity: str
    cause: str
    explanation: str
    evidence: str = ""
    manual_advice: str = ""
    steps: list = field(default_factory=list)

    @property
    def key(self):
        return f"{self.module}:{self.title}"

    def summary(self):
        d = asdict(self)
        d["steps"] = [s.description for s in self.steps]
        d["key"] = self.key
        return d


@dataclass
class Module:
    name: str
    extra: dict        # output key -> read-only PowerShell command
    analyze: Callable  # analyze(outputs: dict) -> list[Finding]


def _sfc(out):
    text = out.get("CBS log", "")
    if not text.strip():
        return []
    return [Finding("sfc_dism", "Corrupted Windows system files", "high",
        "CBS.log reports component store corruption.",
        "Some Windows system files are damaged. This can cause crashes, failed updates and strange errors. "
        "Old log entries can also match, so confirm with the scan.",
        evidence=text[-400:],
        steps=[
            Step("Repair the Windows component store (DISM)",
                 "DISM /Online /Cleanup-Image /RestoreHealth",
                 "DISM /Online /Cleanup-Image /CheckHealth",
                 r"No component store corruption detected",
                 rollback="Not reversible on its own. Use the restore point created before the repair."),
            Step("Scan and repair protected system files (SFC)",
                 "sfc /scannow", "sfc /verifyonly",
                 r"did not find any integrity violations",
                 rollback="Not reversible on its own. Use the restore point created before the repair."),
        ])]


def _network(out):
    findings = []
    internet = out.get("Internet", "").strip().lower()
    dns = out.get("DNS", "")
    if internet == "false":
        findings.append(Finding("network_dns", "No internet connection", "critical",
            "The PC cannot reach 1.1.1.1.",
            "This PC cannot reach the internet. The cause may be the network stack, DNS, or the cable or Wi-Fi.",
            evidence="Test-Connection 1.1.1.1 returned False",
            steps=[
                Step("Flush the DNS resolver cache", "Clear-DnsClientCache",
                     "Test-Connection 1.1.1.1 -Count 2 -Quiet", r"True", needs_admin=False,
                     backup_command="ipconfig /all",
                     rollback="The DNS cache rebuilds itself. Nothing to undo."),
                Step("Reset the Winsock and TCP/IP stack (restart required)",
                     "netsh winsock reset; netsh int ip reset",
                     "Test-Connection 1.1.1.1 -Count 2 -Quiet", r"True",
                     backup_command="ipconfig /all", reboot=True,
                     rollback="Restore the restore point to undo. Your network settings are in the backup file."),
            ]))
    elif internet == "true" and not re.search(r"\d+\.\d+\.\d+\.\d+", dns):
        findings.append(Finding("network_dns", "DNS lookups are failing", "high",
            "Internet works, but website names do not resolve.",
            "Your PC can reach the internet by address but cannot turn names like microsoft.com into addresses. "
            "This is usually a stale DNS cache or a DNS server problem.",
            evidence=dns[:300] or "no DNS answer",
            steps=[Step("Flush the DNS resolver cache", "Clear-DnsClientCache",
                        "Resolve-DnsName microsoft.com -ErrorAction SilentlyContinue | "
                        "Select-Object -First 1 -ExpandProperty IPAddress",
                        r"\d+\.\d+\.\d+\.\d+", needs_admin=False, backup_command="ipconfig /all",
                        rollback="The DNS cache rebuilds itself. Nothing to undo.")],
            manual_advice="If it still fails, check your router or set a public DNS server in network settings."))
    return findings


def _temp(out):
    m = re.search(r"[\d.]+", out.get("Temp size MB", ""))
    if not m or float(m.group()) < 1024:
        return []
    mb = float(m.group())
    return [Finding("temp_cleanup", "Large temporary-file folder", "low",
        f"The temp folder holds about {mb / 1024:.1f} GB.",
        "Old temporary files take up disk space. Shakil can remove items older than 7 days from your temp "
        "folder only.",
        evidence=f"{mb:.0f} MB in the temp folder",
        steps=[Step("Remove temp files older than 7 days (temp folder only)",
            "Get-ChildItem -LiteralPath $env:TEMP -Force -ErrorAction SilentlyContinue | "
            "Where-Object { $_.LastWriteTime -lt (Get-Date).AddDays(-7) } | "
            "Remove-Item -Recurse -Force -ErrorAction SilentlyContinue",
            "(Get-ChildItem -LiteralPath $env:TEMP -Recurse -Force -ErrorAction SilentlyContinue | "
            "Measure-Object -Property Length -Sum).Sum / 1MB",
            r"^\s*\d", needs_admin=False,
            rollback="Deleted temp files cannot be restored. Apps recreate them as needed.")],
        manual_advice="Documents, Desktop, Downloads and other user folders are never touched.")]


def _disks(out):
    text = out.get("Disks", "")
    if not re.search(r"Unhealthy|Warning", text, re.I):
        return []
    return [Finding("disk_health", "A drive reports a health warning", "critical",
        "The drive's health status is not Healthy.",
        "A drive that reports a warning may be failing. Back up your important files now.",
        evidence=text[:400],
        steps=[Step("Run a read-only online scan of drive C:", "chkdsk C: /scan",
                    "Get-PhysicalDisk | Select-Object -ExpandProperty HealthStatus", r"Healthy",
                    rollback="Read-only scan. Nothing to undo.")],
        manual_advice="If the scan finds errors or the warning returns, replace the drive. Shakil never runs "
                      "chkdsk /f automatically because it needs a restart.")]


def _services(out):
    findings = []
    rows = re.findall(r"^(\S+)\s+(Running|Stopped|Paused)\s+(Automatic|Manual|Disabled)",
                      out.get("Services", ""), re.M)
    for name, status, start in rows:
        if status != "Stopped" or name not in CRITICAL_SERVICES:
            continue
        if start == "Disabled":
            cmd = f"Set-Service -Name {name} -StartupType Manual; Start-Service -Name {name}"
            rollback = f"Set-Service -Name {name} -StartupType Disabled"
        else:
            cmd = f"Start-Service -Name {name}"
            rollback = f"Stop-Service -Name {name}, but only if you stopped it on purpose."
        findings.append(Finding("services", f"Service {name} is stopped", CRITICAL_SERVICES[name],
            f"{name} is {start.lower()} but not running.",
            f"A Windows service that should be running is stopped. This can break protection, networking "
            f"or system logging.",
            evidence=f"{name} {status} {start}",
            steps=[Step(f"Start the {name} service" + (" (and set it to Manual first)" if start == "Disabled" else ""),
                        cmd, f"(Get-Service -Name {name}).Status", r"Running",
                        backup_command=f"Get-Service -Name {name} | Format-List Name,Status,StartType",
                        rollback=rollback)]))
    return findings


def _startup(out):
    lines = [l for l in out.get("Startup items", "").splitlines() if l.strip()]
    entries = max(0, len(lines) - 2)  # header and dashes
    findings = []
    temp_hits = [l for l in lines if re.search(r"\\Temp\\", l, re.I)]
    if temp_hits:
        findings.append(Finding("startup", "A startup entry runs from a Temp folder", "high",
            "A program in a Temp folder is set to start with Windows.",
            "Programs in Temp folders are often installers or malware. Check this entry before trusting it.",
            evidence="\n".join(temp_hits[:3]),
            manual_advice="Review it in Task Manager > Startup apps. Shakil does not remove startup entries."))
    if entries > 15:
        findings.append(Finding("startup", f"{entries} programs start with Windows", "low",
            "Many startup items slow boot time.",
            "Lots of startup programs make Windows slower to become ready.",
            evidence=f"{entries} startup entries",
            manual_advice="Disable apps you do not need in Task Manager > Startup apps."))
    return findings


def _defender(out):
    text = out.get("Defender", "")
    findings = []
    if re.search(r"AMServiceEnabled\s*:\s*False", text, re.I):
        findings.append(Finding("defender", "Microsoft Defender service is off", "critical",
            "The Defender antivirus service is not running.",
            "Your PC has no active antivirus protection from Defender right now.",
            evidence="AMServiceEnabled : False",
            manual_advice="Open Windows Security > Virus & threat protection. Shakil only reports this; "
                          "it does not change Defender settings."))
    if re.search(r"RealTimeProtectionEnabled\s*:\s*False", text, re.I):
        findings.append(Finding("defender", "Real-time protection is off", "high",
            "Defender is not scanning files as they open.",
            "Real-time protection catches threats as they run. It is off on this PC.",
            evidence="RealTimeProtectionEnabled : False",
            manual_advice="Turn it on in Windows Security > Virus & threat protection. Shakil never disables "
                          "protection and does not change this for you."))
    m = re.search(r"AntivirusSignatureLastUpdated\s*:\s*(.+)", text)
    if m:
        try:
            when = datetime.strptime(m.group(1).strip(), "%m/%d/%Y %I:%M:%S %p")
        except ValueError:
            when = None
        if when and datetime.now() - when > timedelta(days=7):
            findings.append(Finding("defender", "Virus definitions are out of date", "medium",
                "Defender signatures have not updated in over a week.",
                "Old definitions miss newer threats. Updating them is safe and reversible by simply updating again.",
                evidence=f"Last update: {m.group(1).strip()}",
                steps=[Step("Update Defender virus definitions", "Update-MpSignature",
                            "(Get-MpComputerStatus).AntivirusSignatureAge", r"^\s*[0-2]\s*$",
                            needs_admin=False,
                            rollback="Not reversible, and you should not want to. Newer definitions are safer.")]))
    return findings


def _firewall(out):
    findings = []
    for profile in re.findall(r"^(Domain|Private|Public)\s+False", out.get("Firewall", ""), re.M):
        findings.append(Finding("firewall", f"Firewall is off for the {profile} profile", "high",
            f"The Windows Firewall {profile} profile is disabled.",
            f"The firewall for {profile.lower()} networks is off, so inbound connections are not filtered there.",
            evidence=f"{profile} False",
            steps=[Step(f"Turn the {profile} firewall profile on",
                        f"Set-NetFirewallProfile -Profile {profile} -Enabled True",
                        f"(Get-NetFirewallProfile -Profile {profile}).Enabled", r"True",
                        rollback=f"Turning it off again would lower protection. Only do that for a known need.")]))
    return findings


def _crashes(out):
    findings = []
    dumps = out.get("Minidumps (BSOD)", "")
    if re.search(r"\.dmp", dumps, re.I):
        findings.append(Finding("crashes", "Blue-screen crash dumps found", "high",
            "Windows saved crash dumps, so the PC has bluescreened.",
            "A blue screen usually points to a driver, memory, or disk problem. The dump files show when it happened.",
            evidence=dumps[:300],
            manual_advice="Note recent driver or hardware changes. Update GPU and chipset drivers from the maker's "
                          "site, then run Windows Memory Diagnostic."))
    if "Kernel-Power" in out.get("Recent critical errors", ""):
        findings.append(Finding("crashes", "Unexpected shutdowns (Kernel-Power 41)", "medium",
            "Windows recorded power loss or unexpected restarts.",
            "The PC shut off or restarted without a clean shutdown. Overheating, power, or driver problems are common causes.",
            manual_advice="Check cooling and power settings, and update drivers."))
    counts = Counter(re.findall(r"Faulting application name:\s*([^,\s]+)", out.get("App crashes", "")))
    for app, n in counts.most_common(3):
        if n >= 3:
            findings.append(Finding("crashes", f"{app} keeps crashing", "medium",
                f"{n} recent crashes recorded for {app}.",
                f"The app {app} has crashed {n} times recently. A damaged install or a conflicting add-on is common.",
                evidence=f"{n} crashes",
                manual_advice="Repair or update it from Settings > Apps > Installed apps. "
                              "Shakil does not uninstall apps automatically."))
    return findings


MODULES = [
    Module("sfc_dism", {"CBS log": r"Select-String -Path C:\Windows\Logs\CBS\CBS.log -Pattern 'Corrupt' "
                                   r"-SimpleMatch -ErrorAction SilentlyContinue | Select-Object -Last 5 | "
                                   r"ForEach-Object { $_.Line }"}, _sfc),
    Module("network_dns", {}, _network),
    Module("temp_cleanup", {"Temp size MB": "(Get-ChildItem -LiteralPath $env:TEMP -Recurse -Force "
                                            "-ErrorAction SilentlyContinue | Measure-Object -Property Length "
                                            "-Sum).Sum / 1MB"}, _temp),
    Module("disk_health", {}, _disks),
    Module("services", {"Services": "Get-Service -Name " + ",".join(CRITICAL_SERVICES) +
                                    " | Select-Object Name,Status,StartType | Format-Table -AutoSize"}, _services),
    Module("startup", {"Startup items": "Get-CimInstance Win32_StartupCommand | "
                                        "Select-Object Name,Command,Location | Format-Table -Wrap"}, _startup),
    Module("defender", {}, _defender),
    Module("firewall", {}, _firewall),
    Module("crashes", {"App crashes": "Get-WinEvent -FilterHashtable @{LogName='Application';"
                                      "ProviderName='Application Error'} -MaxEvents 30 "
                                      "-ErrorAction SilentlyContinue | ForEach-Object { $_.Message.Split([char]10)[0] }"},
           _crashes),
]
