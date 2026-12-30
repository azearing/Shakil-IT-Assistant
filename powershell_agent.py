"""PowerShell agent. Read-only checks run automatically. Anything that changes the system
needs an explicit /approve, gets a restore point first, and every action is logged.
Dangerous commands are blocked outright, and registry edits stay manual."""
import re
import sqlite3
import subprocess
import threading
import time
import uuid
from pathlib import Path

from policy import validate as validate_policy

# Prepended to every command at run time (not to the policy-checked text) so output decodes predictably.
ENCODING_PREFIX = ("[Console]::OutputEncoding=[Text.Encoding]::UTF8; "
                   "$ProgressPreference='SilentlyContinue'; ")


def decode_output(raw):
    """Decode command output. sfc and some native tools write UTF-16 when redirected; others use
    UTF-8 or the OEM code page (cp437 as a fallback). Never raises."""
    if not raw:
        return ""
    if raw[:2] == b"\xff\xfe":
        return raw[2:].decode("utf-16-le", errors="replace")
    if raw[:2] == b"\xfe\xff":
        return raw[2:].decode("utf-16-be", errors="replace")
    if b"\x00" in raw[:200]:
        return raw.decode("utf-16-le", errors="replace")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("cp437", errors="replace")

DB_PATH = Path.home() / ".shakil" / "audit.db"

BLOCKED = [
    r"format-volume", r"\bformat\s+[a-z]:", r"\bdiskpart\b", r"\bbcdedit\b", r"\bcipher\s+/w",
    r"set-mppreference.*disable", r"set-netfirewallprofile.*false",
    r"netsh\s+advfirewall\s+set.*state\s+off", r"\bstop-computer\b", r"\brestart-computer\b",
    r"\bshutdown\b", r"remove-item.*(c:\\windows|c:\\program files)",
    r"\biex\b|invoke-expression", r"downloadstring|downloadfile",
]

READ_ONLY = re.compile(
    r"^(get-|test-|resolve-|measure-|select-|where-object|sort-object|format-(table|list)|write-output)",
    re.I)


def classify(command):
    """Return 'blocked', 'read_only', or 'change'."""
    if any(re.search(p, command, re.I) for p in BLOCKED):
        return "blocked"
    segments = [s.strip() for s in re.split(r"[|;]", command) if s.strip()]
    if segments and all(READ_ONLY.match(s) for s in segments):
        return "read_only"
    if re.search(r"HKLM:|HKCU:|HKEY_|\breg\s", command, re.I):
        return "blocked"  # registry writes are reviewed by hand, never run by the agent
    return "change"


class PowerShellAgent:
    def __init__(self):
        self.pending = {}
        self.last_meta = {}              # command -> {returncode, timed_out, cancelled}
        self.cancel_event = threading.Event()
        DB_PATH.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(DB_PATH, check_same_thread=False)
        self._db_lock = threading.Lock()
        self.db.execute("CREATE TABLE IF NOT EXISTS audit "
                        "(ts REAL, action TEXT, command TEXT, result TEXT)")
        self.db.commit()

    def log(self, action, command, result=""):
        with self._db_lock:
            self.db.execute("INSERT INTO audit VALUES (?,?,?,?)",
                            (time.time(), action, command, result[:2000]))
            self.db.commit()

    def cancel(self):
        """Ask the running command to stop. Takes effect within about half a second."""
        self.cancel_event.set()

    def _run(self, command, timeout=300):
        self.cancel_event.clear()
        meta = {"returncode": None, "timed_out": False, "cancelled": False}
        self.last_meta[command] = meta
        try:
            proc = subprocess.Popen(
                ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", ENCODING_PREFIX + command],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        except FileNotFoundError:
            meta["returncode"] = -1
            return "powershell.exe not found. This tool needs Windows."
        waited = 0.0
        while True:
            try:
                out, err = proc.communicate(timeout=0.5)
                break
            except subprocess.TimeoutExpired:
                waited += 0.5
                if self.cancel_event.is_set():
                    proc.kill()
                    proc.communicate()
                    meta["cancelled"] = True
                    return "Cancelled by user."
                if waited >= timeout:
                    proc.kill()
                    proc.communicate()
                    meta["timed_out"] = True
                    return f"Command timed out after {timeout} seconds."
        meta["returncode"] = proc.returncode
        return (decode_output(out) + decode_output(err)).strip()[:8000]

    def run_trusted(self, command):
        """Run a read-only command that the app itself wrote (diagnostics)."""
        out = self._run(command)
        self.log("diagnostic", command, out)
        return out

    def propose(self, command, purpose="AI suggestion"):
        """Entry point for every command, whether from the AI or the user."""
        kind = classify(command)
        if kind == "blocked":
            self.log("blocked", command)
            return f"Blocked by safety policy, not run:\n{command}"
        if kind == "change":
            ok, reason = validate_policy(command)
            if not ok:
                self.log("policy_refused", command, reason)
                return f"Not run: {reason}. Shakil only runs approved repairs.\n{command}"
        if kind == "read_only":
            return f"Read-only check, ran automatically:\n{self.run_trusted(command)}"
        pid = uuid.uuid4().hex[:6]
        self.pending[pid] = (command, purpose)
        self.log("proposed", command, purpose)
        return (f"Needs your approval ({purpose}):\n{command}\n"
                f"Type /approve {pid} to run it. A restore point is created first.")

    def approve(self, pid):
        if pid not in self.pending:
            return f"No pending action '{pid}'."
        command, purpose = self.pending.pop(pid)
        ok, reason = validate_policy(command)
        if not ok:
            self.log("policy_refused", command, reason)
            return f"Not run: {reason}."
        restore = self._run(
            "Checkpoint-Computer -Description 'Shakil before change' "
            "-RestorePointType MODIFY_SETTINGS -ErrorAction Stop")
        self.log("restore_point", command, restore)
        output = self._run(command)
        self.log("approved_change", command, output)
        return (f"Ran: {purpose}\nRestore point result: {restore or 'none'}\n{output}\n\n"
                "Rollback: open System Restore (rstrui.exe) and pick 'Shakil before change'.")
