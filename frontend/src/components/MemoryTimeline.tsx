import { useId, useMemo, useState } from "react";

import type { Memory, MemoryVersion } from "../lib/types";
import {
  MAX_VISIBLE_EVENTS,
  TIMELINE_FILTERS,
  buildTimeline,
  filterEvents,
  formatTimestamp,
  type TimelineEvent,
  type TimelineFilter,
} from "../lib/memory-timeline";

interface Props {
  memory: Memory;
  versions: MemoryVersion[];
  isLoading: boolean;
  isError: boolean;
  onClose: () => void;
}

const TYPE_STYLES: Record<TimelineEvent["type"], string> = {
  created: "bg-ink-100 text-ink-700",
  edited: "bg-blue-50 text-blue-700",
  duplicate: "bg-amber-50 text-amber-700",
  conflict_flagged: "bg-red-50 text-red-700",
  conflict_resolved: "bg-emerald-50 text-emerald-700",
  kept_both: "bg-emerald-50 text-emerald-700",
  superseded: "bg-ink-100 text-ink-500",
  other: "bg-ink-100 text-ink-700",
};

/**
 * A memory's recorded history, oldest first.
 *
 * Read-only by construction: it renders stored versions and offers no control
 * that could change one. Filters only cover event types the API can return.
 */
export default function MemoryTimeline({ memory, versions, isLoading, isError, onClose }: Props) {
  const [filter, setFilter] = useState<TimelineFilter>("all");
  const [expanded, setExpanded] = useState(false);
  const eventListId = useId();

  const events = useMemo(() => buildTimeline(versions), [versions]);
  const visible = useMemo(() => filterEvents(events, filter), [events, filter]);
  const shown = expanded ? visible : visible.slice(-MAX_VISIBLE_EVENTS);

  return (
    <section className="card space-y-3" aria-label="Memory timeline">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="font-semibold">Memory timeline</h2>
          <p className="text-xs text-ink-500">
            Recorded history for this memory, oldest first. Earlier versions are read-only.
          </p>
        </div>
        <button className="btn-ghost" onClick={onClose}>
          Close
        </button>
      </div>

      <p className="rounded-lg bg-ink-50 px-3 py-2 text-sm">
        <span className="font-medium">Current memory:</span> {memory.content}
      </p>

      {memory.last_accessed_at ? (
        <p className="text-xs text-ink-500">
          Last surfaced in an answer: {formatTimestamp(memory.last_accessed_at)}
        </p>
      ) : null}

      <div className="flex flex-wrap gap-2" role="group" aria-label="Filter timeline events">
        {TIMELINE_FILTERS.map((option) => (
          <button
            key={option.id}
            className={filter === option.id ? "btn-primary" : "btn-ghost"}
            aria-pressed={filter === option.id}
            onClick={() => setFilter(option.id)}
          >
            {option.label}
          </button>
        ))}
      </div>

      {isLoading && <p className="text-sm text-ink-500">Loading history...</p>}
      {!isLoading && isError && (
        <p className="text-sm text-red-600">
          This memory's history could not be loaded. Refresh and try again.
        </p>
      )}
      {!isLoading && !isError && events.length === 0 && (
        <p className="text-sm text-ink-500">No history is recorded for this memory.</p>
      )}
      {!isLoading && !isError && events.length > 0 && visible.length === 0 && (
        <p className="text-sm text-ink-500">No events match this filter.</p>
      )}

      {visible.length > MAX_VISIBLE_EVENTS && (
        <button
          className="btn-ghost"
          // The button stays mounted so the state it reports stays reachable:
          // a control that vanished after expanding could never announce "expanded".
          aria-expanded={expanded}
          aria-controls={eventListId}
          onClick={() => setExpanded((current) => !current)}
        >
          {expanded ? `Show latest ${MAX_VISIBLE_EVENTS} events` : `Show all ${visible.length} events`}
        </button>
      )}

      <ol id={eventListId} className="space-y-3">
        {shown.map((event) => (
          <li key={event.id} className="border-t border-ink-100 pt-3">
            <div className="flex flex-wrap items-center gap-2 text-sm">
              <span className={`rounded-full px-2 py-0.5 text-xs ${TYPE_STYLES[event.type]}`}>
                {event.title}
              </span>
              <span className="text-xs text-ink-500">
                v{event.version} · {formatTimestamp(event.timestamp)} · {event.actor}
              </span>
              {event.isCurrent && (
                <span className="rounded-full bg-ink-100 px-2 py-0.5 text-xs">Current version</span>
              )}
            </div>

            <p className="mt-2 whitespace-pre-wrap break-words text-sm">{event.content}</p>

            {event.previousContent !== null && event.previousContent !== event.content && (
              <p className="mt-1 text-xs text-ink-500">
                <span className="font-medium">Previous:</span>{" "}
                <span className="line-through">{event.previousContent}</span>
              </p>
            )}

            {event.relatedMemoryId && (
              <p className="mt-1 text-xs text-ink-500">Related memory: {event.relatedMemoryId}</p>
            )}
            {event.type === "other" && (
              <p className="mt-1 text-xs text-ink-500">Recorded change: {event.reason}</p>
            )}
          </li>
        ))}
      </ol>
    </section>
  );
}
