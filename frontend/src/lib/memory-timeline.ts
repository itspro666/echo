import type { MemoryVersion } from "./types";

/**
 * Event types ECHO can actually establish from stored data.
 *
 * Every value here maps to a `memory_versions.change_reason` the backend writes.
 * Access events are deliberately absent: `memory_access_logs` is written by
 * retrieval but no endpoint exposes it, so the timeline shows `last_accessed_at`
 * as a single fact rather than inventing per-access events.
 */
export type TimelineEventType =
  | "created"
  | "edited"
  | "duplicate"
  | "conflict_flagged"
  | "conflict_resolved"
  | "kept_both"
  | "superseded"
  | "other";

const REASON_TO_TYPE: Record<string, TimelineEventType> = {
  created: "created",
  user_edit: "edited",
  duplicate_observed: "duplicate",
  conflict_flagged: "conflict_flagged",
  conflict_resolution_confirmed: "conflict_resolved",
  conflict_kept_both: "kept_both",
  conflict_superseded: "superseded",
};

export const EVENT_TITLES: Record<TimelineEventType, string> = {
  created: "Memory created",
  edited: "Content edited",
  duplicate: "Duplicate observed",
  conflict_flagged: "Conflict flagged",
  conflict_resolved: "Conflict resolved",
  kept_both: "Kept both statements",
  superseded: "Superseded",
  other: "Other change",
};

export type TimelineFilter =
  | "all"
  | "created"
  | "edited"
  | "conflict"
  | "superseded"
  | "duplicate";

/** Only filters whose events the backend can return. */
export const TIMELINE_FILTERS: { id: TimelineFilter; label: string }[] = [
  { id: "all", label: "All events" },
  { id: "created", label: "Created" },
  { id: "edited", label: "Edited" },
  { id: "conflict", label: "Conflicts" },
  { id: "superseded", label: "Superseded" },
  { id: "duplicate", label: "Duplicates" },
];

const FILTER_TYPES: Record<Exclude<TimelineFilter, "all">, TimelineEventType[]> = {
  created: ["created"],
  edited: ["edited"],
  conflict: ["conflict_flagged", "conflict_resolved", "kept_both"],
  superseded: ["superseded"],
  duplicate: ["duplicate"],
};

export const MAX_VISIBLE_EVENTS = 20;
export const MISSING_TIMESTAMP = "Timestamp unavailable";

export interface TimelineEvent {
  id: string;
  type: TimelineEventType;
  title: string;
  /** The stored `change_reason`, shown verbatim so nothing is hidden. */
  reason: string;
  version: number;
  /** Raw ISO string, or null when the record has no usable timestamp. */
  timestamp: string | null;
  actor: string;
  content: string;
  /** Content of the preceding version, when there is one. */
  previousContent: string | null;
  relatedMemoryId: string | null;
  isCurrent: boolean;
}

export function eventTypeFor(reason: string): TimelineEventType {
  return REASON_TO_TYPE[reason] ?? "other";
}

function timestampValue(value: string | null | undefined): number | null {
  if (!value) return null;
  const parsed = Date.parse(value);
  return Number.isNaN(parsed) ? null : parsed;
}

/**
 * Turn stored versions into timeline events.
 *
 * Nothing is synthesised: an event exists only because a version row exists. A
 * missing or unparseable timestamp leaves `timestamp` null rather than guessing
 * a date, and such events sort last.
 */
export function buildTimeline(versions: MemoryVersion[]): TimelineEvent[] {
  const byVersion = [...versions].sort((left, right) => left.version - right.version);

  const events = byVersion.map((version, index) => {
    const type = eventTypeFor(version.change_reason);
    return {
      id: version.id,
      type,
      title: EVENT_TITLES[type],
      reason: version.change_reason,
      version: version.version,
      timestamp: timestampValue(version.created_at) === null ? null : version.created_at,
      actor: version.changed_by,
      content: version.content,
      previousContent: index > 0 ? byVersion[index - 1].content : null,
      relatedMemoryId: version.related_memory_id ?? null,
      isCurrent: index === byVersion.length - 1,
    } satisfies TimelineEvent;
  });

  return sortTimeline(events);
}

/**
 * Chronological, with a deterministic tie-break: equal or missing timestamps
 * fall back to version number and then id, so the order never depends on the
 * order the API happened to return rows in.
 */
export function sortTimeline(events: TimelineEvent[]): TimelineEvent[] {
  return [...events].sort((left, right) => {
    const leftTime = timestampValue(left.timestamp);
    const rightTime = timestampValue(right.timestamp);
    if (leftTime !== null && rightTime !== null && leftTime !== rightTime) {
      return leftTime - rightTime;
    }
    if (leftTime === null && rightTime !== null) return 1;
    if (leftTime !== null && rightTime === null) return -1;
    if (left.version !== right.version) return left.version - right.version;
    return left.id.localeCompare(right.id);
  });
}

export function filterEvents(events: TimelineEvent[], filter: TimelineFilter): TimelineEvent[] {
  if (filter === "all") return events;
  const allowed = FILTER_TYPES[filter];
  return events.filter((event) => allowed.includes(event.type));
}

/**
 * Format a stored timestamp for display.
 *
 * Defaults to the viewer's locale and timezone, which is what the UI wants.
 * Both are overridable so the output can be asserted in a test rather than
 * depending on the machine that runs it.
 */
export function formatTimestamp(
  value: string | null | undefined,
  timeZone?: string,
  locale?: string,
): string {
  if (timestampValue(value) === null) return MISSING_TIMESTAMP;
  const options: Intl.DateTimeFormatOptions = { dateStyle: "medium", timeStyle: "short" };
  try {
    return new Intl.DateTimeFormat(locale, { ...options, timeZone }).format(
      new Date(value as string),
    );
  } catch {
    // An unknown timezone must not break the page: fall back to the local one.
    return new Intl.DateTimeFormat(locale, options).format(new Date(value as string));
  }
}
