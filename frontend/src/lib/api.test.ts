import { ReadableStream } from "node:stream/web";
import { TextEncoder } from "node:util";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError, api, streamChat, tokens } from "./api";

const BASE = "/api/v1";

function jsonResponse(status: number, body: unknown): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    statusText: String(status),
    json: async () => body,
  } as unknown as Response;
}

function sseResponse(frames: string[]): Response {
  const encoder = new TextEncoder();
  const body = new ReadableStream<Uint8Array>({
    start(controller) {
      for (const frame of frames) controller.enqueue(encoder.encode(frame));
      controller.close();
    },
  });
  return { ok: true, status: 200, body } as unknown as Response;
}

function frame(payload: Record<string, unknown>): string {
  return `data: ${JSON.stringify(payload)}\n\n`;
}

describe("token storage", () => {
  it("stores, reads and clears both tokens", () => {
    tokens.set("access-1", "refresh-1");
    expect(tokens.access).toBe("access-1");
    expect(tokens.refresh).toBe("refresh-1");

    tokens.clear();
    expect(tokens.access).toBeNull();
    expect(tokens.refresh).toBeNull();
  });
});

describe("api client", () => {
  const fetchMock = vi.fn();

  beforeEach(() => {
    localStorage.clear();
    fetchMock.mockReset();
    vi.stubGlobal("fetch", fetchMock);
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("sends the bearer token and returns the parsed body", async () => {
    tokens.set("access-1", "refresh-1");
    fetchMock.mockResolvedValue(jsonResponse(200, { id: "u1" }));

    await expect(api.get<{ id: string }>("/auth/me")).resolves.toEqual({ id: "u1" });

    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe(`${BASE}/auth/me`);
    expect((init.headers as Headers).get("Authorization")).toBe("Bearer access-1");
  });

  it("returns undefined for 204 instead of parsing an empty body", async () => {
    fetchMock.mockResolvedValue({
      ok: true,
      status: 204,
      statusText: "No Content",
      json: async () => {
        throw new Error("204 has no body");
      },
    } as unknown as Response);

    await expect(api.delete<void>("/memories/1")).resolves.toBeUndefined();
  });

  it("surfaces the API error envelope as ApiError", async () => {
    fetchMock.mockResolvedValue(
      jsonResponse(404, { error: { code: "not_found", message: "memory not found" } }),
    );

    const error = await api.get("/memories/missing").catch((err: unknown) => err);

    expect(error).toBeInstanceOf(ApiError);
    expect(error).toMatchObject({ status: 404, code: "not_found", message: "memory not found" });
  });

  it("refreshes once on 401 and retries with the new access token", async () => {
    tokens.set("expired", "refresh-1");
    fetchMock
      .mockResolvedValueOnce(jsonResponse(401, { error: { code: "expired" } }))
      .mockResolvedValueOnce(
        jsonResponse(200, { access_token: "fresh", refresh_token: "refresh-2" }),
      )
      .mockResolvedValueOnce(jsonResponse(200, { id: "u1" }));

    await expect(api.get<{ id: string }>("/auth/me")).resolves.toEqual({ id: "u1" });

    expect(fetchMock).toHaveBeenCalledTimes(3);
    expect(fetchMock.mock.calls[1][0]).toBe(`${BASE}/auth/refresh`);
    expect((fetchMock.mock.calls[2][1].headers as Headers).get("Authorization")).toBe(
      "Bearer fresh",
    );
    expect(tokens.access).toBe("fresh");
    expect(tokens.refresh).toBe("refresh-2");
  });

  it("does not loop when the retry also returns 401", async () => {
    tokens.set("expired", "refresh-1");
    fetchMock
      .mockResolvedValueOnce(jsonResponse(401, { error: { code: "expired" } }))
      .mockResolvedValueOnce(
        jsonResponse(200, { access_token: "fresh", refresh_token: "refresh-2" }),
      )
      .mockResolvedValueOnce(jsonResponse(401, { error: { code: "expired" } }));

    await expect(api.get("/auth/me")).rejects.toBeInstanceOf(ApiError);
    expect(fetchMock).toHaveBeenCalledTimes(3);
  });

  it("clears the tokens when the refresh itself fails", async () => {
    tokens.set("expired", "refresh-1");
    fetchMock
      .mockResolvedValueOnce(jsonResponse(401, { error: { code: "expired" } }))
      .mockResolvedValueOnce(jsonResponse(401, { error: { code: "invalid_refresh" } }));

    await expect(api.get("/auth/me")).rejects.toBeInstanceOf(ApiError);
    expect(tokens.access).toBeNull();
    expect(tokens.refresh).toBeNull();
  });

  it("does not attempt a refresh without a refresh token", async () => {
    fetchMock.mockResolvedValue(jsonResponse(401, { error: { code: "missing_token" } }));

    await expect(api.get("/auth/me")).rejects.toBeInstanceOf(ApiError);
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });
});

describe("streamChat", () => {
  const fetchMock = vi.fn();

  beforeEach(() => {
    fetchMock.mockReset();
    vi.stubGlobal("fetch", fetchMock);
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("passes deltas through and reports the finished message id", async () => {
    tokens.set("access-1", "refresh-1");
    fetchMock.mockResolvedValue(
      sseResponse([
        frame({ type: "start", conversation_id: "c1" }),
        frame({ type: "delta", text: "Hel" }),
        frame({ type: "delta", text: "lo" }),
        frame({ type: "done", message_id: "m1" }),
      ]),
    );

    const deltas: string[] = [];
    let finished: string | null = null;

    await streamChat("hi", "c1", (text) => deltas.push(text), (id) => (finished = id));

    expect(deltas).toEqual(["Hel", "lo"]);
    expect(finished).toBe("m1");
  });

  it("throws when the server sends an error event", async () => {
    fetchMock.mockResolvedValue(
      sseResponse([frame({ type: "error", message: "the AI provider stream failed" })]),
    );

    await expect(streamChat("hi", null, () => {}, () => {})).rejects.toMatchObject({
      code: "stream_error",
      message: "the AI provider stream failed",
    });
  });

  it("throws when the stream cannot be opened", async () => {
    fetchMock.mockResolvedValue({
      ok: false,
      status: 401,
      body: null,
    } as unknown as Response);

    await expect(streamChat("hi", null, () => {}, () => {})).rejects.toMatchObject({
      status: 401,
      code: "stream_failed",
    });
  });
});
