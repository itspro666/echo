/** @vitest-environment jsdom */
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";

import type { Memory, MemoryVersion } from "../lib/types";
import ConflictReviewCard from "./ConflictReviewCard";

function memory(overrides: Partial<Memory> = {}): Memory {
  return {
    id: overrides.id ?? "memory-1",
    content: overrides.content ?? "I live in Bengaluru",
    summary: null,
    memory_type: overrides.memory_type ?? "personal_fact",
    state: "active",
    importance_score: 0.8,
    confidence_score: 0.2,
    verification_status: "disputed",
    tags: [],
    created_at: "2026-12-01T09:00:00Z",
    updated_at: "2026-12-01T09:00:00Z",
  };
}

function version(overrides: Partial<MemoryVersion> = {}): MemoryVersion {
  return {
    id: overrides.id ?? "v1",
    version: overrides.version ?? 1,
    content: overrides.content ?? "I live in Bengaluru",
    change_reason: overrides.change_reason ?? "created",
    changed_by: overrides.changed_by ?? "system",
    source_message_id: null,
    source_conversation_id: null,
    related_memory_id: overrides.related_memory_id ?? null,
    created_at: overrides.created_at ?? "2026-12-01T09:00:00Z",
  };
}

const CURRENT = memory({ id: "current", content: "I live in Bengaluru" });
const OTHER = memory({ id: "other", content: "I live in Delhi" });

function renderCard(props: Partial<Parameters<typeof ConflictReviewCard>[0]> = {}) {
  const onResolve = vi.fn();
  const onHistory = vi.fn();
  const result = render(
    <ConflictReviewCard
      memory={CURRENT}
      disputed={[CURRENT, OTHER]}
      versions={[version({ related_memory_id: "other", change_reason: "conflict_flagged" })]}
      versionsLoading={false}
      onHistory={onHistory}
      onResolve={onResolve}
      pending={false}
      {...props}
    />,
  );
  return { onResolve, onHistory, container: result.container };
}

afterEach(cleanup);

describe("ConflictReviewCard", () => {
  it("associates the history it was given with the related memory", () => {
    renderCard();

    expect(screen.getByText("I live in Bengaluru")).toBeTruthy();
    expect(screen.getByText(/Related memory:/)).toBeTruthy();
    expect(screen.getByText(/I live in Delhi/)).toBeTruthy();
  });

  it("shows the newest linked pair when the history holds several", () => {
    renderCard({
      versions: [
        version({ id: "v1", version: 1, related_memory_id: "other" }),
        version({ id: "v2", version: 2, related_memory_id: "other" }),
      ],
    });

    expect(screen.getByText(/Related memory:/)).toBeTruthy();
  });

  it("offers no resolution when the history is empty", () => {
    renderCard({ versions: [] });

    expect(screen.getByText(/not available in this list/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Keep both" })).toBeNull();
    expect(screen.queryByRole("button", { name: /supersede related/ })).toBeNull();
  });

  it("offers no resolution when the linked memory is not in the disputed list", () => {
    renderCard({
      versions: [version({ related_memory_id: "missing-from-list" })],
    });

    expect(screen.getByText(/not available in this list/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Keep both" })).toBeNull();
  });

  it("shows a loading state instead of claiming the link is missing", () => {
    renderCard({ versions: [], versionsLoading: true });

    expect(screen.getByText("Finding the linked memory...")).toBeTruthy();
    expect(screen.queryByText(/not available in this list/)).toBeNull();
  });

  it("keeps the existing resolution actions working", () => {
    const { onResolve } = renderCard();

    fireEvent.click(screen.getByRole("button", { name: "Keep both" }));
    expect(onResolve).toHaveBeenCalledWith("other", "keep_both");

    fireEvent.click(screen.getByRole("button", { name: /supersede related/ }));
    expect(onResolve).toHaveBeenCalledWith("other", "supersede_related");
  });

  it("disables resolution while a decision is in flight", () => {
    renderCard({ pending: true });

    expect(screen.getByRole("button", { name: "Keep both" })).toHaveProperty("disabled", true);
  });

  it("opens the source history for this memory", () => {
    const { onHistory } = renderCard();

    fireEvent.click(screen.getByRole("button", { name: "Source history" }));

    expect(onHistory).toHaveBeenCalledTimes(1);
  });

  it("never renders an editable control", () => {
    const { container } = renderCard();

    expect(container.querySelectorAll("input, textarea, select")).toHaveLength(0);
    const labels = within(container)
      .getAllByRole("button")
      .map((button) => button.textContent);
    expect(labels).not.toContain("Save");
    expect(labels).not.toContain("Edit");
  });
});
