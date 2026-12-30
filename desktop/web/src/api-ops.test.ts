import { describe, expect, it, vi } from "vitest";
import { ApiError, createClient } from "./api";

const conn = { port: 51234, token: "tok-abcdefghijklmnopqrstuvwxyz" };
const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

describe("repair and report client methods", () => {
  it("approve sends the typed confirmation to the plan's own id", async () => {
    const fetchFn = vi.fn(async () => json(200, { run_id: "r1", steps: [] }));
    await createClient(conn, fetchFn).approve("abc123", "APPROVE");
    const [url, init] = fetchFn.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("http://127.0.0.1:51234/repair/abc123/approve");
    expect(init.method).toBe("POST");
    expect(JSON.parse(init.body as string)).toEqual({ confirm: "APPROVE" });
  });

  it("surfaces the administrator refusal as a readable error", async () => {
    const client = createClient(conn, async () => json(403, { detail: "Administrator rights are required." }));
    const err = await client.approve("abc123", "APPROVE").catch((e) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect(err.status).toBe(403);
    expect(err.message).toContain("Administrator");
  });

  it("reads report text without trying to parse it as JSON", async () => {
    const fetchFn = vi.fn(async () => new Response("SHAKIL SYSTEM REPORT", { status: 200 }));
    const text = await createClient(conn, fetchFn).reportText("shakil-report-20261230-101500.txt");
    expect(text).toBe("SHAKIL SYSTEM REPORT");
  });

  it("scan and plan are POST requests with no body", async () => {
    const fetchFn = vi.fn(async () => json(200, { findings: [], plan_id: null, text: "" }));
    await createClient(conn, fetchFn).scan();
    const [, init] = fetchFn.mock.calls[0] as unknown as [string, RequestInit];
    expect(init.method).toBe("POST");
    expect(init.body).toBeUndefined();
  });
});
