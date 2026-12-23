import { FormEvent, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "../lib/api";
import type { Goal } from "../lib/types";

export default function Goals() {
  const queryClient = useQueryClient();
  const [title, setTitle] = useState("");

  const { data: goals = [] } = useQuery({
    queryKey: ["goals"],
    queryFn: () => api.get<Goal[]>("/goals"),
  });

  const refresh = () => queryClient.invalidateQueries({ queryKey: ["goals"] });

  const create = useMutation({
    mutationFn: (payload: { title: string }) => api.post<Goal>("/goals", payload),
    onSuccess: () => {
      setTitle("");
      refresh();
    },
  });

  const complete = useMutation({
    mutationFn: (id: string) => api.patch<Goal>(`/goals/${id}`, { status: "completed" }),
    onSuccess: refresh,
  });

  function onSubmit(event: FormEvent) {
    event.preventDefault();
    if (title.trim()) create.mutate({ title: title.trim() });
  }

  return (
    <div className="space-y-4">
      <header>
        <h1 className="text-xl font-semibold tracking-tight">Goals</h1>
        <p className="text-sm text-ink-500">What you are working towards, and how far along it is.</p>
      </header>

      <form onSubmit={onSubmit} className="flex gap-2">
        <input
          className="input"
          aria-label="New goal title"
          placeholder="Add a goal, e.g. Become a backend developer"
          value={title}
          onChange={(event) => setTitle(event.target.value)}
        />
        <button className="btn-primary" disabled={create.isPending}>
          Add
        </button>
      </form>

      {goals.length === 0 && (
        <div className="card text-sm text-ink-500">No goals yet. Add the first one above.</div>
      )}

      <div className="grid gap-3 sm:grid-cols-2">
        {goals.map((goal) => (
          <article key={goal.id} className="card">
            <div className="flex items-start justify-between gap-3">
              <div>
                <h2 className="font-medium">{goal.title}</h2>
                <p className="text-xs text-ink-500">
                  {goal.status} · {goal.progress_percentage.toFixed(0)}% complete
                  {goal.target_date ? ` · target ${goal.target_date}` : ""}
                </p>
              </div>
              {goal.status !== "completed" && (
                <button className="btn-ghost" onClick={() => complete.mutate(goal.id)}>
                  Complete
                </button>
              )}
            </div>

            <div className="mt-3 h-1.5 w-full overflow-hidden rounded-full bg-ink-100">
              <div
                className="h-full rounded-full bg-echo-500"
                style={{ width: `${Math.min(100, goal.progress_percentage)}%` }}
              />
            </div>

            {goal.milestones.length > 0 && (
              <ul className="mt-3 space-y-1 text-sm text-ink-700">
                {goal.milestones.map((milestone) => (
                  <li key={milestone.id} className="flex items-center gap-2">
                    <span
                      className={`inline-block h-2 w-2 rounded-full ${
                        milestone.status === "completed" ? "bg-echo-500" : "bg-ink-300"
                      }`}
                    />
                    {milestone.title}
                  </li>
                ))}
              </ul>
            )}
          </article>
        ))}
      </div>
    </div>
  );
}
