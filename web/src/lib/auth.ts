/**
 * Session handling for the web app.
 *
 * Storage strategy:
 * - The access token (short-lived JWT) lives only in this module's memory. It is never
 *   written to localStorage or sessionStorage, so an injected script cannot lift it from
 *   storage after the page is closed.
 * - The refresh token is an httpOnly, SameSite=Strict cookie set by the API on
 *   /api/auth. Page scripts cannot read it. A reload restores the session by calling
 *   /api/auth/refresh, which rotates the cookie and returns a new access token.
 *
 * `authFetch` attaches the access token, and on a 401 refreshes once (single-flight, so
 * parallel requests share one refresh) and retries. If the refresh fails the session is
 * cleared and subscribers see the signed-out state.
 */

import { useSyncExternalStore } from "react";

export interface SessionUser {
  user_id: string;
  email: string;
  name: string | null;
  created_at: string;
}

interface TokenResponse {
  access_token: string;
  token_type: string;
  expires_in: number;
  user: SessionUser;
}

export type SessionState =
  | { status: "loading" }
  | { status: "signed_out"; reason?: string }
  | { status: "signed_in"; user: SessionUser };

const FETCH_HEADER = { "X-Requested-With": "fetch" } as const;

let accessToken: string | null = null;
let state: SessionState = { status: "loading" };
let refreshing: Promise<boolean> | null = null;
const listeners = new Set<() => void>();

function setState(next: SessionState) {
  state = next;
  listeners.forEach((listener) => listener());
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function useSession(): SessionState {
  return useSyncExternalStore(subscribe, () => state);
}

function applyTokens(body: TokenResponse) {
  accessToken = body.access_token;
  setState({ status: "signed_in", user: body.user });
}

export function signOutLocally(reason?: string) {
  accessToken = null;
  setState({ status: "signed_out", reason });
}

export class AuthRequestError extends Error {
  readonly status: number;
  readonly code?: string;

  constructor(message: string, status: number, code?: string) {
    super(message);
    this.name = "AuthRequestError";
    this.status = status;
    this.code = code;
  }
}

async function authPost(path: string, body?: unknown): Promise<TokenResponse> {
  const response = await fetch(path, {
    method: "POST",
    credentials: "same-origin",
    headers: {
      Accept: "application/json",
      ...FETCH_HEADER,
      ...(body === undefined ? {} : { "Content-Type": "application/json" }),
    },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const payload = (await response.json().catch(() => null)) as
    | TokenResponse
    | { detail?: unknown; code?: string }
    | null;
  if (!response.ok) {
    const detail =
      payload && "detail" in payload && typeof payload.detail === "string"
        ? payload.detail
        : response.status === 422
          ? "Check the email and password (at least 8 characters)."
          : `Request failed with status ${response.status}`;
    const code = payload && "code" in payload ? payload.code : undefined;
    throw new AuthRequestError(detail, response.status, code);
  }
  return payload as TokenResponse;
}

export async function login(email: string, password: string): Promise<void> {
  applyTokens(await authPost("/api/auth/login", { email, password }));
}

export async function register(email: string, password: string, name?: string): Promise<void> {
  applyTokens(await authPost("/api/auth/register", { email, password, name: name || null }));
}

/** Restore or renew the session from the refresh cookie. Single-flight. */
export function refreshSession(): Promise<boolean> {
  if (!refreshing) {
    refreshing = authPost("/api/auth/refresh")
      .then((body) => {
        applyTokens(body);
        return true;
      })
      .catch((error: unknown) => {
        const expired = error instanceof AuthRequestError && error.status === 401;
        signOutLocally(
          expired && state.status === "signed_in"
            ? "Your session expired. Please sign in again."
            : undefined,
        );
        return false;
      })
      .finally(() => {
        refreshing = null;
      });
  }
  return refreshing;
}

export async function logout(): Promise<void> {
  try {
    await fetch("/api/auth/logout", {
      method: "POST",
      credentials: "same-origin",
      headers: { ...FETCH_HEADER },
    });
  } finally {
    signOutLocally();
  }
}

function withAuth(init: RequestInit | undefined): RequestInit {
  const headers = new Headers(init?.headers);
  if (accessToken) headers.set("Authorization", `Bearer ${accessToken}`);
  return { ...init, headers, credentials: "same-origin" };
}

/** `fetch` with the access token; refreshes once on 401 and retries. */
export async function authFetch(input: string, init?: RequestInit): Promise<Response> {
  const response = await fetch(input, withAuth(init));
  if (response.status !== 401 || input.startsWith("/api/auth/")) {
    return response;
  }
  const renewed = await refreshSession();
  if (!renewed) {
    return response;
  }
  return fetch(input, withAuth(init));
}
