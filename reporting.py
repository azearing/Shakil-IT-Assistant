"""Reports in JSON, TXT and HTML. Everything is built from plain dicts, so a future GUI can reuse them."""
import html
import json
import time
from pathlib import Path

REPORT_DIR = Path.home() / ".shakil" / "reports"
SYSTEM_KEYS = ("System", "CPU", "RAM", "GPU")
FORMATS = ("json", "txt", "html")
CSS = ("body{font-family:Segoe UI,Arial,sans-serif;margin:2rem;color:#1d1d1f}"
       "table{border-collapse:collapse;width:100%}td,th{border:1px solid #ddd;padding:6px;"
       "text-align:left;vertical-align:top}pre{background:#f5f5f7;padding:8px;white-space:pre-wrap}"
       ".critical{color:#b00020}.high{color:#c45500}.medium{color:#8a6d00}.low,.info{color:#2e7d32}")


def build_report(outputs, findings, result=None):
    return {
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "system": {k: outputs.get(k, "") for k in SYSTEM_KEYS},
        "problems": [f.summary() for f in findings],   # state before repair
        "repairs": result,                             # steps, before/after, failures, rollback
        "recommendations": [f.manual_advice for f in findings if f.manual_advice],
    }


def render_findings(findings):
    return "\n".join(f"[{f.severity.upper():<8}] {f.title}\n    {f.explanation}" for f in findings)


def render_result(result):
    if "error" in result:
        return result["error"]
    lines = [f"Repair run {result['run_id']} (restore point: {result['restore_point']})"]
    lines += [f"  {r['status']:<24} {r['step']}" for r in result["steps"]]
    lines.append("Resolved: " + (", ".join(result["resolved"]) or "none"))
    lines.append("Still present: " + (", ".join(result["remaining"]) or "none"))
    if result["new_issues"]:
        lines.append("New issues: " + ", ".join(result["new_issues"]))
    if result["restart_required"]:
        lines.append("Restart Windows, then run /scan to verify.")
    lines.append("Rollback guidance:")
    lines += [f"  - {x}" for x in result["rollback"]]
    return "\n".join(lines)


def to_txt(r):
    out = [f"SHAKIL SYSTEM REPORT  {r['generated_at']}", "", "SYSTEM"]
    out += [f"  {k}: {v.replace(chr(10), chr(10) + '    ')}" for k, v in r["system"].items()]
    out += ["", "PROBLEMS (before repair)"]
    out += [f"  [{p['severity'].upper()}] {p['title']}\n      {p['explanation']}" for p in r["problems"]] \
        or ["  None found."]
    rep = r["repairs"]
    if rep and "error" not in rep:
        out += ["", "REPAIRS"] + [f"  {s['status']}: {s['step']}" for s in rep["steps"]]
        out += ["", "AFTER REPAIR",
                "  Resolved: " + (", ".join(rep["resolved"]) or "none"),
                "  Still present: " + (", ".join(rep["remaining"]) or "none")]
        out += ["", "FAILED OPERATIONS"] + ([f"  - {s['step']}: {s['status']}" for s in rep["failed_operations"]]
                                            or ["  None."])
        out += ["", "ROLLBACK"] + [f"  - {x}" for x in rep["rollback"]]
    out += ["", "RECOMMENDATIONS"] + [f"  - {x}" for x in r["recommendations"]] or ["  None."]
    return "\n".join(out)


def to_html(r):
    e = html.escape
    problems = "".join(
        f"<tr><td class='{e(p['severity'])}'>{e(p['severity'].upper())}</td><td>{e(p['title'])}</td>"
        f"<td>{e(p['explanation'])}</td><td><pre>{e(p['evidence'])}</pre></td></tr>"
        for p in r["problems"]) or "<tr><td colspan=4>None found.</td></tr>"
    system = "".join(f"<tr><th>{e(k)}</th><td><pre>{e(v)}</pre></td></tr>" for k, v in r["system"].items())
    rep = r["repairs"] or {}
    steps = "".join(
        f"<tr><td>{e(s['status'])}</td><td>{e(s['step'])}</td><td><pre>{e(s['verify_output'])}</pre></td></tr>"
        for s in rep.get("steps", [])) or "<tr><td colspan=3>No repairs run.</td></tr>"
    failed = "".join(f"<li>{e(s['step'])}: {e(s['status'])}</li>" for s in rep.get("failed_operations", [])) \
        or "<li>None</li>"
    recs = "".join(f"<li>{e(x)}</li>" for x in r["recommendations"]) or "<li>None</li>"
    after = (f"Resolved: {e(', '.join(rep.get('resolved', [])) or 'none')}<br>"
             f"Still present: {e(', '.join(rep.get('remaining', [])) or 'none')}") if rep else "No repairs run."
    return f"""<!doctype html><html><head><meta charset="utf-8"><title>Shakil report</title>
<style>{CSS}</style></head><body>
<h1>Shakil System Report</h1><p>Generated {e(r['generated_at'])}</p>
<h2>System</h2><table>{system}</table>
<h2>Detected problems (before repair)</h2>
<table><tr><th>Severity</th><th>Problem</th><th>Explanation</th><th>Evidence</th></tr>{problems}</table>
<h2>Repairs</h2><table><tr><th>Status</th><th>Step</th><th>Verification output</th></tr>{steps}</table>
<h2>After repair</h2><p>{after}</p>
<h2>Failed operations</h2><ul>{failed}</ul>
<h2>Recommendations</h2><ul>{recs}</ul></body></html>"""


def save_reports(report, folder=REPORT_DIR, fmts=FORMATS):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    writers = {"json": lambda: json.dumps(report, indent=2), "txt": lambda: to_txt(report),
               "html": lambda: to_html(report)}
    paths = {}
    for fmt in fmts:
        path = folder / f"shakil-report-{stamp}.{fmt}"
        path.write_text(writers[fmt](), encoding="utf-8")
        paths[fmt] = str(path)
    return paths
