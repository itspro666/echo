/** @vitest-environment jsdom */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";

import type { Memory } from "../lib/types";
import { api, fetchVersionHistories } from "../lib/api";
import MemoryCenter from "./MemoryCenter";

vi.mock("../lib/api", async () => {
  const actual = await vi.importActual<typeof import("../lib/api")>("../lib/api");
  return {
    ...actual,
    api: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), delete: vi.fn() },
    fetchVersionHistories: vi.fn(),
  };
});

const get = vi.mocked(api.get);
const post = vi.mocked(api.post);
const del = vi.mocked(api.delete);
const batch = vi.mocked(fetchVersionHistories);

function memory(overrides: Partial<Memory> = {}): Memory {
  return {
    id: overrides.id ?? "a",
    content: overrides.content ?? "I live in Bengaluru",
    summary: null,
    memory_type: "personal_fact",
    state: "active",
    importance_score: 0.8,
    confidence_score: 0.2,
    verification_status: "disputed",
    tags: [],
    created_at: "2026-12-01T09:00:00Z",
    updated_at: "2026-12-01T09:00:00Z",
    ...overrides,
  };
}

const CURRENT = memory({ id: "a", content: "I live in Bengaluru" });
const RELATED = memory({ id: "b", content: "I live in Delhi" });

function renderPage() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>
      <MemoryCenter />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  get.mockReset();
  post.mockReset();
  del.mockReset();
  batch.mockReset();

  get.mockImplementation(async (path: string) => {
    if (path.includes("verification_status=disputed")) return [CURRENT, RELATED];
    if (path.includes("/versions")) return [];
    return [];
  });
  batch.mockResolvedValue({
    a: [
      {
        id: "v1",
        version: 1,
        content: "I live in Bengaluru",
        change_reason: "conflict_flagged",
        changed_by: "user",
        source_message_id: null,
        source_conversation_id: null,
        related_memory_id: "b",
        created_at: "2026-12-01T09:00:00Z",
      },
    ],
    b: [
      {
        id: "v2",
        version: 1,
        content: "I live in Delhi",
        change_reason: "conflict_flagged",
        changed_by: "user",
        source_message_id: null,
        source_conversation_id: null,
        related_memory_id: "a",
        created_at: "2026-12-01T09:00:00Z",
      },
    ],
  });
});

afterEach(cleanup);

describe("MemoryCenter conflict review", () => {
  it("requests every disputed memory's history in one batch call", async () => {
    renderPage();

    await screen.findByText("I live in Delhi");

    expect(batch).toHaveBeenCalledTimes(1);
    expect(batch).toHaveBeenCalledWith(["a", "b"]);
  });

  it("never asks for a history one memory at a time", async () => {
    renderPage();

    await screen.findByText("I live in Delhi");

    const perMemoryRequests = get.mock.calls
      .map(([path]) => String(path))
      .filter((path) => path.includes("/versions"));
    expect(perMemoryRequests).toEqual([]);
  });

  it("associates each returned history with its own memory", async () => {
    renderPage();

    // Two cards, each showing the other as the related record.
    const relatedLabels = await screen.findAllByText(/Related memory:/);
    expect(relatedLabels).toHaveLength(2);
    expect(screen.getAllByText(/I live in Delhi/).length).toBeGreaterThan(0);
    expect(screen.getAllByText(/I live in Bengaluru/).length).toBeGreaterThan(0);
  });

  it("does not repeat the batch request when the page re-renders", async () => {
    renderPage();
    await screen.findByText("I live in Delhi");

    // Opening a source history re-renders the page and fetches one memory's
    // history, but must not re-trigger the batch.
    fireEvent.click(screen.getAllByRole("button", { name: "Source history" })[0]);

    await waitFor(() => expect(get).toHaveBeenCalledWith(expect.stringContaining("/versions")));
    expect(batch).toHaveBeenCalledTimes(1);
  });

  it("shows no conflicts section content when nothing is disputed", async () => {
    get.mockImplementation(async () => []);

    renderPage();

    expect(await screen.findByText("No unresolved conflicts.")).toBeTruthy();
    expect(batch).not.toHaveBeenCalled();
  });

  it("keeps the single-memory history panel working", async () => {
    renderPage();
    await screen.findByText("I live in Delhi");

    fireEvent.click(screen.getAllByRole("button", { name: "Source history" })[0]);

    await waitFor(() =>
      expect(get).toHaveBeenCalledWith(expect.stringMatching(/^\/memories\/[ab]\/versions$/)),
    );
  });

  it("still resolves a conflict through the existing action", async () => {
    post.mockResolvedValue({ memory: CURRENT, related_memory: RELATED });
    renderPage();
    // Wait for the batch to land: the resolve buttons only exist once each card
    // knows which record it was flagged against.
    await screen.findAllByText(/Related memory:/);

    fireEvent.click(screen.getAllByRole("button", { name: "Keep both" })[0]);

    await waitFor(() =>
      expect(post).toHaveBeenCalledWith("/memories/a/resolve-conflict", {
        related_memory_id: "b",
        resolution: "keep_both",
      }),
    );
  });

  it("survives a failed batch request without breaking the page", async () => {
    batch.mockRejectedValue(new Error("batch failed"));
    renderPage();

    // The cards still render; they simply cannot show a linked memory.
    expect((await screen.findAllByText(/not available in this list/)).length).toBeGreaterThan(0);
  });
});

describe("Memory Center filters", () => {
  it("exposes an accessible name for the search input", async () => {
    renderPage();
    await screen.findByText("I live in Delhi");

    const search = screen.getByRole("textbox", { name: "Search memories" });
    expect(search).toHaveProperty("placeholder", "Search memories");
  });

  it("exposes an accessible name for the type filter", async () => {
    renderPage();
    await screen.findByText("I live in Delhi");

    const filter = screen.getByRole("combobox", { name: "Filter memories by type" });
    expect(filter).toHaveProperty("value", "");
    // The options are unchanged, so the control still describes what it filters.
    expect(screen.getByRole("option", { name: "All types" })).toBeTruthy();
    expect(screen.getByRole("option", { name: "personal fact" })).toBeTruthy();
  });

  it("still searches after two characters", async () => {
    post.mockResolvedValue([]);
    renderPage();
    await screen.findByText("I live in Delhi");

    fireEvent.change(screen.getByRole("textbox", { name: "Search memories" }), {
      target: { value: "beng" },
    });

    await waitFor(() =>
      expect(post).toHaveBeenCalledWith("/memories/search", { query: "beng", limit: 10 }),
    );
  });

  it("still re-queries the listing when the type filter changes", async () => {
    renderPage();
    await screen.findByText("I live in Delhi");

    fireEvent.change(screen.getByRole("combobox", { name: "Filter memories by type" }), {
      target: { value: "preference" },
    });

    await waitFor(() =>
      expect(get).toHaveBeenCalledWith(expect.stringContaining("memory_type=preference")),
    );
  });
});
