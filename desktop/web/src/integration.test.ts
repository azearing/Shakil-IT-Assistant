// @vitest-environment node
// Integration test: starts the real Python sidecar (shakil_api.py) and calls it through the TypeScript client.
// Set SHAKIL_API_ROOT to the project root that contains shakil_api.py (defaults to ../../ from desktop/web).
import { ChildProcessWithoutNullStreams, spawn } from "node:child_process";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { createInterface } from "node:readline";
import { afterAll, beforeAll, describe, expect, it } from "vitest";
import { ApiError, createClient } from "./api";

const root = process.env.SHAKIL_API_ROOT ?? resolve(process.cwd(), "../..");
const python = process.env.SHAKIL_PYTHON ?? "python3";
let child: ChildProcessWithoutNullStreams;
let dataDir: string;
let conn: { port: number; token: string };

beforeAll(async () => {
  dataDir = mkdtempSync(join(tmpdir(), "shakil-it-"));
  child = spawn(python, [join(root, "shakil_api.py")], {
    cwd: root,
    env: { ...process.env, SHAKIL_DATA_DIR: dataDir, PYTHONIOENCODING: "utf-8" },
  });
  const first = await new Promise<string>((ok, fail) => {
    const rl = createInterface({ input: child.stdout });
    rl.once("line", ok);
    child.once("exit", (code) => fail(new Error(`sidecar exited early (${code})`)));
    setTimeout(() => fail(new Error("sidecar did not start in time")), 20000);
  });
  conn = JSON.parse(first);
}, 30000);

afterAll(() => {
  child?.kill();
  if (dataDir) rmSync(dataDir, { recursive: true, force: true });
});

describe("sidecar integration", () => {
  it("answers health without a token and reports its version", async () => {
    const r = await createClient(conn).health();
    expect(r.status).toBe("ok");
    expect(r.version).toBe("0.7.0");
  });

  it("rejects requests with a wrong token", async () => {
    const bad = createClient({ port: conn.port, token: "wrong" });
    const err = await bad.models().catch((e) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect(err.status).toBe(401);
  });

  it("stores settings and reads them back", async () => {
    const client = createClient(conn);
    expect((await client.settings()).first_run_done).toBe(false);
    const saved = await client.saveSettings({ first_run_done: true, theme: "light" });
    expect(saved.theme).toBe("light");
    expect((await client.settings()).first_run_done).toBe(true);
  });

  it("rejects an insecure provider address with a readable message", async () => {
    const client = createClient(conn);
    const err = await client
      .addModel({ name: "bad-provider", base_url: "http://example.com/v1", model: "m", tier: "free", priority: 5 })
      .catch((e) => e);
    expect(err.status).toBe(422);
    expect(err.message).toContain("https");
  });

  it("adds, lists and deletes a provider", async () => {
    const client = createClient(conn);
    await client.addModel({ name: "test-provider", base_url: "https://api.example.com/v1", model: "example-model", tier: "free", priority: 10 });
    const listed = await client.models();
    expect(listed.map((m) => m.name)).toContain("test-provider");
    expect(listed.find((m) => m.name === "test-provider")?.key_saved).toBe(false);
    await client.deleteModel("test-provider");
    expect((await client.models()).map((m) => m.name)).not.toContain("test-provider");
  });

  it("returns a hardware report for every component, even when PowerShell is unavailable", async () => {
    const hw = await createClient(conn).hardware();
    for (const id of ["os", "cpu", "ram", "gpu", "disks", "volumes"]) {
      expect(hw[id]).toBeDefined();
      expect(typeof hw[id].status).toBe("string");
    }
  });

  it("serves the activity log as a list", async () => {
    const rows = await createClient(conn).activity(10);
    expect(Array.isArray(rows)).toBe(true);
  });
});
