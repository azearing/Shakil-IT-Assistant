"""Hardened parsers for Windows diagnostic output.

Rules:
- Parsers never raise. Each returns a ParseResult with a status.
- 'ok' needs a known success pattern. A non-zero exit code is never 'ok' (see parse_result).
- Empty, localized, unexpected, partial, access-denied and timeout results are reported, not treated as healthy.
- Handles PowerShell 5.1 (en-US dates) and 7+ (ISO dates), UTF-16 output, nulls, BOMs, and Format-Table
  columns separated by a single space (column boundaries come from the dash line).
"""
import re
from dataclasses import dataclass, field
from datetime import datetime

ACCESS_RE = re.compile(r"access is denied|requires elevation|requires administrator|0x80070005|"
                       r"UnauthorizedAccessException", re.I)
MISSING_RE = re.compile(r"is not recognized|CommandNotFoundException", re.I)
DATE_FORMATS = ("%m/%d/%Y %I:%M:%S %p", "%m/%d/%Y %H:%M:%S", "%Y-%m-%dT%H:%M:%S",
                "%Y-%m-%d %H:%M:%S", "%d.%m.%Y %H:%M:%S", "%Y/%m/%d %H:%M:%S")
SERVICES_EXPECTED = ["WinDefend", "mpssvc", "Dhcp", "Dnscache", "BFE", "EventLog",
                     "wuauserv", "Winmgmt", "Schedule"]
# Outputs where an empty result is a valid answer (no dumps, no events, no crashes).
VALID_EMPTY = {"Minidumps (BSOD)", "Recent critical errors", "App crashes", "CBS log"}
# Diagnostic output key -> repair module that depends on it.
OUTPUT_TO_MODULE = {"Internet": "network_dns", "DNS": "network_dns", "Disks": "disk_health",
                    "Defender": "defender", "Firewall": "firewall", "Services": "services",
                    "Startup items": "startup", "CBS log": "sfc_dism", "Temp size MB": "temp_cleanup",
                    "App crashes": "crashes", "Minidumps (BSOD)": "crashes",
                    "Recent critical errors": "crashes"}


@dataclass
class ParseResult:
    name: str
    status: str  # ok | partial | empty | error | timeout | access_denied | localized | unexpected
    data: dict = field(default_factory=dict)
    errors: list = field(default_factory=list)
    warnings: list = field(default_factory=list)

    @property
    def ok(self):
        return self.status == "ok"

    def to_dict(self):
        return {"name": self.name, "status": self.status, "data": self.data,
                "errors": self.errors, "warnings": self.warnings}


# ---------- shared helpers ----------

def clean(text):
    text = (text or "").replace("\ufeff", "").replace("\x00", "").replace("\xa0", " ")
    text = re.sub(r"\[[=\s]*\d*(?:\.\d+)?%?\][^\n]*", "", text)  # DISM/SFC progress bars
    return text.replace("\r", "")


def is_null(value):
    return value is None or str(value).strip().lower() in ("", "null", "none", "n/a", "{}")


def parse_date(value):
    """Accepts en-US (PS 5.1), ISO 8601 (PS 7+), and day-first German style. Returns datetime or None."""
    if is_null(value):
        return None
    s = re.sub(r"(:\d{2})\.\d+", r"\1", str(value).strip())  # fractional seconds
    s = re.sub(r"(Z|[+-]\d{2}:?\d{2})$", "", s)               # UTC offset
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            continue
    return None


def common_failure(text):
    if ACCESS_RE.search(text):
        return "access_denied", "Administrator rights are required (access denied)."
    if MISSING_RE.search(text):
        return "error", "Command is not available on this Windows version or edition."
    return None, None


def unknown_status(text):
    """Non-ASCII text that matched no known phrase is most likely a localized message."""
    return "localized" if re.search(r"[^\x00-\x7f]", text) else "unexpected"


def parse_kv(text):
    out = {}
    for key, value in re.findall(r"^[ \t]*([A-Za-z][A-Za-z0-9 ]*?)[ \t]*:[ \t]*(.*?)[ \t]*$", text, re.M):
        out[key.strip()] = None if is_null(value) else value
    return out


def parse_table(text, columns):
    """Parse a Format-Table block containing all `columns`. Returns (rows, warnings), or (None, [])
    if no such header exists. Column boundaries come from the dash line. Without a matching dash
    line, falls back to splitting on runs of 2+ spaces. Rows with text in a gap, or with fewer than
    two filled cells (wrapped continuation lines), are skipped and reported as warnings."""
    lines = text.splitlines()
    for i, line in enumerate(lines):
        names = line.split()
        if not all(c in names for c in columns):
            continue
        dash = lines[i + 1] if i + 1 < len(lines) else ""
        spans = [m.span() for m in re.finditer(r"-+", dash)] if re.fullmatch(r"[\s-]+", dash) else []
        if len(spans) != len(names):
            spans = []
        rows, warnings = [], []
        for row in lines[(i + 2) if spans else (i + 1):]:
            if not row.strip() or re.fullmatch(r"[\s-]+", row):
                continue
            if spans:
                cells = [row[a:(len(row) if j == len(spans) - 1 else b)].strip()
                         for j, (a, b) in enumerate(spans)]
                gaps = [row[spans[j][1]:spans[j + 1][0]].strip() for j in range(len(spans) - 1)]
                if any(gaps) or sum(1 for c in cells if c) < 2:
                    warnings.append(f"unaligned or wrapped line skipped: {row.strip()[:60]}")
                    continue
            else:
                cells = re.split(r"\s{2,}", row.strip())
                if len(cells) != len(names):
                    warnings.append(f"row has {len(cells)} cells, expected {len(names)}")
                    continue
            rows.append({n: (None if is_null(c) else c) for n, c in zip(names, cells)})
        return rows, warnings
    return None, []


def parse_kv_fields(name, text, required):
    t = clean(text)
    status, msg = common_failure(t)
    if status:
        return ParseResult(name, status, errors=[msg])
    if not t.strip():
        return ParseResult(name, "empty")
    kv = parse_kv(t)
    if not kv:
        return ParseResult(name, unknown_status(t), errors=["no key: value lines found"])
    data = {k: kv.get(k) for k in required}
    missing = [k for k in required if data[k] is None]
    return ParseResult(name, "partial" if missing else "ok", data,
                       warnings=[f"missing or null: {k}" for k in missing])


# ---------- system tools ----------

def parse_sfc(text):
    t = clean(text)
    status, msg = common_failure(t)
    if status:
        return ParseResult("SFC", status, errors=[msg])
    if re.search(r"did not find any integrity violations", t, re.I):
        return ParseResult("SFC", "ok", {"result": "clean"})
    if re.search(r"found corrupt files and successfully repaired", t, re.I):
        return ParseResult("SFC", "ok", {"result": "repaired"},
                           warnings=["Repairs were made. Verification must confirm them."])
    if re.search(r"found corrupt files but was unable to fix", t, re.I):
        return ParseResult("SFC", "partial", {"result": "unrepaired"},
                           errors=["Some files could not be repaired. See CBS.log."])
    if re.search(r"could not perform the requested operation", t, re.I):
        return ParseResult("SFC", "error", errors=["SFC could not run. A restart or DISM repair may be needed first."])
    return ParseResult("SFC", unknown_status(t), errors=["No known SFC result text found."])


def parse_dism(text):
    t = clean(text)
    status, msg = common_failure(t)
    if status:
        return ParseResult("DISM", status, errors=[msg])
    if re.search(r"Error:\s*87\b", t):
        return ParseResult("DISM", "error", errors=["DISM rejected a parameter (error 87)."])
    if re.search(r"0x800f081f|source files could not be found", t, re.I):
        return ParseResult("DISM", "error", errors=[
            "Repair source files were not found (0x800f081f). Windows media or an offline source is needed."])
    if re.search(r"No component store corruption detected", t, re.I):
        return ParseResult("DISM", "ok", {"result": "healthy"})
    if re.search(r"component store is repairable", t, re.I):
        return ParseResult("DISM", "partial", {"result": "repairable"},
                           errors=["The component store is repairable. Run RestoreHealth."])
    if re.search(r"operation completed successfully", t, re.I):
        return ParseResult("DISM", "ok", {"result": "completed"})
    error_line = re.search(r"Error:\s*\d+.*", t)
    if error_line:
        return ParseResult("DISM", "error", errors=[error_line.group(0)[:120]])
    return ParseResult("DISM", unknown_status(t), errors=["No known DISM result text found."])


def parse_chkdsk(text):
    t = clean(text)
    status, msg = common_failure(t)
    if status:
        return ParseResult("CHKDSK", status, errors=[msg])
    if re.search(r"found no problems", t, re.I):
        return ParseResult("CHKDSK", "ok", {"result": "no problems"})
    if re.search(r"made corrections", t, re.I):
        return ParseResult("CHKDSK", "ok", {"result": "corrected"},
                           warnings=["Errors were corrected. Scan again to confirm."])
    if re.search(r"found problems", t, re.I):
        return ParseResult("CHKDSK", "partial", {"result": "problems found"},
                           errors=["Problems were found. Back up data before running chkdsk /f."])
    return ParseResult("CHKDSK", unknown_status(t), errors=["No known CHKDSK result text found."])


def parse_physical_disks(text):
    t = clean(text)
    status, msg = common_failure(t)
    if status:
        return ParseResult("Disks", status, errors=[msg])
    if not t.strip():
        return ParseResult("Disks", "empty")
    rows, warnings = parse_table(t, ["FriendlyName", "HealthStatus"])
    if rows is None:
        return ParseResult("Disks", unknown_status(t), errors=["Disk table header not found."])
    missing = [r.get("FriendlyName") or "?" for r in rows if not r.get("HealthStatus")]
    warnings += [f"no health status for {m}" for m in missing]
    not_healthy = [r["FriendlyName"] for r in rows if r.get("HealthStatus") not in (None, "Healthy")]
    return ParseResult("Disks", "partial" if warnings else "ok",
                       {"disks": rows, "not_healthy": not_healthy}, warnings=warnings)


def parse_volumes(text):
    t = clean(text)
    status, msg = common_failure(t)
    if status:
        return ParseResult("Volumes", status, errors=[msg])
    if not t.strip():
        return ParseResult("Volumes", "empty")
    rows, warnings = parse_table(t, ["DriveLetter", "SizeRemaining", "Size"])
    if rows is None:
        return ParseResult("Volumes", unknown_status(t), errors=["Volume table header not found."])
    return ParseResult("Volumes", "partial" if warnings else "ok", {"volumes": rows}, warnings=warnings)


def parse_os(text):
    res = parse_kv_fields("System", text, ["Caption", "Version", "LastBootUpTime"])
    raw = res.data.get("LastBootUpTime")
    if raw:
        boot = parse_date(raw)
        if boot:
            res.data["LastBootUpTime"] = boot.isoformat()
            res.data["uptime_days"] = round((datetime.now() - boot).total_seconds() / 86400, 1)
        else:
            res.warnings.append("unrecognized date format for LastBootUpTime")
            if res.status == "ok":
                res.status = "partial"
    return res


def parse_cpu(text):
    return parse_kv_fields("CPU", text, ["Name", "LoadPercentage", "NumberOfCores"])


def parse_ram(text):
    return parse_kv_fields("RAM", text, ["FreeGB", "TotalGB"])


def parse_gpu(text):
    return parse_kv_fields("GPU", text, ["Name", "DriverVersion", "Status"])


# ---------- security ----------

def parse_defender(text):
    t = clean(text)
    status, msg = common_failure(t)
    if status:
        return ParseResult("Defender", status, errors=[msg])
    if not t.strip():
        return ParseResult("Defender", "empty")
    kv = parse_kv(t)
    if not kv:
        return ParseResult("Defender", unknown_status(t), errors=["No Defender status fields found."])

    def flag(key):
        v = (kv.get(key) or "").lower()
        return v == "true" if v in ("true", "false") else None

    updated = parse_date(kv.get("AntivirusSignatureLastUpdated"))
    age = kv.get("AntivirusSignatureAge")
    data = {"am_service": flag("AMServiceEnabled"), "realtime": flag("RealTimeProtectionEnabled"),
            "signature_updated": updated.isoformat() if updated else None,
            "signature_age_days": int(age) if age and age.isdigit() else None}
    if data["am_service"] is None and data["realtime"] is None:
        return ParseResult("Defender", "unexpected", data, errors=["No Defender status fields found."])
    warnings = [f"missing or unreadable: {k}" for k in ("am_service", "realtime") if data[k] is None]
    if kv.get("AntivirusSignatureLastUpdated") and updated is None:
        warnings.append("unrecognized signature date format")
    return ParseResult("Defender", "partial" if warnings else "ok", data, warnings=warnings)


def parse_firewall(text):
    t = clean(text)
    status, msg = common_failure(t)
    if status:
        return ParseResult("Firewall", status, errors=[msg])
    if not t.strip():
        return ParseResult("Firewall", "empty")
    rows, warnings = parse_table(t, ["Name", "Enabled"])
    if rows is None:
        return ParseResult("Firewall", unknown_status(t), errors=["Firewall profile table not found."])
    profiles = {r["Name"]: r["Enabled"].lower() == "true" for r in rows
                if r.get("Name") and (r.get("Enabled") or "").lower() in ("true", "false")}
    warnings += [f"profile not reported: {p}" for p in sorted({"Domain", "Private", "Public"} - set(profiles))]
    return ParseResult("Firewall", "partial" if warnings else "ok", {"profiles": profiles}, warnings=warnings)


# ---------- services, startup, events, crashes ----------

def parse_services(text, expected=SERVICES_EXPECTED):
    t = clean(text)
    status, msg = common_failure(t)
    if status:
        return ParseResult("Services", status, errors=[msg])
    if not t.strip():
        return ParseResult("Services", "empty")
    rows, warnings = parse_table(t, ["Name", "Status", "StartType"])
    if rows is None:
        return ParseResult("Services", unknown_status(t), errors=["Service table not found."])
    seen = {r.get("Name") for r in rows}
    warnings += [f"service not reported: {n}" for n in expected if n not in seen]
    stopped = [r["Name"] for r in rows if r.get("Status") == "Stopped"]
    return ParseResult("Services", "partial" if warnings else "ok",
                       {"services": rows, "stopped": stopped}, warnings=warnings)


def parse_startup(text):
    t = clean(text)
    status, msg = common_failure(t)
    if status:
        return ParseResult("Startup items", status, errors=[msg])
    if not t.strip():
        return ParseResult("Startup items", "empty", {"count": 0})
    rows, warnings = parse_table(t, ["Name", "Command", "Location"])
    if rows is None:
        return ParseResult("Startup items", unknown_status(t), errors=["Startup table not found."])
    temp = [r for r in rows if re.search(r"\\Temp\\", r.get("Command") or "", re.I)]
    return ParseResult("Startup items", "partial" if warnings else "ok",
                       {"count": len(rows), "temp_entries": temp}, warnings=warnings)


def parse_events(text):
    t = clean(text)
    if not t.strip() or re.search(r"No events were found", t, re.I):
        return ParseResult("Recent critical errors", "empty", {"count": 0})
    status, msg = common_failure(t)
    if status:
        return ParseResult("Recent critical errors", status, errors=[msg])
    rows, warnings = parse_table(t, ["TimeCreated", "Id", "ProviderName"])
    if rows is None:
        return ParseResult("Recent critical errors", unknown_status(t), errors=["Event table not found."])
    kp41 = sum(1 for r in rows if r.get("Id") == "41" and "Kernel-Power" in (r.get("ProviderName") or ""))
    return ParseResult("Recent critical errors", "partial" if warnings else "ok",
                       {"count": len(rows), "kernel_power_41": kp41}, warnings=warnings)


def parse_minidumps(text):
    t = clean(text)
    status, msg = common_failure(t)
    if status:
        return ParseResult("Minidumps (BSOD)", status, errors=[msg])
    if not t.strip():
        return ParseResult("Minidumps (BSOD)", "empty", {"dumps": []})
    rows, warnings = parse_table(t, ["Name", "LastWriteTime"])
    if rows is None:
        return ParseResult("Minidumps (BSOD)", unknown_status(t), errors=["Dump listing not recognized."])
    dumps = [{"name": r["Name"], "time": r.get("LastWriteTime")}
             for r in rows if (r.get("Name") or "").lower().endswith(".dmp")]
    return ParseResult("Minidumps (BSOD)", "partial" if warnings else "ok", {"dumps": dumps}, warnings=warnings)


def parse_app_crashes(text):
    t = clean(text)
    if not t.strip():
        return ParseResult("App crashes", "empty", {"faults": 0})
    faults = re.findall(r"Faulting application name:\s*([^,\s]+)", t)
    if faults:
        return ParseResult("App crashes", "ok", {"faults": len(faults), "apps": sorted(set(faults))})
    return ParseResult("App crashes", unknown_status(t), errors=["No faulting application lines found."])


def parse_cbs(text):
    lines = [l for l in clean(text).splitlines() if l.strip()]
    return ParseResult("CBS log", "ok", {"matches": len(lines)})


def parse_temp(text):
    t = clean(text).strip()
    if not t:
        return ParseResult("Temp size MB", "empty")
    if re.fullmatch(r"\d+(?:\.\d+)?", t):
        return ParseResult("Temp size MB", "ok", {"mb": float(t)})
    return ParseResult("Temp size MB", "unexpected", errors=[t[:80]])


# ---------- network ----------

def parse_internet(text):
    t = clean(text).strip()
    if t.lower() in ("true", "false"):
        return ParseResult("Internet", "ok", {"connected": t.lower() == "true"})
    status, msg = common_failure(t)
    if status:
        return ParseResult("Internet", status, errors=[msg])
    if not t:
        return ParseResult("Internet", "empty")
    return ParseResult("Internet", unknown_status(t), errors=[t[:80]])


def parse_dns(text):
    t = clean(text)
    status, msg = common_failure(t)
    if status:
        return ParseResult("DNS", status, errors=[msg])
    if not t.strip():
        return ParseResult("DNS", "empty")
    ips = re.findall(r"\b\d{1,3}(?:\.\d{1,3}){3}\b", t)
    if ips:
        return ParseResult("DNS", "ok", {"resolved_to": ips[0]})
    if re.search(r"does not exist|could not be resolved|DNS name", t, re.I):
        return ParseResult("DNS", "ok", {"resolved_to": None})  # a valid measurement: resolution failed
    return ParseResult("DNS", unknown_status(t), errors=[t[:80]])


# ---------- dispatch and completeness ----------

PARSERS = {
    "System": parse_os, "CPU": parse_cpu, "RAM": parse_ram, "GPU": parse_gpu,
    "Disks": parse_physical_disks, "Defender": parse_defender, "Firewall": parse_firewall,
    "Services": parse_services, "Startup items": parse_startup, "Recent critical errors": parse_events,
    "Minidumps (BSOD)": parse_minidumps, "App crashes": parse_app_crashes, "CBS log": parse_cbs,
    "Temp size MB": parse_temp, "Internet": parse_internet, "DNS": parse_dns,
}


def parse_result(key, text, meta=None, parser=None):
    """Parse one diagnostic output. `meta` is the agent's record for the command:
    returncode, timed_out and cancelled. Output alone never makes a result 'ok'."""
    meta = meta or {}
    if meta.get("cancelled"):
        res = ParseResult(key, "error", errors=["Cancelled by user; output is incomplete."])
    elif meta.get("timed_out"):
        res = ParseResult(key, "timeout", errors=["Command timed out; output is incomplete."])
    else:
        fn = parser or PARSERS.get(key)
        res = fn(text or "") if fn else ParseResult(key, "unexpected", errors=["No parser registered."])
        rc = meta.get("returncode")
        if rc not in (None, 0) and res.status == "ok":
            res.status = "error"
            res.errors.append(f"exit code {rc} is not success; result not trusted")
    res.name = key
    return res


def check_completeness(outputs, metas=None):
    """Return ParseResults for every diagnostic that could not be fully verified.
    Valid empty results (no dumps, no events) are not reported."""
    metas = metas or {}
    problems = []
    for key, text in outputs.items():
        if key not in PARSERS:
            continue
        res = parse_result(key, text, metas.get(key))
        if res.status == "empty" and key in VALID_EMPTY:
            continue
        if res.status != "ok":
            problems.append(res)
    return problems
