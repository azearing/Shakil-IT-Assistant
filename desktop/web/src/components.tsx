import { FormEvent, ReactNode, useState } from "react";
import { Client, TestResult, messageOf } from "./api";

export function Notice({ title, text }: { title: string; text: string }) {
  return (
    <div className="notice">
      <h2>{title}</h2>
      <p>{text}</p>
    </div>
  );
}

export function Card({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="card">
      <h3>{title}</h3>
      {children}
    </section>
  );
}

export function StatusPill({ status }: { status: string }) {
  const tone = status === "ok" ? "ok" : status === "empty" || status === "partial" ? "warn" : "bad";
  return <span className={`pill ${tone}`}>{status}</span>;
}

export function ProviderForm({
  client,
  onSaved,
}: {
  client: Client;
  onSaved: (name: string) => void;
}) {
  const [form, setForm] = useState<Record<string, string>>({
    name: "",
    base_url: "https://",
    model: "",
    tier: "free",
    priority: "100",
    apiKey: "",
  });
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);

  const update = (key: string, value: string) => setForm((f) => ({ ...f, [key]: value }));

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setMessage(null);
    try {
      const name = form.name.trim();
      await client.addModel({
        name,
        base_url: form.base_url.trim(),
        model: form.model.trim(),
        tier: form.tier === "premium" ? "premium" : "free",
        priority: Number(form.priority) || 100,
      });
      let result: string;
      if (form.apiKey.trim()) {
        await client.saveKey(name, form.apiKey.trim());
        const test: TestResult = await client.testModel(name);
        result = test.ok
          ? `Saved. Connected in ${test.latency_ms} ms.`
          : `Saved, but the connection test failed: ${test.error ?? "unknown error"}`;
      } else {
        result = "Saved. Add an API key to connect this provider.";
      }
      setForm((f) => ({ ...f, apiKey: "" }));
      setMessage(result);
      onSaved(name);
    } catch (err) {
      setMessage(messageOf(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className="form" onSubmit={submit}>
      <label>
        Provider name
        <input value={form.name} onChange={(e) => update("name", e.target.value)} placeholder="my-provider" required />
      </label>
      <label>
        API address (https)
        <input value={form.base_url} onChange={(e) => update("base_url", e.target.value)} required />
      </label>
      <label>
        Model name
        <input value={form.model} onChange={(e) => update("model", e.target.value)} required />
      </label>
      <label>
        Tier
        <select value={form.tier} onChange={(e) => update("tier", e.target.value)}>
          <option value="free">Free</option>
          <option value="premium">Premium</option>
        </select>
      </label>
      <label>
        Priority (lower is tried first)
        <input type="number" min={1} max={1000} value={form.priority} onChange={(e) => update("priority", e.target.value)} />
      </label>
      <label>
        API key (stored in Windows Credential Manager, never shown again)
        <input type="password" autoComplete="off" value={form.apiKey} onChange={(e) => update("apiKey", e.target.value)} />
      </label>
      <button type="submit" className="primary" disabled={busy}>
        {busy ? "Saving..." : "Save provider"}
      </button>
      {message && <p className="message">{message}</p>}
    </form>
  );
}
