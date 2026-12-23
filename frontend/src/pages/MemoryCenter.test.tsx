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

// --------------------------------------------------------------------------- #
// Screen-reader announcements for search results
// --------------------------------------------------------------------------- #

function liveRegion(): HTMLElement {
  // The search region is the only one that declares its own aria-live; the
  // notice card and the selection count rely on role="status" alone.
  const region = document.querySelector<HTMLElement>('[role="status"][aria-live="polite"]');
  if (!region) throw new Error("search live region is missing");
  return region;
}

function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((settle) => {
    resolve = settle;
  });
  return { promise, resolve };
}

function searchResult(id: string, content: string): Memory {
  return memory({ id, content, verification_status: "ai_extracted", confidence_score: 0.9 });
}

describe("Memory Center search announcements", () => {
  it("exposes a polite, atomic live region that starts empty", async () => {
    renderPage();
    await screen.findByText("I live in Delhi");

    const region = liveRegion();
    expect(region.getAttribute("role")).toBe("status");
    expect(region.getAttribute("aria-live")).toBe("polite");
    expect(region.getAttribute("aria-atomic")).toBe("true");
    // Visually hidden but still in the accessibility tree.
    expect(region.className).toContain("sr-only");
    expect(region.textContent).toBe("");
  });

  it("announces how many memories a search found", async () => {
    post.mockResolvedValue([searchResult("r1", "Result one"), searchResult("r2", "Result two")]);
    renderPage();
    await screen.findByText("I live in Delhi");

    fireEvent.change(screen.getByRole("textbox", { name: "Search memories" }), {
      target: { value: "result" },
    });

    await waitFor(() => expect(liveRegion().textContent).toBe("2 memories found."));
  });

  it("uses the singular for one result", async () => {
    post.mockResolvedValue([searchResult("r1", "Only result")]);
    renderPage();
    await screen.findByText("I live in Delhi");

    fireEvent.change(screen.getByRole("textbox", { name: "Search memories" }), {
      target: { value: "only" },
    });

    await waitFor(() => expect(liveRegion().textContent).toBe("1 memory found."));
  });

  it("announces an empty result set and keeps the empty-state UI", async () => {
    post.mockResolvedValue([]);
    renderPage();
    await screen.findByText("I live in Delhi");

    fireEvent.change(screen.getByRole("textbox", { name: "Search memories" }), {
      target: { value: "nothing" },
    });

    await waitFor(() => expect(liveRegion().textContent).toBe("No memories found."));
    // Announced, and the visible empty state is still rendered outside the region.
    const shown = screen.getAllByText("No memories found.");
    expect(shown.some((node) => !liveRegion().contains(node))).toBe(true);
  });

  it("announces a failed search instead of claiming there are no matches", async () => {
    post.mockRejectedValue(new Error("search failed"));
    renderPage();
    await screen.findByText("I live in Delhi");

    fireEvent.change(screen.getByRole("textbox", { name: "Search memories" }), {
      target: { value: "broken" },
    });

    await waitFor(() => expect(liveRegion().textContent).toBe("Unable to load memories."));
  });

  it("does not announce while a search is still running", async () => {
    const pending = deferred<Memory[]>();
    post.mockReturnValue(pending.promise);
    renderPage();
    await screen.findByText("I live in Delhi");

    fireEvent.change(screen.getByRole("textbox", { name: "Search memories" }), {
      target: { value: "slow" },
    });

    expect(liveRegion().textContent).toBe("");
  });

  it("never announces a slow response that a newer search superseded", async () => {
    const slow = deferred<Memory[]>();
    const fast = deferred<Memory[]>();
    post.mockImplementation((_path: string, body?: unknown) => {
      const query = (body as { query?: string } | undefined)?.query;
      return query === "be" ? slow.promise : fast.promise;
    });
    renderPage();
    await screen.findByText("I live in Delhi");
    const input = screen.getByRole("textbox", { name: "Search memories" });

    fireEvent.change(input, { target: { value: "be" } });
    fireEvent.change(input, { target: { value: "beng" } });

    fast.resolve([searchResult("r1", "Newer one"), searchResult("r2", "Newer two")]);
    await waitFor(() => expect(liveRegion().textContent).toBe("2 memories found."));

    slow.resolve([
      searchResult("r3", "Older one"),
      searchResult("r4", "Older two"),
      searchResult("r5", "Older three"),
    ]);
    await waitFor(() => expect(input).toHaveProperty("value", "beng"));

    expect(liveRegion().textContent).toBe("2 memories found.");
  });

  it("clears the announcement when the search is emptied", async () => {
    post.mockResolvedValue([searchResult("r1", "Result one")]);
    renderPage();
    await screen.findByText("I live in Delhi");
    const input = screen.getByRole("textbox", { name: "Search memories" });

    fireEvent.change(input, { target: { value: "result" } });
    await waitFor(() => expect(liveRegion().textContent).toBe("1 memory found."));

    fireEvent.change(input, { target: { value: "" } });

    expect(liveRegion().textContent).toBe("");
  });

  it("leaves focus on the search input when results arrive", async () => {
    post.mockResolvedValue([searchResult("r1", "Result one")]);
    renderPage();
    await screen.findByText("I live in Delhi");
    const input = screen.getByRole("textbox", { name: "Search memories" });

    input.focus();
    fireEvent.change(input, { target: { value: "result" } });
    await waitFor(() => expect(liveRegion().textContent).toBe("1 memory found."));

    expect(document.activeElement).toBe(input);
  });

  it("disables selection while searching, so the two status regions cannot compete", async () => {
    post.mockResolvedValue([searchResult("r1", "Result one")]);
    renderPage();
    await screen.findByText("I live in Delhi");

    fireEvent.change(screen.getByRole("textbox", { name: "Search memories" }), {
      target: { value: "result" },
    });

    await waitFor(() => expect(liveRegion().textContent).toBe("1 memory found."));
    for (const checkbox of screen.getAllByRole("checkbox")) {
      expect(checkbox).toHaveProperty("disabled", true);
    }
  });
});

describe("Memory Center search error state", () => {
  const VISIBLE_ERROR = "Unable to load memories. Please try again.";

  function searchInput(): HTMLElement {
    return screen.getByRole("textbox", { name: "Search memories" });
  }

  it("shows a visible error instead of claiming there are no matches", async () => {
    post.mockRejectedValue(new Error("500 internal: database exploded"));
    renderPage();
    await screen.findByText("I live in Delhi");

    fireEvent.change(searchInput(), { target: { value: "broken" } });

    await waitFor(() => expect(screen.getByText(VISIBLE_ERROR)).toBeTruthy());
    expect(screen.queryByText("No memories found.")).toBeNull();
    // Announced and shown agree.
    expect(liveRegion().textContent).toBe("Unable to load memories.");
  });

  it("does not leak the underlying exception to the user", async () => {
    post.mockRejectedValue(new Error("500 internal: database exploded"));
    renderPage();
    await screen.findByText("I live in Delhi");

    fireEvent.change(searchInput(), { target: { value: "broken" } });
    await waitFor(() => expect(screen.getByText(VISIBLE_ERROR)).toBeTruthy());

    expect(screen.queryByText(/database exploded/i)).toBeNull();
    expect(screen.queryByText(/500 internal/i)).toBeNull();
  });

  it("keeps the input usable and focused so the search can be retried", async () => {
    post.mockRejectedValue(new Error("nope"));
    renderPage();
    await screen.findByText("I live in Delhi");
    const input = searchInput();

    input.focus();
    fireEvent.change(input, { target: { value: "broken" } });
    await waitFor(() => expect(screen.getByText(VISIBLE_ERROR)).toBeTruthy());

    expect(document.activeElement).toBe(input);
    expect(input).toHaveProperty("value", "broken");
    expect(input).toHaveProperty("disabled", false);
  });

  it("hides the previous results while the search is in an error state", async () => {
    post.mockResolvedValueOnce([searchResult("r1", "Previously found")]);
    renderPage();
    await screen.findByText("I live in Delhi");
    const input = searchInput();

    fireEvent.change(input, { target: { value: "first" } });
    await waitFor(() => expect(screen.getByText("Previously found")).toBeTruthy());

    post.mockRejectedValueOnce(new Error("nope"));
    fireEvent.change(input, { target: { value: "second" } });

    await waitFor(() => expect(screen.getByText(VISIBLE_ERROR)).toBeTruthy());
    expect(screen.queryByText("Previously found")).toBeNull();
  });

  it("recovers when a later search succeeds", async () => {
    post.mockRejectedValueOnce(new Error("nope"));
    renderPage();
    await screen.findByText("I live in Delhi");
    const input = searchInput();

    fireEvent.change(input, { target: { value: "broken" } });
    await waitFor(() => expect(screen.getByText(VISIBLE_ERROR)).toBeTruthy());

    post.mockResolvedValueOnce([searchResult("r1", "Recovered result")]);
    fireEvent.change(input, { target: { value: "works" } });

    await waitFor(() => expect(screen.getByText("Recovered result")).toBeTruthy());
    expect(screen.queryByText(VISIBLE_ERROR)).toBeNull();
    expect(liveRegion().textContent).toBe("1 memory found.");
  });

  it("keeps a successful empty search distinct from a failure", async () => {
    post.mockResolvedValue([]);
    renderPage();
    await screen.findByText("I live in Delhi");

    fireEvent.change(searchInput(), { target: { value: "nothing" } });

    await waitFor(() => expect(liveRegion().textContent).toBe("No memories found."));
    expect(screen.queryByText(VISIBLE_ERROR)).toBeNull();
    const shown = screen.getAllByText("No memories found.");
    expect(shown.some((node) => !liveRegion().contains(node))).toBe(true);
  });

  it("clears the error when the query is emptied", async () => {
    post.mockRejectedValue(new Error("nope"));
    renderPage();
    await screen.findByText("I live in Delhi");
    const input = searchInput();

    fireEvent.change(input, { target: { value: "broken" } });
    await waitFor(() => expect(screen.getByText(VISIBLE_ERROR)).toBeTruthy());

    fireEvent.change(input, { target: { value: "" } });

    expect(screen.queryByText(VISIBLE_ERROR)).toBeNull();
    expect(liveRegion().textContent).toBe("");
  });
});
