/** @vitest-environment jsdom */
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";

import type { Memory, MemoryVersion } from "../lib/types";
import MemoryTimeline from "./MemoryTimeline";

function memory(overrides: Partial<Memory> = {}): Memory {
  return {
    id: "memory-1",
    content: "Is learning Python for backend work",
    summary: null,
    memory_type: "goal",
    state: "active",
    importance_score: 0.8,
    confidence_score: 0.9,
    verification_status: "ai_extracted",
    tags: [],
    created_at: "2026-12-01T09:00:00Z",
    updated_at: "2026-12-01T09:00:00Z",
    ...overrides,
  };
}

function version(overrides: Partial<MemoryVersion> = {}): MemoryVersion {
  return {
    id: overrides.id ?? "v1",
    version: overrides.version ?? 1,
    content: overrides.content ?? "Is learning Python for backend work",
    change_reason: overrides.change_reason ?? "created",
    changed_by: overrides.changed_by ?? "system",
    source_message_id: null,
    source_conversation_id: null,
    related_memory_id: overrides.related_memory_id ?? null,
    created_at: overrides.created_at ?? "2026-12-01T09:00:00Z",
  };
}

function renderTimeline(props: Partial<Parameters<typeof MemoryTimeline>[0]> = {}) {
  return render(
    <MemoryTimeline
      memory={memory()}
      versions={[version()]}
      isLoading={false}
      isError={false}
      onClose={() => {}}
      {...props}
    />,
  );
}

afterEach(cleanup);

describe("MemoryTimeline", () => {
  it("renders each stored event with its type, version and actor", () => {
    renderTimeline({
      versions: [
        version({ id: "a", version: 1 }),
        version({
          id: "b",
          version: 2,
          change_reason: "user_edit",
          changed_by: "user",
          content: "Prefers concise written explanations",
        }),
      ],
    });

    const items = screen.getAllByRole("listitem");
    expect(items).toHaveLength(2);

    expect(within(items[0]).getByText("Memory created")).toBeTruthy();
    expect(within(items[0]).getByText(/v1 ·/)).toBeTruthy();
    expect(within(items[1]).getByText("Content edited")).toBeTruthy();
    expect(within(items[1]).getByText(/v2 ·/)).toBeTruthy();
    expect(within(items[1]).getByText(/user/)).toBeTruthy();
  });

  it("shows the current memory separately from the recorded snapshots", () => {
    renderTimeline({
      memory: memory({ content: "Prefers concise written explanations" }),
      versions: [
        version({ id: "a", version: 1, content: "Prefers practical examples" }),
        version({
          id: "b",
          version: 2,
          change_reason: "user_edit",
          content: "Prefers concise written explanations",
        }),
      ],
    });

    expect(screen.getByText(/Current memory:/)).toBeTruthy();
    expect(screen.getByText("Current version")).toBeTruthy();

    const [firstEvent, secondEvent] = screen.getAllByRole("listitem");
    // The older snapshot is shown as that event's content and again as the
    // previous value of the newer one, which is the point of the view.
    expect(within(firstEvent).getByText("Prefers practical examples")).toBeTruthy();
    expect(within(secondEvent).getByText(/Previous:/)).toBeTruthy();
    expect(within(secondEvent).getByText("Prefers practical examples")).toBeTruthy();
  });

  it("handles a memory with a single version", () => {
    renderTimeline();

    expect(screen.getAllByRole("listitem")).toHaveLength(1);
    expect(screen.getByText("Current version")).toBeTruthy();
    expect(screen.queryByText(/Previous:/)).toBeNull();
  });

  it("shows a loading state without claiming the history is empty", () => {
    renderTimeline({ versions: [], isLoading: true });

    expect(screen.getByText("Loading history...")).toBeTruthy();
    expect(screen.queryByText(/No history is recorded/)).toBeNull();
  });

  it("shows an error state and no events", () => {
    renderTimeline({ versions: [], isError: true });

    expect(screen.getByText(/could not be loaded/)).toBeTruthy();
    expect(screen.queryAllByRole("listitem")).toHaveLength(0);
  });

  it("shows an empty state when the endpoint returns no versions", () => {
    renderTimeline({ versions: [] });

    expect(screen.getByText("No history is recorded for this memory.")).toBeTruthy();
    expect(screen.queryAllByRole("listitem")).toHaveLength(0);
  });

  it("filters events and says so when a filter matches nothing", () => {
    renderTimeline({
      versions: [
        version({ id: "a", version: 1 }),
        version({ id: "b", version: 2, change_reason: "user_edit", content: "Prefers theory" }),
      ],
    });

    fireEvent.click(screen.getByRole("button", { name: "Conflicts" }));

    expect(screen.getByText("No events match this filter.")).toBeTruthy();
    expect(screen.queryAllByRole("listitem")).toHaveLength(0);

    fireEvent.click(screen.getByRole("button", { name: "Edited" }));
    expect(screen.getAllByRole("listitem")).toHaveLength(1);
    expect(screen.getByText("Content edited")).toBeTruthy();
  });

  it("offers no filter for access events, which the API cannot return", () => {
    renderTimeline();

    const group = screen.getByRole("group", { name: "Filter timeline events" });
    const labels = within(group)
      .getAllByRole("button")
      .map((button) => button.textContent);

    expect(labels).toEqual(["All events", "Created", "Edited", "Conflicts", "Superseded", "Duplicates"]);
    expect(labels).not.toContain("Accessed");
  });

  it("windows a large history and can reveal all of it", () => {
    const versions = Array.from({ length: 25 }, (_unused, index) =>
      version({ id: `v${index}`, version: index + 1 }),
    );
    renderTimeline({ versions });

    expect(screen.getAllByRole("listitem")).toHaveLength(20);
    fireEvent.click(screen.getByRole("button", { name: "Show all 25 events" }));
    expect(screen.getAllByRole("listitem")).toHaveLength(25);
  });

  it("reports the window state to assistive technology and collapses again", () => {
    const versions = Array.from({ length: 25 }, (_unused, index) =>
      version({ id: `v${index}`, version: index + 1 }),
    );
    renderTimeline({ versions });

    const collapsed = screen.getByRole("button", { name: "Show all 25 events" });
    expect(collapsed.getAttribute("aria-expanded")).toBe("false");
    expect(screen.getAllByRole("listitem")).toHaveLength(20);

    fireEvent.click(collapsed);

    const expanded = screen.getByRole("button", { name: "Show latest 20 events" });
    expect(expanded.getAttribute("aria-expanded")).toBe("true");
    expect(screen.getAllByRole("listitem")).toHaveLength(25);

    fireEvent.click(expanded);

    expect(
      screen.getByRole("button", { name: "Show all 25 events" }).getAttribute("aria-expanded"),
    ).toBe("false");
    expect(screen.getAllByRole("listitem")).toHaveLength(20);
  });

  it("points aria-controls at the event list it reveals", () => {
    const versions = Array.from({ length: 25 }, (_unused, index) =>
      version({ id: `v${index}`, version: index + 1 }),
    );
    renderTimeline({ versions });

    const button = screen.getByRole("button", { name: /show all/i });
    const controlled = document.getElementById(button.getAttribute("aria-controls") ?? "");

    expect(controlled).not.toBeNull();
    expect(controlled?.tagName).toBe("OL");
    expect(within(controlled as HTMLElement).getAllByRole("listitem")).toHaveLength(20);
  });

  it("offers no window control when the whole history is already shown", () => {
    renderTimeline({ versions: [version({ id: "a" }), version({ id: "b", version: 2 })] });

    expect(screen.queryByRole("button", { name: /show all|show latest/i })).toBeNull();
  });

  it("keeps two timelines on the same page independent", () => {
    const versions = Array.from({ length: 25 }, (_unused, index) =>
      version({ id: `v${index}`, version: index + 1 }),
    );
    render(
      <>
        <MemoryTimeline
          memory={memory({ id: "first" })}
          versions={versions}
          isLoading={false}
          isError={false}
          onClose={() => {}}
        />
        <MemoryTimeline
          memory={memory({ id: "second" })}
          versions={versions}
          isLoading={false}
          isError={false}
          onClose={() => {}}
        />
      </>,
    );

    const [first, second] = screen.getAllByRole("button", { name: "Show all 25 events" });
    expect(first.getAttribute("aria-controls")).not.toBe(second.getAttribute("aria-controls"));

    fireEvent.click(first);

    expect(
      screen.getByRole("button", { name: "Show latest 20 events" }).getAttribute("aria-expanded"),
    ).toBe("true");
    expect(
      screen.getByRole("button", { name: "Show all 25 events" }).getAttribute("aria-expanded"),
    ).toBe("false");
  });

  it("renders a long memory body without truncating it in the DOM", () => {
    const long = "x".repeat(4000);
    renderTimeline({ versions: [version({ content: long })] });

    expect(screen.getByText(long)).toBeTruthy();
  });

  it("survives missing optional fields", () => {
    renderTimeline({
      memory: memory({ last_accessed_at: null }),
      versions: [
        version({ id: "a", version: 1, related_memory_id: null, created_at: "" }),
      ],
    });

    expect(screen.getByText(/Timestamp unavailable/)).toBeTruthy();
    expect(screen.queryByText(/Related memory:/)).toBeNull();
    expect(screen.queryByText(/Last surfaced in an answer/)).toBeNull();
  });

  it("shows the related memory and the last access time when stored", () => {
    renderTimeline({
      memory: memory({ last_accessed_at: "2026-12-05T09:00:00Z" }),
      versions: [
        version({ id: "a", version: 1 }),
        version({ id: "b", version: 2, change_reason: "conflict_flagged", related_memory_id: "m-2" }),
      ],
    });

    expect(screen.getByText(/Last surfaced in an answer:/)).toBeTruthy();
    expect(screen.getByText(/Related memory: m-2/)).toBeTruthy();
  });

  it("is read-only: no control can edit a historical version", () => {
    const { container } = renderTimeline({
      versions: [
        version({ id: "a", version: 1, content: "Prefers practical examples" }),
        version({ id: "b", version: 2, change_reason: "user_edit", content: "Prefers theory" }),
      ],
    });

    // Filter buttons and Close are the only controls; nothing is editable.
    expect(container.querySelectorAll("input, textarea, select")).toHaveLength(0);
    const buttons = screen.getAllByRole("button").map((button) => button.textContent);
    expect(buttons).toContain("Close");
    expect(buttons).not.toContain("Save");
    expect(buttons).not.toContain("Edit");
  });

  it("calls onClose when the user closes the timeline", () => {
    const onClose = vi.fn();
    renderTimeline({ onClose });

    fireEvent.click(screen.getByRole("button", { name: "Close" }));

    expect(onClose).toHaveBeenCalledTimes(1);
  });
});
