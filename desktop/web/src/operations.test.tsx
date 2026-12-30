import { describe, expect, it } from "vitest";
import { renderToString } from "react-dom/server";
import { canRunRepair } from "./operations";
import { Diagnostics, AutoRepair, Security, Network, Reports } from "./operations";
import { createClient } from "./api";
import { NAV, APP_VERSION } from "./App";

const client = createClient({ port: 51234, token: "tok-abcdefghijklmnopqrstuvwxyz" });

describe("repair approval gate", () => {
  it("needs both a plan and the exact word APPROVE", () => {
    expect(canRunRepair(null, "APPROVE")).toBe(false);
    expect(canRunRepair("abc123", "")).toBe(false);
    expect(canRunRepair("abc123", "approve")).toBe(false);
    expect(canRunRepair("abc123", "APPROVE ")).toBe(false);
    expect(canRunRepair("abc123", "APPROVE")).toBe(true);
  });
});

describe("operations screens render their starting state", () => {
  it("diagnostics offers a scan and explains that it changes nothing", () => {
    const html = renderToString(<Diagnostics client={client} />);
    expect(html).toContain("System Diagnostics");
    expect(html).toContain("changes nothing");
  });

  it("auto repair starts without any approval button", () => {
    const html = renderToString(<AutoRepair client={client} />);
    expect(html).toContain("Scan and build repair plan");
    expect(html).not.toContain("Run approved repairs");
    expect(html).not.toContain("Type APPROVE");
  });

  it("security and network say they only report", () => {
    expect(renderToString(<Security client={client} />)).toContain("never changes them");
    expect(renderToString(<Network client={client} />)).toContain("1.1.1.1");
  });

  it("reports explain they come from the latest scan", () => {
    expect(renderToString(<Reports client={client} />)).toContain("Run a scan in System Diagnostics first");
  });
});

describe("navigation", () => {
  it("lists all ten screens exactly once", () => {
    expect(NAV.length).toBe(10);
    expect(new Set(NAV.map((n) => n.id)).size).toBe(10);
    expect(NAV.map((n) => n.label)).toEqual([
      "AI Assistant", "PC Health", "System Diagnostics", "Auto Repair", "Security Center",
      "Network Center", "Model Manager", "Reports", "Settings", "Activity Log",
    ]);
  });

  it("shows a version number", () => {
    expect(APP_VERSION).toMatch(/^\d+\.\d+\.\d+$/);
  });
});
