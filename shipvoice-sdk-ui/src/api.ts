import type { HostApi } from "./host.js";

export class HostApiError extends Error {
  override name = "HostApiError";
  constructor(
    message: string,
    readonly status: number,
  ) {
    super(message);
  }
}

/** True for a path that stays under the integration's own routes. */
export function isOwnPath(path: string): boolean {
  return path.startsWith("/") && !path.startsWith("//") && !path.split(/[/?#]/).includes("..");
}

/**
 * The HostApi the console gives a page: every call goes under `base`, the integration's
 * own routes, and a path that would leave them is refused before any request is sent.
 */
export function scopedApi(
  base: string,
  fetchImpl: typeof fetch = (i, init) => globalThis.fetch(i, init),
): HostApi {
  const root = base.replace(/\/+$/, "");
  async function call<T>(method: string, path: string, body?: unknown): Promise<T> {
    if (!isOwnPath(path)) {
      throw new HostApiError(`'${path}' is outside this integration's routes.`, 0);
    }
    const init: RequestInit = {
      method,
      credentials: "include",
      headers: { accept: "application/json" },
    };
    if (body !== undefined) {
      init.body = JSON.stringify(body);
      init.headers = { ...init.headers, "content-type": "application/json" };
    }
    const response = await fetchImpl(`${root}${path}`, init);
    const text = await response.text();
    const data: unknown = text ? JSON.parse(text) : null;
    if (!response.ok) {
      const detail = (data as { detail?: unknown } | null)?.detail;
      throw new HostApiError(
        typeof detail === "string" ? detail : `${method} ${path} failed`,
        response.status,
      );
    }
    return data as T;
  }
  return {
    get: (path) => call("GET", path),
    post: (path, body) => call("POST", path, body),
    patch: (path, body) => call("PATCH", path, body),
    put: (path, body) => call("PUT", path, body),
    delete: (path) => call("DELETE", path),
  };
}
