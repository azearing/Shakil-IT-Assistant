"""Repair engine: plan -> one-time approval -> admin check -> restore point -> backup -> change
-> verify -> re-diagnose -> rollback guidance -> log. Nothing runs without the plan ID."""
import json
import re
import time
import uuid
from pathlib import Path

from diagnostics import CHECKS, run_all
from parsers import OUTPUT_TO_MODULE, check_completeness
from policy import validate as validate_policy
from powershell_agent import classify
from repair_modules import MODULES, SEVERITY_RANK, Finding

BACKUP_ROOT = Path.home() / ".shakil" / "backups"
IS_ADMIN = ("([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent())"
            ".IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)")
USER_FOLDERS = re.compile(r"documents|desktop|downloads|pictures|videos|music|onedrive", re.I)
TEMP_ROOTS = re.compile(r"\$env:TEMP|C:\\Windows\\Temp", re.I)
REPAIR_TIMEOUT = 1800  # DISM and SFC can run for a long time


def diagnose(agent):
    """Run the base checks and each module's extra commands once, then analyze.
    Returns (outputs, findings), with findings sorted by severity."""
    outputs = run_all(agent)
    for m in MODULES:
        for key, cmd in m.extra.items():
            outputs[key] = agent.run_trusted(cmd).strip()
    findings = [f for m in MODULES for f in m.analyze(outputs)]
    commands = {**CHECKS, **{k: c for m in MODULES for k, c in m.extra.items()}}
    metas = {k: agent.last_meta.get(c) for k, c in commands.items()}
    for res in check_completeness(outputs, metas):
        findings.append(Finding(
            "diagnostics", f"Could not fully verify {res.name}", "info",
            f"The {res.name} check returned an incomplete result ({res.status}).",
            "Shakil could not confirm this check, so it is not reported as healthy. "
            "Run the check again or run Shakil as Administrator.",
            evidence=res.name,
            manual_advice="; ".join((res.errors + res.warnings)[:3])))
    findings.sort(key=lambda f: SEVERITY_RANK[f.severity])
    return outputs, findings


def check_step_safety(step):
    """Return a reason to refuse the step, or None if it may run after approval."""
    ok, reason = validate_policy(step.command)
    if not ok:
        return f"Not on the approved repair policy: {reason}."
    if classify(step.command) == "blocked":
        return "Blocked by safety policy."
    if "Remove-Item" in step.command:
        if not TEMP_ROOTS.search(step.command):
            return "Deletion outside the temp folders is not allowed."
        if USER_FOLDERS.search(step.command):
            return "Deletion that touches user folders is not allowed."
    return None


class RepairEngine:
    def __init__(self, agent, backup_root=BACKUP_ROOT):
        self.agent = agent
        self.backup_root = Path(backup_root)
        self.plans = {}

    def is_admin(self):
        return self.agent.run_trusted(IS_ADMIN).strip().lower() == "true"

    def plan(self, findings):
        """Build a plan from findings. Returns (plan_id or None, text to show the user)."""
        actionable = [f for f in findings if f.steps]
        lines = []
        for f in findings:
            lines.append(f"[{f.severity.upper()}] {f.title}\n  Why: {f.explanation}")
            for i, s in enumerate(f.steps, 1):
                lines.append(f"  {i}. {s.description}\n     command: {s.command}")
            if f.manual_advice:
                lines.append(f"  Manual: {f.manual_advice}")
        if not actionable:
            return None, "\n".join(lines) or "Nothing to repair."
        pid = uuid.uuid4().hex[:6]
        self.plans[pid] = actionable
        steps = [s for f in actionable for s in f.steps]
        if any(s.needs_admin for s in steps):
            lines.append("This plan requires Administrator rights.")
        if any(s.reboot for s in steps):
            lines.append("Some steps need a restart before they can be verified.")
        lines.append(f"Nothing runs until you type: /repair-approve {pid}")
        return pid, "\n".join(lines)

    def execute(self, pid):
        findings = self.plans.get(pid)
        if findings is None:
            return {"error": f"No approved plan '{pid}'."}
        steps = [s for f in findings for s in f.steps]
        if any(s.needs_admin for s in steps) and not self.is_admin():
            return {"error": "Administrator rights are required. Restart Shakil as Administrator. "
                             "Nothing was changed, and the plan is still waiting."}
        del self.plans[pid]  # approval is one-time

        run_id = f"{time.strftime('%Y%m%d-%H%M%S')}-{pid}"
        bdir = self.backup_root / run_id
        bdir.mkdir(parents=True, exist_ok=True)
        restore = self.agent._run(
            f"Checkpoint-Computer -Description 'Shakil repair {pid}' "
            "-RestorePointType MODIFY_SETTINGS -ErrorAction Stop")
        restore_ok = not re.search(r"error|exception|not found|timed out", restore, re.I)
        self.agent.log("restore_point", run_id, restore or "ok")

        results = []
        for f in findings:
            for i, s in enumerate(f.steps):
                r = {"finding": f.title, "step": s.description, "command": s.command,
                     "status": "", "output": "", "verify_output": "", "backup": None,
                     "rollback": s.rollback}
                reason = check_step_safety(s)
                if reason:
                    r.update(status="refused", output=reason)
                    results.append(r)
                    continue
                if s.backup_command:
                    path = bdir / f"{f.module}-{i}.txt"
                    path.write_text(self.agent.run_trusted(s.backup_command), encoding="utf-8")
                    r["backup"] = str(path)
                out = self.agent._run(s.command, timeout=REPAIR_TIMEOUT)
                self.agent.log("repair", s.command, out)
                run_meta = self.agent.last_meta.get(s.command, {})
                if run_meta.get("timed_out") or run_meta.get("cancelled"):
                    r.update(status="timeout" if run_meta.get("timed_out") else "cancelled",
                             output=out[:1000])
                    results.append(r)
                    continue
                verify = self.agent.run_trusted(s.verify_command)
                verify_rc = self.agent.last_meta.get(s.verify_command, {}).get("returncode")
                ok = bool(re.search(s.expect, verify, re.I | re.M)) and verify_rc in (None, 0)
                status = "applied_restart_to_verify" if s.reboot else (
                    "verified" if ok else "failed_verification")
                r.update(status=status, output=out[:1000], verify_output=verify[:500])
                results.append(r)

        _, after = diagnose(self.agent)
        real_after = [f for f in after if f.module != "diagnostics"]
        unverified = sorted({f.evidence for f in after if f.module == "diagnostics"})
        unverified_modules = {OUTPUT_TO_MODULE.get(k) for k in unverified}
        before_keys = {f.key for f in findings}
        after_keys = {f.key for f in real_after}
        unproven = {f.key for f in findings
                    if any(r["finding"] == f.title and r["status"] != "verified" for r in results)}
        result = {
            "plan_id": pid,
            "run_id": run_id,
            "restore_point": "created" if restore_ok else f"unavailable: {restore[:200]}",
            "before": [f.summary() for f in findings],
            "after": [f.summary() for f in after],
            "steps": results,
            "resolved": sorted(k for k in before_keys - after_keys
                               if k.split(":")[0] not in unverified_modules and k not in unproven),
            "not_verified": sorted(unproven),
            "remaining": sorted(before_keys & after_keys),
            "new_issues": sorted(after_keys - before_keys),
            "unverified": unverified,
            "failed_operations": [r for r in results if r["status"] in ("failed_verification", "refused")],
            "restart_required": any(r["status"] == "applied_restart_to_verify" for r in results),
            "rollback": [f"{r['step']}: {r['rollback']}" for r in results if r["rollback"]]
                        + [f"Full rollback: open System Restore (rstrui.exe) and choose 'Shakil repair {pid}'."],
        }
        (bdir / "result.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
        self.agent.log("repair_summary", run_id,
                       json.dumps({"resolved": result["resolved"], "remaining": result["remaining"]}))
        return result
