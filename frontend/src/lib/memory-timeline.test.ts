import { describe, expect, it } from "vitest";

import type { MemoryVersion } from "./types";
import {
  EVENT_TITLES,
  MAX_VISIBLE_EVENTS,
  MISSING_TIMESTAMP,
  TIMELINE_FILTERS,
  buildTimeline,
  eventTypeFor,
  filterEvents,
  formatTimestamp,
  sortTimeline,
  type TimelineEvent,
} from "./memory-timeline";

function version(overrides: Partial<MemoryVersion> = {}): MemoryVersion {
  return {
    id: overrides.id ?? "version-1",
    version: overrides.version ?? 1,
    content: overrides.content ?? "Is learning Python for backend work",
    change_reason: overrides.change_reason ?? "created",
    changed_by: overrides.changed_by ?? "system",
    source_message_id: overrides.source_message_id ?? null,
    source_conversation_id: overrides.source_conversation_id ?? null,
    related_memory_id: overrides.related_memory_id ?? null,
    created_at: overrides.created_at ?? "2026-12-01T09:00:00Z",
  };
}

describe("event types", () => {
  it("maps every change reason the backend writes", () => {
    expect(eventTypeFor("created")).toBe("created");
    expect(eventTypeFor("user_edit")).toBe("edited");
    expect(eventTypeFor("duplicate_observed")).toBe("duplicate");
    expect(eventTypeFor("conflict_flagged")).toBe("conflict_flagged");
    expect(eventTypeFor("conflict_resolution_confirmed")).toBe("conflict_resolved");
    expect(eventTypeFor("conflict_kept_both")).toBe("kept_both");
    expect(eventTypeFor("conflict_superseded")).toBe("superseded");
  });

  it("keeps an unknown reason visible instead of dropping the event", () => {
    expect(eventTypeFor("some_future_reason")).toBe("other");
    const [event] = buildTimeline([version({ change_reason: "some_future_reason" })]);
    expect(event.type).toBe("other");
    expect(event.reason).toBe("some_future_reason");
    expect(event.title).toBe(EVENT_TITLES.other);
  });
});

describe("buildTimeline", () => {
  it("creates one event per stored version and nothing else", () => {
    const events = buildTimeline([
      version({ id: "a", version: 1 }),
      version({ id: "b", version: 2, change_reason: "user_edit", content: "Prefers theory" }),
    ]);

    expect(events).toHaveLength(2);
    expect(events.map((event) => event.id)).toEqual(["a", "b"]);
    expect(events.map((event) => event.title)).toEqual([
      "Memory created",
      "Content edited",
    ]);
  });

  it("marks the highest version as current and carries the previous snapshot", () => {
    const events = buildTimeline([
      version({ id: "a", version: 1, content: "Prefers practical examples" }),
      version({ id: "b", version: 2, change_reason: "user_edit", content: "Prefers theory" }),
    ]);

    expect(events[0].previousContent).toBeNull();
    expect(events[0].isCurrent).toBe(false);
    expect(events[1].previousContent).toBe("Prefers practical examples");
    expect(events[1].isCurrent).toBe(true);
  });

  it("orders chronologically even when the API returns rows out of order", () => {
    const events = buildTimeline([
      version({ id: "c", version: 3, created_at: "2026-12-03T09:00:00Z" }),
      version({ id: "a", version: 1, created_at: "2026-12-01T09:00:00Z" }),
      version({ id: "b", version: 2, created_at: "2026-12-02T09:00:00Z" }),
    ]);

    expect(events.map((event) => event.id)).toEqual(["a", "b", "c"]);
  });

  it("breaks timestamp ties by version and then id, deterministically", () => {
    const sameTime = "2026-12-01T09:00:00Z";
    const events = buildTimeline([
      version({ id: "zzz", version: 2, created_at: sameTime }),
      version({ id: "aaa", version: 1, created_at: sameTime }),
      version({ id: "mmm", version: 3, created_at: sameTime }),
    ]);

    expect(events.map((event) => event.version)).toEqual([1, 2, 3]);
    // Same version, different ids: id order decides, and it is stable.
    const tied = sortTimeline([
      { ...events[0], id: "b", version: 1 },
      { ...events[0], id: "a", version: 1 },
    ]);
    expect(tied.map((event) => event.id)).toEqual(["a", "b"]);
  });

  it("keeps events with a missing timestamp and sorts them last", () => {
    const events = buildTimeline([
      version({ id: "undated", version: 1, created_at: "" }),
      version({ id: "dated", version: 2, created_at: "2026-12-02T09:00:00Z" }),
    ]);

    expect(events.map((event) => event.id)).toEqual(["dated", "undated"]);
    expect(events[1].timestamp).toBeNull();
    expect(formatTimestamp(events[1].timestamp)).toBe(MISSING_TIMESTAMP);
  });

  it("returns an empty timeline for an empty history", () => {
    expect(buildTimeline([])).toEqual([]);
  });
});

describe("filters", () => {
  const events: TimelineEvent[] = buildTimeline([
    version({ id: "1", version: 1 }),
    version({ id: "2", version: 2, change_reason: "user_edit" }),
    version({ id: "3", version: 3, change_reason: "conflict_flagged", related_memory_id: "m2" }),
    version({ id: "4", version: 4, change_reason: "conflict_kept_both", related_memory_id: "m2" }),
    version({ id: "5", version: 5, change_reason: "conflict_superseded", related_memory_id: "m2" }),
    version({ id: "6", version: 6, change_reason: "duplicate_observed" }),
  ]);

  it("only offers filters the backend can populate", () => {
    expect(TIMELINE_FILTERS.map((option) => option.id)).toEqual([
      "all",
      "created",
      "edited",
      "conflict",
      "superseded",
      "duplicate",
    ]);
    // No access filter: no endpoint exposes per-access events.
    expect(TIMELINE_FILTERS.map((option) => option.id)).not.toContain("access");
  });

  it("filters by event category", () => {
    expect(filterEvents(events, "all")).toHaveLength(6);
    expect(filterEvents(events, "created").map((event) => event.id)).toEqual(["1"]);
    expect(filterEvents(events, "edited").map((event) => event.id)).toEqual(["2"]);
    expect(filterEvents(events, "conflict").map((event) => event.id)).toEqual(["3", "4"]);
    expect(filterEvents(events, "superseded").map((event) => event.id)).toEqual(["5"]);
    expect(filterEvents(events, "duplicate").map((event) => event.id)).toEqual(["6"]);
  });
});

describe("formatTimestamp", () => {
  it("converts to the requested timezone", () => {
    // 09:00 UTC is 14:30 in Asia/Kolkata and 09:00 in UTC, whatever the locale.
    expect(formatTimestamp("2026-12-01T09:00:00Z", "Asia/Kolkata", "en-GB")).toBe(
      "1 Dec 2026, 14:30",
    );
    expect(formatTimestamp("2026-12-01T09:00:00Z", "UTC", "en-GB")).toBe("1 Dec 2026, 09:00");
  });

  it("respects the locale it is given", () => {
    expect(formatTimestamp("2026-12-01T09:00:00Z", "Asia/Kolkata", "en-US")).toBe(
      "Dec 1, 2026, 2:30 PM",
    );
  });

  it("never invents a date for missing or unusable input", () => {
    expect(formatTimestamp(null)).toBe(MISSING_TIMESTAMP);
    expect(formatTimestamp(undefined)).toBe(MISSING_TIMESTAMP);
    expect(formatTimestamp("")).toBe(MISSING_TIMESTAMP);
    expect(formatTimestamp("not-a-date")).toBe(MISSING_TIMESTAMP);
  });

  it("falls back to the local timezone when the zone name is invalid", () => {
    expect(formatTimestamp("2026-12-01T09:00:00Z", "Not/AZone", "en-GB")).not.toBe(
      MISSING_TIMESTAMP,
    );
  });
});

describe("large histories", () => {
  it("keeps the window constant so the UI can paginate without inventing data", () => {
    expect(MAX_VISIBLE_EVENTS).toBeGreaterThan(0);
    const many = buildTimeline(
      Array.from({ length: 30 }, (_unused, index) =>
        version({ id: `v${index}`, version: index + 1 }),
      ),
    );
    expect(many).toHaveLength(30);
    expect(many.slice(-MAX_VISIBLE_EVENTS)).toHaveLength(MAX_VISIBLE_EVENTS);
  });
});
