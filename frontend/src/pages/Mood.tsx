import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "../lib/api";
import type { MoodEntry } from "../lib/types";

const LABELS = ["1 · very low", "2 · low", "3 · okay", "4 · good", "5 · very good"];

export default function Mood() {
  const queryClient = useQueryClient();
  const [score, setScore] = useState(3);
  const [note, setNote] = useState("");

  const { data: entries = [] } = useQuery({
    queryKey: ["mood"],
    queryFn: () => api.get<MoodEntry[]>("/mood?limit=60"),
  });

  const save = useMutation({
    mutationFn: () => api.post<MoodEntry>("/mood", { mood_score: score, user_note: note || null }),
    onSuccess: () => {
      setNote("");
      queryClient.invalidateQueries({ queryKey: ["mood"] });
    },
  });

  return (
    <div className="space-y-4">
      <header>
        <h1 className="text-xl font-semibold tracking-tight">Mood Journal</h1>
        <p className="text-sm text-ink-500">
          A private log you write yourself. ECHO does not diagnose and does not read this into
          conversations.
        </p>
      </header>

      <div className="card space-y-3">
        <div>
          <label className="label" htmlFor="score">
            How was today?
          </label>
          <input
            id="score"
            type="range"
            min={1}
            max={5}
            value={score}
            onChange={(event) => setScore(Number(event.target.value))}
            className="w-full"
          />
          <p className="mt-1 text-sm text-ink-700">{LABELS[score - 1]}</p>
        </div>
        <textarea
          className="input min-h-20"
          placeholder="Anything you want to note (optional)"
          value={note}
          onChange={(event) => setNote(event.target.value)}
        />
        <button className="btn-primary" onClick={() => save.mutate()} disabled={save.isPending}>
          Save entry
        </button>
      </div>

      <div className="space-y-2">
        {entries.map((entry) => (
          <div key={entry.id} className="card flex items-start justify-between gap-4 py-3">
            <div>
              <p className="text-sm font-medium">{LABELS[entry.mood_score - 1]}</p>
              {entry.user_note && <p className="text-sm text-ink-700">{entry.user_note}</p>}
            </div>
            <span className="shrink-0 text-xs text-ink-500">
              {new Date(entry.created_at).toLocaleDateString()}
            </span>
          </div>
        ))}
      </div>
    </div>
  );
}
