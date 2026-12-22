import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "../lib/api";
import type { Memory } from "../lib/types";

const TYPES = [
  "personal_fact",
  "preference",
  "goal",
  "experience",
  "event",
  "knowledge",
  "decision",
  "relationship",
  "learning_progress",
  "confirmed_pattern",
];

export default function MemoryCenter() {
  const queryClient = useQueryClient();
  const [filter, setFilter] = useState<string>("");
  const [query, setQuery] = useState("");

  const { data: memories = [], isLoading } = useQuery({
    queryKey: ["memories", filter],
    queryFn: () =>
      api.get<Memory[]>(`/memories?state=active${filter ? `&memory_type=${filter}` : ""}`),
  });

  const refresh = () => queryClient.invalidateQueries({ queryKey: ["memories"] });

  const confirm = useMutation({
    mutationFn: (id: string) => api.post<Memory>(`/memories/${id}/confirm`),
    onSuccess: refresh,
  });

  const remove = useMutation({
    mutationFn: (id: string) => api.delete<{ message: string }>(`/memories/${id}`),
    onSuccess: refresh,
  });

  const search = useMutation({
    mutationFn: (text: string) => api.post<Memory[]>("/memories/search", { query: text, limit: 10 }),
  });

  const visible = query ? search.data ?? [] : memories;

  return (
    <div className="space-y-4">
      <header className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold tracking-tight">Memory Center</h1>
          <p className="text-sm text-ink-500">
            Everything ECHO remembers about you, and why. Nothing here was inferred without a source.
          </p>
        </div>
        <div className="flex gap-2">
          <select className="input w-44" value={filter} onChange={(event) => setFilter(event.target.value)}>
            <option value="">All types</option>
            {TYPES.map((type) => (
              <option key={type} value={type}>
                {type.replace(/_/g, " ")}
              </option>
            ))}
          </select>
          <input
            className="input w-56"
            placeholder="Search memories"
            value={query}
            onChange={(event) => {
              setQuery(event.target.value);
              if (event.target.value.length > 2) search.mutate(event.target.value);
            }}
          />
        </div>
      </header>

      {isLoading && <p className="text-sm text-ink-500">Loading memories...</p>}
      {!isLoading && visible.length === 0 && (
        <div className="card text-sm text-ink-500">
          No memories yet. They appear here after a conversation contains something worth keeping.
        </div>
      )}

      <div className="space-y-3">
        {visible.map((memory) => (
          <article key={memory.id} className="card">
            <div className="flex items-start justify-between gap-4">
              <div className="min-w-0">
                <p className="text-sm">{memory.content}</p>
                <div className="mt-2 flex flex-wrap gap-2 text-xs text-ink-500">
                  <span className="rounded-full bg-ink-100 px-2 py-0.5">{memory.memory_type}</span>
                  <span>confidence {(memory.confidence_score * 100).toFixed(0)}%</span>
                  <span>importance {(memory.importance_score * 100).toFixed(0)}%</span>
                  <span>{memory.verification_status.replace(/_/g, " ")}</span>
                  <span>{new Date(memory.created_at).toLocaleDateString()}</span>
                </div>
              </div>
              <div className="flex shrink-0 gap-2">
                <button className="btn-ghost" onClick={() => confirm.mutate(memory.id)}>
                  Confirm
                </button>
                <button className="btn-ghost text-red-600" onClick={() => remove.mutate(memory.id)}>
                  Delete
                </button>
              </div>
            </div>
          </article>
        ))}
      </div>
    </div>
  );
}
