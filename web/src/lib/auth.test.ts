import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

type AuthModule = typeof import("./auth");

const USER = { user_id: "u1", email: "a@example.com", name: null, created_at: "2026-01-01" };

function json(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function tokens(access: string): Response {
  return json(200, { access_token: access, token_type: "bearer", expires_in: 1800, user: USER });
}

async function freshModule(): Promise<AuthModule> {
  vi.resetModules(); // the session lives in module state
  return import("./auth");
}

/** Records every write, so a test can prove no token is ever persisted. */
function recordingStorage(): Storage & { writes: string[] } {
  const data = new Map<string, string>();
  const writes: string[] = [];
  return {
    writes,
    get length() {
      return data.size;
    },
    clear: () => data.clear(),
    getItem: (key) => data.get(key) ?? null,
    key: (index) => [...data.keys()][index] ?? null,
    removeItem: (key) => void data.delete(key),
    setItem: (key, value) => {
      writes.push(`${key}=${value}`);
      data.set(key, value);
    },
  };
}

describe("session handling", () => {
  let fetchMock: ReturnType<typeof vi.fn>;
  let local: ReturnType<typeof recordingStorage>;
  let session: ReturnType<typeof recordingStorage>;

  beforeEach(() => {
    fetchMock = vi.fn();
    local = recordingStorage();
    session = recordingStorage();
    vi.stubGlobal("fetch", fetchMock);
    vi.stubGlobal("localStorage", local);
    vi.stubGlobal("sessionStorage", session);
  });
  afterEach(() => vi.unstubAllGlobals());

  it("sends the access token and keeps it out of web storage", async () => {
    const auth = await freshModule();
    fetchMock.mockResolvedValueOnce(tokens("access-1"));
    await auth.login("a@example.com", "pw-123456");

    fetchMock.mockResolvedValueOnce(json(200, []));
    await auth.authFetch("/api/resumes");
    const headers = new Headers(fetchMock.mock.calls[1][1].headers);
    expect(headers.get("Authorization")).toBe("Bearer access-1");
    expect([...local.writes, ...session.writes].join("\n")).not.toContain("access-1");
    expect(document.cookie).not.toContain("access-1");
  });

  it("renews once on 401 and retries with the new token", async () => {
    const auth = await freshModule();
    fetchMock.mockResolvedValueOnce(tokens("old"));
    await auth.login("a@example.com", "pw-123456");

    fetchMock
      .mockResolvedValueOnce(json(401, { detail: "expired" }))
      .mockResolvedValueOnce(tokens("new"))
      .mockResolvedValueOnce(json(200, { ok: true }));
    const response = await auth.authFetch("/api/progress");

    expect(response.status).toBe(200);
    const [refreshUrl, refreshInit] = fetchMock.mock.calls[2];
    expect(refreshUrl).toBe("/api/auth/refresh");
    expect(new Headers(refreshInit.headers).get("X-Requested-With")).toBe("fetch");
    expect(new Headers(fetchMock.mock.calls[3][1].headers).get("Authorization")).toBe(
      "Bearer new",
    );
  });

  it("shares one refresh between parallel 401s", async () => {
    const auth = await freshModule();
    fetchMock.mockResolvedValueOnce(tokens("old"));
    await auth.login("a@example.com", "pw-123456");

    fetchMock.mockImplementation(async (url: string, init?: RequestInit) => {
      if (url === "/api/auth/refresh") return tokens("new");
      const header = new Headers(init?.headers).get("Authorization");
      return header === "Bearer new" ? json(200, {}) : json(401, {});
    });
    await Promise.all([auth.authFetch("/api/a"), auth.authFetch("/api/b"), auth.authFetch("/api/c")]);
    const refreshes = fetchMock.mock.calls.filter(([url]) => url === "/api/auth/refresh");
    expect(refreshes).toHaveLength(1);
  });

  it("signs out with a message when the session cannot be renewed", async () => {
    const auth = await freshModule();
    fetchMock.mockResolvedValueOnce(tokens("old"));
    await auth.login("a@example.com", "pw-123456");

    fetchMock
      .mockResolvedValueOnce(json(401, {}))
      .mockResolvedValueOnce(json(401, { detail: "Session expired" }));
    const response = await auth.authFetch("/api/resumes");

    expect(response.status).toBe(401);
    let state: unknown;
    const { renderHook } = await import("@testing-library/react");
    renderHook(() => {
      state = auth.useSession();
    });
    expect(state).toEqual({
      status: "signed_out",
      reason: "Your session expired. Please sign in again.",
    });
  });

  it("logout revokes the cookie server-side and clears the session", async () => {
    const auth = await freshModule();
    fetchMock.mockResolvedValueOnce(tokens("t"));
    await auth.login("a@example.com", "pw-123456");
    fetchMock.mockResolvedValueOnce(new Response(null, { status: 204 }));
    await auth.logout();
    expect(fetchMock.mock.calls[1][0]).toBe("/api/auth/logout");
    fetchMock.mockResolvedValueOnce(json(401, {})).mockResolvedValueOnce(json(401, {}));
    await auth.authFetch("/api/resumes");
    expect(new Headers(fetchMock.mock.calls[2][1].headers).get("Authorization")).toBeNull();
  });
});
