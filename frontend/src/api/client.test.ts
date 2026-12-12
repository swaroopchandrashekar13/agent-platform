import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError, request, tokenStore } from "./client";

function mockFetch(status: number, body: unknown) {
  const fn = vi.fn(async () =>
    new Response(body === undefined ? null : JSON.stringify(body), {
      status,
      headers: { "Content-Type": "application/json" },
    }),
  );
  vi.stubGlobal("fetch", fn);
  return fn;
}

afterEach(() => vi.unstubAllGlobals());

describe("request", () => {
  it("sends the bearer token when signed in", async () => {
    tokenStore.set("abc");
    const fetchMock = mockFetch(200, { ok: true });
    await request("/agents");
    const [, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect(new Headers(init.headers).get("Authorization")).toBe("Bearer abc");
  });

  it("turns FastAPI validation errors into a readable message", async () => {
    mockFetch(422, { detail: [{ loc: ["body", "name"], msg: "Field required" }] });
    await expect(request("/agents")).rejects.toThrow("name: Field required");
  });

  it("clears the token and signals logout on 401", async () => {
    tokenStore.set("expired");
    mockFetch(401, { detail: "Invalid token" });
    const onLogout = vi.fn();
    window.addEventListener("traceforge:logout", onLogout);
    const err = await request("/auth/me").catch((e) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect((err as ApiError).status).toBe(401);
    expect(tokenStore.get()).toBeNull();
    expect(onLogout).toHaveBeenCalledOnce();
    window.removeEventListener("traceforge:logout", onLogout);
  });

  it("returns undefined for 204 responses", async () => {
    mockFetch(204, undefined);
    await expect(request("/agents/1", { method: "DELETE" })).resolves.toBeUndefined();
  });
});
