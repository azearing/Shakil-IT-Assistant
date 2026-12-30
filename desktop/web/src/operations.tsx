import { useEffect, useState } from "react";
import { ComponentResult, Client, Finding, RepairPlan, RepairResult, messageOf } from "./api";
import { Card, StatusPill } from "./components";

const SEVERITY_ORDER = ["critical", "high", "medium", "low", "info"] as const;

// The only way a repair can start: a plan exists and the user typed APPROVE exactly.
export function canRunRepair(planId: string | null, typed: string): boolean {
  return planId !== null && typed === "APPROVE";
}

function Problems({ c }: { c: ComponentResult | undefined }) {
  const items = [...(c?.errors ?? []), ...(c?.warnings ?? [])];
  if (!items.length) return null;
  return (
    <ul className="problems">
      {items.map((t, i) => (
        <li key={i}>{t}</li>
      ))}
    </ul>
  );
}

function Busy({ text }: { text: string }) {
  return <p className="muted busy">{text}</p>;
}

// ---------- System Diagnostics ----------

export function Diagnostics({ client }: { client: Client }) {
  const [findings, setFindings] = useState<Finding[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function scan() {
    setBusy(true);
    setError(null);
    try {
      const r = await client.scan();
      setFindings(r.findings);
    } catch (e) {
      setError(messageOf(e));
    } finally {
      setBusy(false);
    }
  }

  const counts = SEVERITY_ORDER.map((s) => ({ s, n: (findings ?? []).filter((f) => f.severity === s).length }));
  const real = (findings ?? []).filter((f) => f.module !== "diagnostics");
  const unverified = (findings ?? []).filter((f) => f.module === "diagnostics");

  return (
    <div className="screen">
      <header className="screen-head">
        <h1>System Diagnostics</h1>
        <button className="primary" onClick={scan} disabled={busy}>
          {busy ? "Scanning..." : "Run full scan"}
        </button>
      </header>
      <p className="muted">
        The scan reads Windows health checks and explains each problem it finds. It changes nothing. A full scan
        can take a minute or two. Fixes are offered on the Auto Repair screen.
      </p>
      {busy && <Busy text="Reading disks, services, Defender, firewall, network and event logs..." />}
      {error && <p className="error">{error}</p>}
      {findings && (
        <>
          <div className="summary">
            {counts.map((c) => (
              <span key={c.s} className={`pill ${c.s === "critical" || c.s === "high" ? "bad" : c.s === "info" ? "" : "warn"}`}>
                {c.s}: {c.n}
              </span>
            ))}
          </div>
          {real.length === 0 && <p className="muted">No problems found in the checks that could run.</p>}
          {real.map((f) => (
            <Card key={f.key} title={f.title}>
              <span className={`pill ${f.severity === "critical" || f.severity === "high" ? "bad" : "warn"}`}>
                {f.severity}
              </span>
              <p>{f.explanation}</p>
              {f.cause && <p className="muted">Cause: {f.cause}</p>}
              {f.evidence && <pre className="evidence">{f.evidence}</pre>}
              {f.manual_advice && <p><strong>What you can do:</strong> {f.manual_advice}</p>}
              {f.steps.length > 0 && <p className="muted">Available fix: {f.steps.join("; ")} (Auto Repair)</p>}
            </Card>
          ))}
          {unverified.length > 0 && (
            <Card title="Checks that could not be fully verified">
              <ul className="problems">
                {unverified.map((f) => (
                  <li key={f.key}>{f.title}. {f.manual_advice}</li>
                ))}
              </ul>
            </Card>
          )}
        </>
      )}
    </div>
  );
}

// ---------- Auto Repair ----------

export function AutoRepair({ client }: { client: Client }) {
  const [phase, setPhase] = useState<"idle" | "planning" | "planned" | "running" | "done">("idle");
  const [plan, setPlan] = useState<RepairPlan | null>(null);
  const [typed, setTyped] = useState("");
  const [result, setResult] = useState<RepairResult | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function buildPlan() {
    setPhase("planning");
    setError(null);
    setResult(null);
    setTyped("");
    try {
      await client.scan();
      const p = await client.plan();
      setPlan(p);
      setPhase("planned");
    } catch (e) {
      setError(messageOf(e));
      setPhase("idle");
    }
  }

  async function run() {
    if (!canRunRepair(plan?.plan_id ?? null, typed) || !plan?.plan_id) return;
    setPhase("running");
    setError(null);
    try {
      setResult(await client.approve(plan.plan_id, typed));
      setPhase("done");
    } catch (e) {
      setError(messageOf(e));
      setPhase("planned");
    }
  }

  function reset() {
    setPhase("idle");
    setPlan(null);
    setTyped("");
    setResult(null);
    setError(null);
  }

  return (
    <div className="screen">
      <header className="screen-head">
        <h1>Auto Repair</h1>
      </header>
      <p className="muted">
        Shakil scans the PC, explains each problem and lists the exact actions it would take. Nothing changes until
        you type APPROVE. Each repair records a restore point and a backup where possible, then checks the result.
        Shakil never disables Defender or the firewall, and it never raises its own privileges.
      </p>
      {error && <p className="error">{error}</p>}
      {(phase === "idle" || phase === "done") && (
        <button className="primary" onClick={buildPlan}>Scan and build repair plan</button>
      )}
      {phase === "planning" && <Busy text="Scanning and building the plan..." />}

      {plan && (phase === "planned" || phase === "running" || phase === "done") && (
        <Card title={plan.plan_id ? "Proposed actions" : "Plan"}>
          <pre className="evidence">{plan.text}</pre>
          {plan.plan_id && phase !== "done" && (
            <div className="approve">
              <label>
                Type APPROVE to run these actions
                <input value={typed} onChange={(e) => setTyped(e.target.value)} placeholder="APPROVE" autoComplete="off" />
              </label>
              <button className="danger" onClick={run} disabled={!canRunRepair(plan.plan_id, typed) || phase === "running"}>
                {phase === "running" ? "Running repairs..." : "Run approved repairs"}
              </button>
            </div>
          )}
          {phase === "running" && <Busy text="Creating a restore point and running the approved actions. This can take several minutes." />}
        </Card>
      )}

      {result && (
        <Card title="Result">
          <p>Restore point: <strong>{result.restore_point}</strong></p>
          <table>
            <thead>
              <tr>
                <th>Status</th>
                <th>Step</th>
                <th>Rollback</th>
              </tr>
            </thead>
            <tbody>
              {result.steps.map((s, i) => (
                <tr key={i}>
                  <td><StatusPill status={s.status === "verified" ? "ok" : s.status === "applied_restart_to_verify" ? "partial" : "error"} /> {s.status}</td>
                  <td>{s.step}</td>
                  <td className="muted">{s.rollback || "none"}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <p><strong>Resolved:</strong> {result.resolved.length ? result.resolved.join(", ") : "none"}</p>
          <p><strong>Still present:</strong> {result.remaining.length ? result.remaining.join(", ") : "none"}</p>
          {result.unverified.length > 0 && (
            <p className="problems">Could not verify: {result.unverified.join(", ")}</p>
          )}
          {result.restart_required && <p className="problems">Restart Windows, then run a scan to confirm.</p>}
          {result.rollback.length > 0 && (
            <>
              <p><strong>How to undo:</strong></p>
              <ul>{result.rollback.map((r, i) => <li key={i}>{r}</li>)}</ul>
            </>
          )}
          <button onClick={reset}>Start over</button>
        </Card>
      )}
    </div>
  );
}

// ---------- Security Center ----------

export function Security({ client }: { client: Client }) {
  const [data, setData] = useState<Record<string, ComponentResult> | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const load = () => {
    setLoading(true);
    setError(null);
    client
      .security()
      .then(setData)
      .catch((e) => setError(messageOf(e)))
      .finally(() => setLoading(false));
  };
  useEffect(load, [client]);

  const d = data?.defender?.data ?? {};
  const profiles = (data?.firewall?.data?.profiles ?? {}) as Record<string, boolean>;

  return (
    <div className="screen">
      <header className="screen-head">
        <h1>Security Center</h1>
        <button onClick={load} disabled={loading}>{loading ? "Checking..." : "Refresh"}</button>
      </header>
      <p className="muted">
        Shakil reports these settings and never changes them. To turn protection on, use Windows Security.
      </p>
      {error && <p className="error">{error}</p>}
      <div className="grid">
        <Card title="Microsoft Defender">
          <StatusPill status={data?.defender?.status ?? "..."} />
          <p>Antivirus service: {d.am_service === true ? "running" : d.am_service === false ? "stopped" : "unknown"}</p>
          <p>Real-time protection: {d.realtime === true ? "on" : d.realtime === false ? "OFF" : "unknown"}</p>
          <p className="muted">Signatures updated: {String(d.signature_updated ?? "unknown")}</p>
          <Problems c={data?.defender} />
        </Card>
        <Card title="Windows Firewall">
          <StatusPill status={data?.firewall?.status ?? "..."} />
          {Object.keys(profiles).length > 0 && (
            <table>
              <tbody>
                {Object.entries(profiles).map(([name, on]) => (
                  <tr key={name}>
                    <td>{name}</td>
                    <td>{on ? "on" : <span className="error">OFF</span>}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          <Problems c={data?.firewall} />
        </Card>
      </div>
    </div>
  );
}

// ---------- Network Center ----------

export function Network({ client }: { client: Client }) {
  const [data, setData] = useState<Record<string, ComponentResult> | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const load = () => {
    setLoading(true);
    setError(null);
    client
      .network()
      .then(setData)
      .catch((e) => setError(messageOf(e)))
      .finally(() => setLoading(false));
  };
  useEffect(load, [client]);

  const connected = data?.internet?.data?.connected;
  const resolved = data?.dns?.data?.resolved_to;

  return (
    <div className="screen">
      <header className="screen-head">
        <h1>Network Center</h1>
        <button onClick={load} disabled={loading}>{loading ? "Checking..." : "Check now"}</button>
      </header>
      <p className="muted">
        Checks the internet by reaching 1.1.1.1 and name lookups by resolving microsoft.com. To repair a network
        problem (flush DNS, reset the network stack), run a scan and use Auto Repair.
      </p>
      {error && <p className="error">{error}</p>}
      <div className="grid">
        <Card title="Internet">
          <StatusPill status={data?.internet?.status ?? "..."} />
          <p>{connected === true ? "Connected" : connected === false ? "No connection" : "Unknown"}</p>
          <Problems c={data?.internet} />
        </Card>
        <Card title="DNS">
          <StatusPill status={data?.dns?.status ?? "..."} />
          <p>{resolved ? `microsoft.com resolved to ${String(resolved)}` : resolved === null ? "Names did not resolve" : "Unknown"}</p>
          <Problems c={data?.dns} />
        </Card>
      </div>
    </div>
  );
}

// ---------- Reports ----------

export function Reports({ client }: { client: Client }) {
  const [names, setNames] = useState<string[] | null>(null);
  const [formats, setFormats] = useState<Record<string, boolean>>({ json: true, txt: true, html: true });
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [open, setOpen] = useState<{ name: string; text: string } | null>(null);

  const load = () =>
    client
      .reports()
      .then(setNames)
      .catch((e) => setError(messageOf(e)));
  useEffect(() => {
    load();
  }, [client]);

  async function create() {
    const chosen = Object.keys(formats).filter((f) => formats[f]);
    if (!chosen.length) {
      setError("Choose at least one format.");
      return;
    }
    setError(null);
    setMessage(null);
    try {
      const r = await client.createReport(chosen);
      setMessage(`Created ${r.files.join(", ")}`);
      load();
    } catch (e) {
      setError(messageOf(e));
    }
  }

  async function view(name: string) {
    setError(null);
    try {
      setOpen({ name, text: await client.reportText(name) });
    } catch (e) {
      setError(messageOf(e));
    }
  }

  return (
    <div className="screen">
      <header className="screen-head">
        <h1>Reports</h1>
      </header>
      <p className="muted">
        A report is built from the most recent scan and repair run. Run a scan in System Diagnostics first.
      </p>
      {error && <p className="error">{error}</p>}
      {message && <p className="message">{message}</p>}
      <Card title="Create a report">
        <div className="row-actions">
          {Object.keys(formats).map((f) => (
            <label key={f} className="inline">
              <input
                type="checkbox"
                checked={formats[f]}
                onChange={(e) => setFormats((s) => ({ ...s, [f]: e.target.checked }))}
              />{" "}
              {f.toUpperCase()}
            </label>
          ))}
          <button className="primary" onClick={create}>Create report</button>
        </div>
      </Card>
      <Card title="Saved reports">
        {names && names.length === 0 && <p className="muted">No reports yet.</p>}
        {names && names.length > 0 && (
          <table>
            <tbody>
              {names.map((n) => (
                <tr key={n}>
                  <td className="mono">{n}</td>
                  <td>
                    <button onClick={() => view(n)}>View</button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>
      {open && (
        <Card title={open.name}>
          <p className="muted small">Shown as plain text. HTML reports appear as source here.</p>
          <pre className="evidence">{open.text}</pre>
          <button onClick={() => setOpen(null)}>Close</button>
        </Card>
      )}
    </div>
  );
}
