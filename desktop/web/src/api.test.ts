import { describe, expect, it, vi } from "vitest";
import { ApiError, createClient, errorMessage } from "./api";

const conn = { port: 51234, token: "tok-abcdefghijklmnopqrstuvwxyz" };

function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

describe("api client", () => {
  it("sends the per-launch token and parses JSON", async () => {
    const fetchFn = vi.fn(async () => jsonResponse(200, [{ name: "p1" }]));
    const client = createClient(conn, fetchFn);
    const models = await client.models();
    expect(models).toEqual([{ name: "p1" }]);
    const [url, init] = fetchFn.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("http://127.0.0.1:51234/models");
    expect((init.headers as Record<string, string>)["X-Shakil-Token"]).toBe(conn.token);
  });

  it("only talks to loopback", async () => {
    const fetchFn = vi.fn(async () => jsonResponse(200, {}));
    await createClient(conn, fetchFn).settings();
    const [url] = fetchFn.mock.calls[0] as unknown as [string];
    expect(url.startsWith("http://127.0.0.1:")).toBe(true);
  });

  it("turns a string error detail into the message", async () => {
    const client = createClient(conn, async () => jsonResponse(409, { detail: "Run a scan first." }));
    const err = await client.hardware().catch((e) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect(err.status).toBe(409);
    expect(err.message).toBe("Run a scan first.");
  });

  it("turns validation errors into readable text", async () => {
    const detail = [{ msg: "base_url must use https (or localhost for a local model)" }];
    const client = createClient(conn, async () => jsonResponse(422, { detail }));
    const err = await client.addModel({ name: "x", base_url: "http://a", model: "m", tier: "free", priority: 1 }).catch((e) => e);
    expect(err.message).toContain("base_url must use https");
  });

  it("reports an unreachable service without exposing the token", async () => {
    const client = createClient(conn, async () => {
      throw new TypeError("fetch failed");
    });
    const err = await client.health().catch((e) => e);
    expect(err.status).toBe(0);
    expect(err.message).toContain("Cannot reach the Shakil service");
    expect(err.message).not.toContain(conn.token);
  });

  it("never echoes an API key in an error message", async () => {
    const key = "test-only-fake-key-0001";
    const client = createClient(conn, async () => jsonResponse(503, { detail: "Secure key storage is unavailable." }));
    const err = await client.saveKey("groq-free", key).catch((e) => e);
    expect(err.message).not.toContain(key);
  });

  it("falls back to a generic message when there is no detail", () => {
    expect(errorMessage(undefined, 500)).toBe("Request failed (500)");
  });
});
