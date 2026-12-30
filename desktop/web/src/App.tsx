import { useEffect, useMemo, useState } from "react";
import { Client, Connection, Settings, createClient, messageOf, readConnection } from "./api";
import { Notice } from "./components";
import { ActivityLog, Assistant, Dashboard, ModelManager, SettingsScreen, Welcome } from "./screens";
import { AutoRepair, Diagnostics, Network, Reports, Security } from "./operations";

export type Page =
  | "assistant"
  | "dashboard"
  | "diagnostics"
  | "repair"
  | "security"
  | "network"
  | "models"
  | "reports"
  | "settings"
  | "activity";

export const NAV: { id: Page; label: string }[] = [
  { id: "assistant", label: "AI Assistant" },
  { id: "dashboard", label: "PC Health" },
  { id: "diagnostics", label: "System Diagnostics" },
  { id: "repair", label: "Auto Repair" },
  { id: "security", label: "Security Center" },
  { id: "network", label: "Network Center" },
  { id: "models", label: "Model Manager" },
  { id: "reports", label: "Reports" },
  { id: "settings", label: "Settings" },
  { id: "activity", label: "Activity Log" },
];

export const APP_VERSION = "0.7.0";

function screenFor(page: Page, client: Client, settings: Settings, onSettings: (s: Settings) => void) {
  switch (page) {
    case "assistant":
      return <Assistant client={client} />;
    case "dashboard":
      return <Dashboard client={client} />;
    case "diagnostics":
      return <Diagnostics client={client} />;
    case "repair":
      return <AutoRepair client={client} />;
    case "security":
      return <Security client={client} />;
    case "network":
      return <Network client={client} />;
    case "models":
      return <ModelManager client={client} />;
    case "reports":
      return <Reports client={client} />;
    case "settings":
      return <SettingsScreen client={client} settings={settings} onSettings={onSettings} />;
    case "activity":
      return <ActivityLog client={client} />;
  }
}

export function App({ connection }: { connection?: Connection | null }) {
  const conn = connection === undefined ? readConnection() : connection;
  const client: Client | null = useMemo(() => (conn ? createClient(conn) : null), [conn?.port, conn?.token]);
  const [page, setPage] = useState<Page>("assistant");
  const [settings, setSettings] = useState<Settings | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);

  useEffect(() => {
    if (client) {
      client
        .settings()
        .then(setSettings)
        .catch((e) => setLoadError(messageOf(e)));
    }
  }, [client]);

  useEffect(() => {
    if (settings) document.documentElement.dataset.theme = settings.theme;
  }, [settings]);

  if (!client) {
    return (
      <Notice
        title="Shakil is not connected to its service"
        text="Open Shakil from the desktop or Start Menu shortcut. This window cannot work on its own."
      />
    );
  }
  if (loadError) {
    return <Notice title="Cannot reach the Shakil service" text={loadError} />;
  }
  if (!settings) {
    return <Notice title="Starting Shakil" text="Connecting to the local service." />;
  }
  if (!settings.first_run_done) {
    return <Welcome client={client} onDone={setSettings} />;
  }

  return (
    <div className="layout">
      <aside className="sidebar">
        <div className="brand">Shakil</div>
        <nav>
          {NAV.map((n) => (
            <button key={n.id} className={n.id === page ? "nav active" : "nav"} onClick={() => setPage(n.id)}>
              {n.label}
            </button>
          ))}
        </nav>
        <div className="about">
          <small className="muted">Version {APP_VERSION}</small>
        </div>
      </aside>
      <main className="content">{screenFor(page, client, settings, setSettings)}</main>
    </div>
  );
}
