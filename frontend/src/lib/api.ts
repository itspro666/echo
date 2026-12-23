import type { MemoryVersion } from "./types";

const BASE_URL = import.meta.env.VITE_API_BASE_URL ?? "/api/v1";
const ACCESS_KEY = "echo.access";
const REFRESH_KEY = "echo.refresh";

export class ApiError extends Error {
  status: number;
  code: string;

  constructor(status: number, code: string, message: string) {
    super(message);
    this.status = status;
    this.code = code;
  }
}

export const tokens = {
  get access() {
    return localStorage.getItem(ACCESS_KEY);
  },
  get refresh() {
    return localStorage.getItem(REFRESH_KEY);
  },
  set(access: string, refresh: string) {
    localStorage.setItem(ACCESS_KEY, access);
    localStorage.setItem(REFRESH_KEY, refresh);
  },
  clear() {
    localStorage.removeItem(ACCESS_KEY);
    localStorage.removeItem(REFRESH_KEY);
  },
};

async function request<T>(path: string, init: RequestInit = {}, retry = true): Promise<T> {
  const headers = new Headers(init.headers);
  headers.set("Content-Type", "application/json");
  const access = tokens.access;
  if (access) headers.set("Authorization", `Bearer ${access}`);

  const response = await fetch(`${BASE_URL}${path}`, { ...init, headers });

  if (response.status === 401 && retry && tokens.refresh) {
    const refreshed = await fetch(`${BASE_URL}/auth/refresh`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ refresh_token: tokens.refresh }),
    });
    if (refreshed.ok) {
      const pair = await refreshed.json();
      tokens.set(pair.access_token, pair.refresh_token);
      return request<T>(path, init, false);
    }
    tokens.clear();
  }

  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    const error = body?.error ?? {};
    throw new ApiError(response.status, error.code ?? "request_failed", error.message ?? response.statusText);
  }

  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

export const api = {
  get: <T>(path: string) => request<T>(path),
  post: <T>(path: string, body?: unknown) =>
    request<T>(path, { method: "POST", body: body === undefined ? undefined : JSON.stringify(body) }),
  patch: <T>(path: string, body: unknown) =>
    request<T>(path, { method: "PATCH", body: JSON.stringify(body) }),
  delete: <T>(path: string) => request<T>(path, { method: "DELETE" }),
};

/**
 * Version histories for several memories in one request.
 *
 * The response only contains memories the caller owns; a missing key means the
 * memory is not theirs or does not exist, and the two are deliberately
 * indistinguishable. An empty id list short-circuits without a request.
 */
export async function fetchVersionHistories(
  memoryIds: string[],
): Promise<Record<string, MemoryVersion[]>> {
  if (memoryIds.length === 0) return {};
  const response = await request<{ versions: Record<string, MemoryVersion[]> }>(
    `/memories/versions?ids=${encodeURIComponent(memoryIds.join(","))}`,
  );
  return response.versions;
}

export async function streamChat(
  message: string,
  conversationId: string | null,
  onDelta: (text: string) => void,
  onDone: (messageId: string) => void,
): Promise<void> {
  const response = await fetch(`${BASE_URL}/chat/stream`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Authorization: `Bearer ${tokens.access ?? ""}`,
    },
    body: JSON.stringify({ message, conversation_id: conversationId }),
  });

  if (!response.ok || !response.body) {
    throw new ApiError(response.status, "stream_failed", "the stream could not be opened");
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const frames = buffer.split("\n\n");
    buffer = frames.pop() ?? "";
    for (const frame of frames) {
      const line = frame.trim();
      if (!line.startsWith("data:")) continue;
      const payload = JSON.parse(line.slice(5).trim());
      if (payload.type === "delta") onDelta(payload.text);
      if (payload.type === "done") onDone(payload.message_id);
      if (payload.type === "error") throw new ApiError(502, "stream_error", payload.message);
    }
  }
}
