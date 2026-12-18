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

  it("refreshes an expired access token once and retries", async () => {
    tokenStore.set("old");
    const fn = vi.fn(async (url: string, init?: RequestInit) => {
      if (url.endsWith("/auth/refresh")) {
        return new Response(JSON.stringify({ access_token: "new", expires_in: 900 }), { status: 200 });
      }
      const auth = new Headers(init?.headers).get("Authorization");
      return auth === "Bearer new"
        ? new Response(JSON.stringify([{ id: 1 }]), { status: 200 })
        : new Response(JSON.stringify({ detail: "expired" }), { status: 401 });
    });
    vi.stubGlobal("fetch", fn);
    await expect(request("/agents")).resolves.toEqual([{ id: 1 }]);
    expect(tokenStore.get()).toBe("new");
    expect(fn).toHaveBeenCalledTimes(3);
  });

  it("shares one refresh between concurrent requests", async () => {
    tokenStore.set("old");
    let refreshes = 0;
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string, init?: RequestInit) => {
        if (url.endsWith("/auth/refresh")) {
          refreshes += 1;
          return new Response(JSON.stringify({ access_token: "new" }), { status: 200 });
        }
        const ok = new Headers(init?.headers).get("Authorization") === "Bearer new";
        return new Response(JSON.stringify({}), { status: ok ? 200 : 401 });
      }),
    );
    await Promise.all([request("/a"), request("/b"), request("/c")]);
    expect(refreshes).toBe(1);
  });

  it("clears the token and signals logout when refresh fails", async () => {
    tokenStore.set("expired");
    mockFetch(401, { detail: "Invalid token" });
    const onLogout = vi.fn();
    window.addEventListener("traceforge:logout", onLogout);
    const err = await request("/agents").catch((e) => e);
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
