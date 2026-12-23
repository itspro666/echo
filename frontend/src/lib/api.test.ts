/** @vitest-environment jsdom */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError, fetchVersionHistories, tokens } from "./api";

const BASE = "/api/v1";

function jsonResponse(status: number, body: unknown): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    statusText: String(status),
    json: async () => body,
  } as unknown as Response;
}

describe("fetchVersionHistories", () => {
  const fetchMock = vi.fn();

  beforeEach(() => {
    localStorage.clear();
    fetchMock.mockReset();
    vi.stubGlobal("fetch", fetchMock);
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("asks for every id in one request, comma separated", async () => {
    tokens.set("access-1", "refresh-1");
    fetchMock.mockResolvedValue(jsonResponse(200, { versions: { a: [{ id: "v1" }], b: [] } }));

    await fetchVersionHistories(["a", "b"]);

    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(fetchMock.mock.calls[0][0]).toBe(`${BASE}/memories/versions?ids=a%2Cb`);
  });

  it("sends the bearer token", async () => {
    tokens.set("access-1", "refresh-1");
    fetchMock.mockResolvedValue(jsonResponse(200, { versions: {} }));

    await fetchVersionHistories(["a"]);

    expect((fetchMock.mock.calls[0][1].headers as Headers).get("Authorization")).toBe(
      "Bearer access-1",
    );
  });

  it("returns the mapping and keeps an empty history as an empty array", async () => {
    fetchMock.mockResolvedValue(jsonResponse(200, { versions: { a: [], b: [{ id: "v1" }] } }));

    const histories = await fetchVersionHistories(["a", "b"]);

    expect(histories).toEqual({ a: [], b: [{ id: "v1" }] });
  });

  it("does not call the API for an empty id list", async () => {
    await expect(fetchVersionHistories([])).resolves.toEqual({});
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("surfaces a failure instead of returning an empty mapping", async () => {
    fetchMock.mockResolvedValue(
      jsonResponse(400, { error: { code: "bad_request", message: "memory ids must be UUIDs" } }),
    );

    await expect(fetchVersionHistories(["nope"])).rejects.toBeInstanceOf(ApiError);
  });
});
