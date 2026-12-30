import { useEffect, useState } from "react";
import { ActivityRow, Client, ComponentResult, Hardware, ModelInfo, Settings, TestResult, messageOf } from "./api";
import { Card, ProviderForm, StatusPill } from "./components";

function field(hw: Hardware | null, id: string, key: string): string {
  const v = hw?.[id]?.data?.[key];
  return v === undefined || v === null || v === "" ? "not detected" : String(v);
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

// ---------- First launch ----------

export function Welcome({ client, onDone }: { client: Client; onDone: (s: Settings) => void }) {
  const [hw, setHw] = useState<Hardware | null>(null);
  const [hwError, setHwError] = useState<string | null>(null);
  const [finishing, setFinishing] = useState(false);
  const [finishError, setFinishError] = useState<string | null>(null);

  useEffect(() => {
    client.hardware().then(setHw).catch((e) => setHwError(messageOf(e)));
  }, [client]);

  async function finish() {
    setFinishing(true);
    setFinishError(null);
    try {
      onDone(await client.saveSettings({ first_run_done: true }));
    } catch (e) {
      setFinishError(messageOf(e));
      setFinishing(false);
    }
  }

  return (
    <div className="welcome">
      <h1>Welcome to Shakil</h1>
      <p>
        Shakil is your Windows IT assistant. It checks this PC's health, explains problems in plain language,
        and offers repairs. Repairs run only after you approve them.
      </p>

      <Card title="1. Connect an AI provider">
        <p className="muted">
          Shakil uses an AI service to explain results and answer questions. Enter the service details and your
          API key. The key is stored in Windows Credential Manager. You can skip this step and add a provider
          later in Model Manager.
        </p>
        <ProviderForm client={client} onSaved={() => undefined} />
      </Card>

      <Card title="2. This PC">
        {hwError && <p className="error">{hwError}</p>}
        {!hw && !hwError && <p className="muted">Detecting hardware...</p>}
        {hw && (
          <dl className="facts">
            <dt>Processor</dt>
            <dd>{field(hw, "cpu", "Name")}</dd>
            <dt>Memory</dt>
            <dd>
              {field(hw, "ram", "TotalGB")} GB total, {field(hw, "ram", "FreeGB")} GB free
            </dd>
            <dt>Graphics</dt>
            <dd>{field(hw, "gpu", "Name")}</dd>
          </dl>
        )}
      </Card>

      <div className="actions">
        <button className="primary" onClick={finish} disabled={finishing}>
          {finishing ? "Opening..." : "Open Shakil"}
        </button>
        {finishError && <p className="error">{finishError}</p>}
      </div>
    </div>
  );
}

// ---------- PC Health ----------

export function Dashboard({ client }: { client: Client }) {
  const [hw, setHw] = useState<Hardware | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const load = () => {
    setLoading(true);
    setError(null);
    client
      .hardware()
      .then(setHw)
      .catch((e) => setError(messageOf(e)))
      .finally(() => setLoading(false));
  };
  useEffect(load, [client]);

  const disks = ((hw?.disks?.data?.disks ?? []) as Record<string, unknown>[]);
  const volumes = ((hw?.volumes?.data?.volumes ?? []) as Record<string, unknown>[]);

  return (
    <div className="screen">
      <header className="screen-head">
        <h1>PC Health</h1>
        <button onClick={load} disabled={loading}>{loading ? "Reading..." : "Refresh"}</button>
      </header>
      {error && <p className="error">{error}</p>}
      <div className="grid">
        <Card title="Processor">
          <StatusPill status={hw?.cpu?.status ?? "..."} />
          <p>{field(hw, "cpu", "Name")}</p>
          <p className="muted">Load {field(hw, "cpu", "LoadPercentage")}%, {field(hw, "cpu", "NumberOfCores")} cores</p>
          <Problems c={hw?.cpu} />
        </Card>
        <Card title="Memory">
          <StatusPill status={hw?.ram?.status ?? "..."} />
          <p>{field(hw, "ram", "FreeGB")} GB free of {field(hw, "ram", "TotalGB")} GB</p>
          <Problems c={hw?.ram} />
        </Card>
        <Card title="Graphics">
          <StatusPill status={hw?.gpu?.status ?? "..."} />
          <p>{field(hw, "gpu", "Name")}</p>
          <p className="muted">Driver {field(hw, "gpu", "DriverVersion")}</p>
          <Problems c={hw?.gpu} />
        </Card>
      </div>
      <Card title="Drives">
        <StatusPill status={hw?.disks?.status ?? "..."} />
        {disks.length > 0 && (
          <table>
            <thead>
              <tr>
                <th>Drive</th>
                <th>Type</th>
                <th>Health</th>
              </tr>
            </thead>
            <tbody>
              {disks.map((d, i) => (
                <tr key={i}>
                  <td>{String(d.FriendlyName ?? "unknown")}</td>
                  <td>{String(d.MediaType ?? "unknown")}</td>
                  <td>{String(d.HealthStatus ?? "unknown")}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        <Problems c={hw?.disks} />
      </Card>
      <Card title="Volumes">
        <StatusPill status={hw?.volumes?.status ?? "..."} />
        {volumes.length > 0 && (
          <table>
            <thead>
              <tr>
                <th>Letter</th>
                <th>Free</th>
                <th>Size</th>
              </tr>
            </thead>
            <tbody>
              {volumes.map((v, i) => (
                <tr key={i}>
                  <td>{String(v.DriveLetter ?? "-")}</td>
                  <td>{String(v.SizeRemaining ?? "?")}</td>
                  <td>{String(v.Size ?? "?")}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        <Problems c={hw?.volumes} />
      </Card>
    </div>
  );
}

// ---------- Model Manager ----------

export function ModelManager({ client }: { client: Client }) {
  const [models, setModels] = useState<ModelInfo[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [results, setResults] = useState<Record<string, string>>({});
  const [pendingDelete, setPendingDelete] = useState<string | null>(null);

  const load = () =>
    client
      .models()
      .then(setModels)
      .catch((e) => setError(messageOf(e)));
  useEffect(() => {
    load();
  }, [client]);

  async function test(name: string) {
    setResults((r) => ({ ...r, [name]: "Testing..." }));
    try {
      const t: TestResult = await client.testModel(name);
      setResults((r) => ({
        ...r,
        [name]: t.ok ? `Connected in ${t.latency_ms} ms` : `Failed: ${t.error ?? "unknown error"}`,
      }));
      load();
    } catch (e) {
      setResults((r) => ({ ...r, [name]: messageOf(e) }));
    }
  }

  async function remove(name: string) {
    try {
      await client.deleteModel(name);
      setPendingDelete(null);
      load();
    } catch (e) {
      setError(messageOf(e));
    }
  }

  return (
    <div className="screen">
      <header className="screen-head">
        <h1>Model Manager</h1>
      </header>
      {error && <p className="error">{error}</p>}
      <Card title="Configured providers">
        {models && models.length === 0 && <p className="muted">No providers yet. Add one below.</p>}
        {models && models.length > 0 && (
          <table>
            <thead>
              <tr>
                <th>Name</th>
                <th>Model</th>
                <th>Tier</th>
                <th>Key</th>
                <th>Status</th>
                <th>Tokens</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {models.map((m) => (
                <tr key={m.name}>
                  <td>{m.name}</td>
                  <td>{m.model}</td>
                  <td>{m.tier}</td>
                  <td>{m.key_saved ? "saved" : "missing"}</td>
                  <td>
                    <span className={`dot ${m.available ? "ok" : "bad"}`} /> {m.available ? "ready" : "unavailable"}
                  </td>
                  <td>{m.tokens_used}</td>
                  <td className="row-actions">
                    <button onClick={() => test(m.name)}>Test</button>
                    {pendingDelete === m.name ? (
                      <button className="danger" onClick={() => remove(m.name)}>Confirm delete</button>
                    ) : (
                      <button onClick={() => setPendingDelete(m.name)}>Delete</button>
                    )}
                    {results[m.name] && <span className="muted"> {results[m.name]}</span>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>
      <Card title="Add a provider">
        <ProviderForm client={client} onSaved={load} />
      </Card>
    </div>
  );
}

// ---------- AI Assistant ----------

interface ChatLine {
  role: "you" | "shakil" | "error";
  text: string;
  source?: string;
}

export function Assistant({ client }: { client: Client }) {
  const [lines, setLines] = useState<ChatLine[]>([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);

  async function send() {
    const text = input.trim();
    if (!text || busy) return;
    setInput("");
    setLines((l) => [...l, { role: "you", text }]);
    setBusy(true);
    try {
      const r = await client.chat(text);
      setLines((l) => [...l, { role: "shakil", text: r.reply, source: `${r.provider} / ${r.model}` }]);
    } catch (e) {
      setLines((l) => [...l, { role: "error", text: messageOf(e) }]);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="screen chat">
      <header className="screen-head">
        <h1>AI Assistant</h1>
      </header>
      <div className="transcript">
        {lines.length === 0 && (
          <p className="muted">Ask about a problem, an error message, or how to understand a result.</p>
        )}
        {lines.map((l, i) => (
          <div key={i} className={`bubble ${l.role}`}>
            <p>{l.text}</p>
            {l.source && <small className="muted">{l.source}</small>}
          </div>
        ))}
        {busy && <p className="muted">Shakil is thinking...</p>}
      </div>
      <p className="muted small">Replies are advice only. Shakil never runs a command from a reply.</p>
      <form
        className="chat-input"
        onSubmit={(e) => {
          e.preventDefault();
          void send();
        }}
      >
        <input value={input} onChange={(e) => setInput(e.target.value)} placeholder="Describe the problem" maxLength={4000} />
        <button type="submit" className="primary" disabled={busy || !input.trim()}>Send</button>
      </form>
    </div>
  );
}

// ---------- Activity Log ----------

export function ActivityLog({ client }: { client: Client }) {
  const [rows, setRows] = useState<ActivityRow[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = () =>
    client
      .activity(200)
      .then(setRows)
      .catch((e) => setError(messageOf(e)));
  useEffect(() => {
    load();
  }, [client]);

  return (
    <div className="screen">
      <header className="screen-head">
        <h1>Activity Log</h1>
        <button onClick={load}>Refresh</button>
      </header>
      {error && <p className="error">{error}</p>}
      {rows && rows.length === 0 && <p className="muted">Nothing logged yet.</p>}
      {rows && rows.length > 0 && (
        <table>
          <thead>
            <tr>
              <th>When</th>
              <th>Action</th>
              <th>Detail</th>
              <th>Result</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r, i) => (
              <tr key={i}>
                <td>{new Date(r.time * 1000).toLocaleString()}</td>
                <td>{r.action}</td>
                <td className="mono">{r.command}</td>
                <td className="mono">{r.result}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}

// ---------- Settings ----------

export function SettingsScreen({
  client,
  settings,
  onSettings,
}: {
  client: Client;
  settings: Settings;
  onSettings: (s: Settings) => void;
}) {
  const [error, setError] = useState<string | null>(null);

  async function change(patch: Partial<Settings>) {
    setError(null);
    try {
      onSettings(await client.saveSettings(patch));
    } catch (e) {
      setError(messageOf(e));
    }
  }

  return (
    <div className="screen">
      <header className="screen-head">
        <h1>Settings</h1>
      </header>
      {error && <p className="error">{error}</p>}
      <Card title="Appearance">
        <label>
          Theme
          <select value={settings.theme} onChange={(e) => change({ theme: e.target.value as "dark" | "light" })}>
            <option value="dark">Dark</option>
            <option value="light">Light</option>
          </select>
        </label>
      </Card>
      <Card title="Setup">
        <p className="muted">Show the first-launch setup again the next time you open Shakil.</p>
        <button onClick={() => change({ first_run_done: false })}>Show setup again</button>
      </Card>
    </div>
  );
}
