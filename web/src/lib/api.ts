export type ProviderCheck = "ok" | "configured" | "not_configured" | "error";

export interface HealthResponse {
  status: string;
  service: string;
  version: string;
  environment: string;
}

export interface ReadyResponse {
  status: string;
  ready: boolean;
  checks: {
    mongodb: ProviderCheck;
    chroma: ProviderCheck;
    gemini: ProviderCheck;
  };
  version: string;
}

async function getJson<T>(path: string): Promise<T> {
  const response = await fetch(path, {
    headers: { Accept: "application/json" },
  });

  const body = (await response.json().catch(() => null)) as T | null;
  if (!body) {
    throw new Error(`Request failed with status ${response.status}`);
  }
  return body;
}

export function getHealth() {
  return getJson<HealthResponse>("/api/health");
}

export function getReady() {
  return getJson<ReadyResponse>("/api/ready?deep=true");
}
