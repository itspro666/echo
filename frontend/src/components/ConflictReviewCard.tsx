import type { Memory, MemoryVersion } from "../lib/types";
import { getRelatedMemoryId } from "../lib/memory-conflicts";

interface Props {
  memory: Memory;
  disputed: Memory[];
  /** This memory's history, from the batch request the page makes. */
  versions: MemoryVersion[];
  versionsLoading: boolean;
  onHistory: () => void;
  onResolve: (relatedId: string, resolution: "keep_both" | "supersede_related") => void;
  pending: boolean;
}

/**
 * One disputed memory and the record it was flagged against.
 *
 * The history arrives as a prop: the page fetches every disputed memory's
 * history in a single batch request, so this card must never issue its own.
 */
export default function ConflictReviewCard({
  memory,
  disputed,
  versions,
  versionsLoading,
  onHistory,
  onResolve,
  pending,
}: Props) {
  const relatedId = getRelatedMemoryId(versions);
  const related = disputed.find((item) => item.id === relatedId);

  return (
    <article className="card space-y-3">
      <div className="flex items-start justify-between gap-3">
        <div>
          <p className="text-sm">{memory.content}</p>
          <p className="mt-1 text-xs text-ink-500">{memory.memory_type} · disputed</p>
          {versionsLoading && (
            <p className="mt-1 text-xs text-ink-500">Finding the linked memory...</p>
          )}
          {related && (
            <p className="mt-2 text-sm">
              <span className="font-medium">Related memory:</span> {related.content}
            </p>
          )}
          {!versionsLoading && !related && (
            <p className="mt-1 text-xs text-red-600">
              The linked memory is not available in this list. No resolution action is offered.
            </p>
          )}
        </div>
        <button className="btn-ghost" onClick={onHistory}>
          Source history
        </button>
      </div>
      {related && (
        <div className="flex flex-wrap gap-2">
          <button className="btn-ghost" disabled={pending} onClick={() => onResolve(related.id, "keep_both")}>
            Keep both
          </button>
          <button
            className="btn-ghost"
            disabled={pending}
            onClick={() => onResolve(related.id, "supersede_related")}
          >
            Keep this; supersede related
          </button>
        </div>
      )}
    </article>
  );
}
