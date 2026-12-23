import { useMemo, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, fetchVersionHistories } from "../lib/api";
import type { Memory, MemoryVersion } from "../lib/types";
import { splitMemories } from "../lib/memory-conflicts";
import ConflictReviewCard from "../components/ConflictReviewCard";
import MemoryTimeline from "../components/MemoryTimeline";

const TYPES = [
  "personal_fact", "preference", "goal", "experience", "event",
  "knowledge", "decision", "relationship", "learning_progress", "confirmed_pattern",
];

/** Search results as a screen reader should hear them. */
function describeResults(count: number): string {
  if (count === 0) return "No memories found.";
  return `${count} ${count === 1 ? "memory" : "memories"} found.`;
}

interface ConflictResult {
  memory: Memory;
  related_memory: Memory;
}

export default function MemoryCenter() {
  const queryClient = useQueryClient();
  const [filter, setFilter] = useState("");
  const [query, setQuery] = useState("");
  const [announcement, setAnnouncement] = useState("");
  const searchSeq = useRef(0);
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [historyId, setHistoryId] = useState<string | null>(null);
  const [timelineId, setTimelineId] = useState<string | null>(null);
  const [notice, setNotice] = useState("");

  const { data: memories = [], isLoading, isError } = useQuery({
    queryKey: ["memories", filter],
    queryFn: () => api.get<Memory[]>(`/memories?state=active${filter ? `&memory_type=${filter}` : ""}`),
  });
  const { data: disputedMemories = [], isLoading: disputedLoading } = useQuery({
    queryKey: ["memories", "disputed"],
    // `disputed` is a verification status, not a lifecycle state: disputed
    // memories stay `active` so the user can still see them for review.
    queryFn: () =>
      api.get<Memory[]>("/memories?state=active&verification_status=disputed&limit=200"),
  });
  const openMemoryId = timelineId ?? historyId;
  const {
    data: versions = [],
    isLoading: historyLoading,
    isError: historyError,
  } = useQuery({
    queryKey: ["memory-versions", openMemoryId],
    queryFn: () => api.get<MemoryVersion[]>(`/memories/${openMemoryId}/versions`),
    enabled: Boolean(openMemoryId),
  });
  const disputedIds = useMemo(
    () => disputedMemories.map((memory) => memory.id),
    [disputedMemories],
  );
  const { data: disputedVersions = {}, isLoading: disputedVersionsLoading } = useQuery({
    // Keyed by the id list: a re-render reuses the cached result, and a changed
    // list is a different key, so a stale response can never land on new data.
    queryKey: ["memory-versions-batch", disputedIds],
    queryFn: () => fetchVersionHistories(disputedIds),
    enabled: disputedIds.length > 0,
  });
  const timelineMemory = useMemo(
    () => [...memories, ...disputedMemories].find((memory) => memory.id === timelineId) ?? null,
    [memories, disputedMemories, timelineId],
  );

  const refresh = async () => {
    await queryClient.invalidateQueries({ queryKey: ["memories"] });
    if (openMemoryId) {
      await queryClient.invalidateQueries({ queryKey: ["memory-versions", openMemoryId] });
    }
    await queryClient.invalidateQueries({ queryKey: ["memory-versions-batch"] });
  };

  const confirm = useMutation({
    mutationFn: (id: string) => api.post<Memory>(`/memories/${id}/confirm`),
    onSuccess: refresh,
    onError: () => setNotice("Could not confirm this memory. Please try again."),
  });
  const remove = useMutation({
    mutationFn: (id: string) => api.delete<{ message: string }>(`/memories/${id}`),
    onSuccess: refresh,
    onError: () => setNotice("Could not delete this memory. Please try again."),
  });
  const search = useMutation({
    mutationFn: (text: string) => api.post<Memory[]>("/memories/search", { query: text, limit: 10 }),
    // Each search supersedes the last: only the newest settled request may speak,
    // so a slow response cannot announce results for a query the user has left.
    onMutate: () => ({ seq: ++searchSeq.current }),
    onSuccess: (results, _text, context) => {
      if (context?.seq !== searchSeq.current) return;
      setAnnouncement(describeResults(results.length));
    },
    onError: (_error, _text, context) => {
      if (context?.seq !== searchSeq.current) return;
      setAnnouncement("Unable to load memories.");
    },
  });
  const dispute = useMutation({
    mutationFn: ([memoryId, relatedId]: [string, string]) =>
      api.post<ConflictResult>(`/memories/${memoryId}/dispute`, { related_memory_id: relatedId }),
    onSuccess: async () => {
      setSelectedIds([]);
      setNotice("Conflict flagged. Both memories are preserved for review.");
      await refresh();
    },
    onError: () => setNotice("Could not flag this pair. Choose two active memories of the same type."),
  });
  const resolve = useMutation({
    mutationFn: ({ memoryId, relatedId, resolution }: {
      memoryId: string; relatedId: string; resolution: "keep_both" | "supersede_related";
    }) => api.post<ConflictResult>(`/memories/${memoryId}/resolve-conflict`, {
      related_memory_id: relatedId, resolution,
    }),
    onSuccess: async (_result, variables) => {
      setNotice(variables.resolution === "keep_both"
        ? "Both memories were confirmed."
        : "The selected memory was kept and the related memory was superseded.");
      await refresh();
    },
    onError: () => setNotice("Conflict resolution failed. The memories were not changed."),
  });

  const activeMemories = useMemo(() => splitMemories(memories).active, [memories]);
  const selected = useMemo(
    () => activeMemories.filter((memory) => selectedIds.includes(memory.id)),
    [activeMemories, selectedIds],
  );
  // The same two-character minimum that starts a request also decides whether a
  // response may be shown: below it there is no current search, so the previous
  // results are not results for what is in the field.
  const searching = query.trim().length >= 2;
  const visible = searching ? search.data ?? [] : activeMemories;
  // A failed search is not an empty result, so it gets its own message instead
  // of the empty state. React Query clears a mutation's data when a new one
  // starts, so no stale list survives beside the error.
  const searchFailed = searching && search.isError;
  const pairReady = selected.length === 2 && selected[0].memory_type === selected[1].memory_type;

  const toggleSelected = (id: string) => {
    setSelectedIds((current) => current.includes(id)
      ? current.filter((value) => value !== id)
      : current.length < 2 ? [...current, id] : [current[1], id]);
  };

  return (
    <div className="space-y-5">
      <header className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold tracking-tight">Memory Center</h1>
          <p className="text-sm text-ink-500">
            Inspect what ECHO remembers, review its sources, and resolve conflicting facts.
          </p>
        </div>
        <div className="flex gap-2">
          <select
            className="input w-44"
            aria-label="Filter memories by type"
            value={filter}
            onChange={(event) => setFilter(event.target.value)}
          >
            <option value="">All types</option>
            {TYPES.map((type) => <option key={type} value={type}>{type.replace(/_/g, " ")}</option>)}
          </select>
          <input
            className="input w-56"
            aria-label="Search memories"
            placeholder="Search memories"
            value={query}
            onChange={(event) => {
              const value = event.target.value;
              setQuery(value);
              if (value.trim().length >= 2) {
                search.mutate(value.trim());
              } else {
                // No new request will replace the pending one, so retire it: its
                // result must not land against a query the user has left.
                searchSeq.current += 1;
                setAnnouncement("");
              }
            }}
          />
        </div>
      </header>

      {notice && (
        <div role="status" className="card flex items-center justify-between gap-3 text-sm">
          <span>{notice}</span>
          <button className="btn-ghost" onClick={() => setNotice("")}>Dismiss</button>
        </div>
      )}

      <section className="space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="font-semibold">Your memories</h2>
            <p className="text-xs text-ink-500">Select two memories of the same type to flag a possible conflict.</p>
          </div>
          <button
            className="btn-primary"
            disabled={!pairReady || dispute.isPending}
            onClick={() => dispute.mutate([selected[0].id, selected[1].id])}
          >
            {dispute.isPending ? "Flagging..." : "Flag selected conflict"}
          </button>
        </div>
        {selectedIds.length > 0 && (
          <p className="text-xs text-ink-500" role="status">
            {selectedIds.length} of 2 selected{selected.length === 2 && !pairReady ? " — choose memories with the same type" : ""}
          </p>
        )}
        <div role="status" aria-live="polite" aria-atomic="true" className="sr-only">
          {announcement}
        </div>
        {isLoading && <p className="text-sm text-ink-500">Loading memories...</p>}
        {isError && <p className="text-sm text-red-600">Memories could not be loaded. Refresh and try again.</p>}
        {searchFailed && (
          <p className="text-sm text-red-600">Unable to load memories. Please try again.</p>
        )}
        {!isLoading && !isError && !searchFailed && visible.length === 0 && (
          <div className="card text-sm text-ink-500">No memories found.</div>
        )}
        <div className="space-y-3">
          {visible.map((memory) => (
            <article key={memory.id} className="card">
              <div className="flex items-start gap-3">
                <input
                  aria-label={`Select memory: ${memory.content.slice(0, 80)}`}
                  type="checkbox"
                  checked={selectedIds.includes(memory.id)}
                  onChange={() => toggleSelected(memory.id)}
                  disabled={Boolean(query.trim())}
                  className="mt-1"
                />
                <div className="min-w-0 flex-1">
                  <p className="text-sm">{memory.content}</p>
                  <div className="mt-2 flex flex-wrap gap-2 text-xs text-ink-500">
                    <span className="rounded-full bg-ink-100 px-2 py-0.5">{memory.memory_type}</span>
                    <span>confidence {(memory.confidence_score * 100).toFixed(0)}%</span>
                    <span>importance {(memory.importance_score * 100).toFixed(0)}%</span>
                    <span>{memory.verification_status.replace(/_/g, " ")}</span>
                    <span>{new Date(memory.created_at).toLocaleDateString()}</span>
                  </div>
                </div>
                <div className="flex shrink-0 flex-wrap gap-2">
                  <button className="btn-ghost" onClick={() => setHistoryId(memory.id)}>Source history</button>
                  <button className="btn-ghost" onClick={() => setTimelineId(memory.id)}>Timeline</button>
                  <button className="btn-ghost" onClick={() => confirm.mutate(memory.id)}>Confirm</button>
                  <button className="btn-ghost text-red-600" onClick={() => remove.mutate(memory.id)}>Delete</button>
                </div>
              </div>
            </article>
          ))}
        </div>
      </section>

      <section className="space-y-3">
        <div>
          <h2 className="font-semibold">Conflicts awaiting your decision</h2>
          <p className="text-xs text-ink-500">
            ECHO does not decide which statement is true. Choose whether to keep both or supersede the related memory.
          </p>
        </div>
        {disputedLoading && <p className="text-sm text-ink-500">Loading disputed memories...</p>}
        {!disputedLoading && disputedMemories.length === 0 && (
          <div className="card text-sm text-ink-500">No unresolved conflicts.</div>
        )}
        {disputedMemories.map((memory) => (
          <ConflictReviewCard
            key={memory.id}
            memory={memory}
            disputed={disputedMemories}
            versions={disputedVersions[memory.id] ?? []}
            versionsLoading={disputedVersionsLoading}
            onHistory={() => setHistoryId(memory.id)}
            onResolve={(relatedId, resolution) => resolve.mutate({
              memoryId: memory.id, relatedId, resolution,
            })}
            pending={resolve.isPending}
          />
        ))}
      </section>

      {timelineMemory && (
        <MemoryTimeline
          memory={timelineMemory}
          versions={versions}
          isLoading={historyLoading}
          isError={historyError}
          onClose={() => setTimelineId(null)}
        />
      )}

      {historyId && (
        <section className="card space-y-3" aria-label="Memory source and version history">
          <div className="flex items-center justify-between gap-3">
            <h2 className="font-semibold">Source and version history</h2>
            <button className="btn-ghost" onClick={() => setHistoryId(null)}>Close</button>
          </div>
          {historyLoading && <p className="text-sm text-ink-500">Loading history...</p>}
          {!historyLoading && versions.length === 0 && (
            <p className="text-sm text-ink-500">No version events are available for this memory.</p>
          )}
          {versions.map((version) => (
            <div key={version.id} className="border-t border-ink-100 pt-3 text-sm">
              <p className="font-medium">Version {version.version} · {version.change_reason.replace(/_/g, " ")}</p>
              <p className="mt-1">{version.content}</p>
              <p className="mt-1 text-xs text-ink-500">
                {version.changed_by} · {new Date(version.created_at).toLocaleString()}
              </p>
              <p className="mt-1 text-xs text-ink-500">
                Source message: {version.source_message_id ?? "Not recorded"} ·
                Related memory: {version.related_memory_id ?? "None"}
              </p>
            </div>
          ))}
        </section>
      )}
    </div>
  );
}

