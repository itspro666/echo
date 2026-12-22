import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "../lib/api";
import { useAuth } from "../store/auth";

interface Settings {
  timezone: string;
  preferred_language: string;
  memory_enabled: boolean;
  personalization_enabled: boolean;
  ai_provider: string;
  model_preferences: Record<string, unknown>;
}

export default function Settings() {
  const queryClient = useQueryClient();
  const { logout } = useAuth();

  const { data } = useQuery({
    queryKey: ["settings"],
    queryFn: () => api.get<Settings>("/settings"),
  });

  const update = useMutation({
    mutationFn: (patch: Partial<Settings>) => api.patch<Settings>("/settings", patch),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["settings"] }),
  });

  const requestExport = useMutation({
    mutationFn: () => api.post<{ message: string }>("/settings/export"),
  });

  if (!data) return <p className="text-sm text-ink-500">Loading settings...</p>;

  return (
    <div className="space-y-4">
      <header>
        <h1 className="text-xl font-semibold tracking-tight">Settings</h1>
        <p className="text-sm text-ink-500">You control what ECHO keeps and what it may use.</p>
      </header>

      <section className="card space-y-4">
        <h2 className="text-sm font-medium">Memory</h2>
        <label className="flex items-center justify-between gap-4 text-sm">
          <span>
            Let ECHO store memories from conversations
            <span className="block text-xs text-ink-500">
              When off, new memories are not created and none are retrieved.
            </span>
          </span>
          <input
            type="checkbox"
            checked={data.memory_enabled}
            onChange={(event) => update.mutate({ memory_enabled: event.target.checked })}
          />
        </label>
        <label className="flex items-center justify-between gap-4 text-sm">
          <span>
            Personalisation
            <span className="block text-xs text-ink-500">
              Use your goals and preferences to shape answers.
            </span>
          </span>
          <input
            type="checkbox"
            checked={data.personalization_enabled}
            onChange={(event) => update.mutate({ personalization_enabled: event.target.checked })}
          />
        </label>
      </section>

      <section className="card space-y-3">
        <h2 className="text-sm font-medium">Language and timezone</h2>
        <div className="grid gap-3 sm:grid-cols-2">
          <div>
            <label className="label" htmlFor="tz">
              Timezone
            </label>
            <input
              id="tz"
              className="input"
              defaultValue={data.timezone}
              onBlur={(event) => update.mutate({ timezone: event.target.value })}
            />
          </div>
          <div>
            <label className="label" htmlFor="lang">
              Preferred language
            </label>
            <input
              id="lang"
              className="input"
              defaultValue={data.preferred_language}
              onBlur={(event) => update.mutate({ preferred_language: event.target.value })}
            />
          </div>
        </div>
      </section>

      <section className="card space-y-3">
        <h2 className="text-sm font-medium">Your data</h2>
        <div className="flex flex-wrap gap-2">
          <button className="btn-ghost" onClick={() => requestExport.mutate()}>
            Request a full export
          </button>
          <button className="btn-ghost text-red-600" onClick={logout}>
            Sign out of this device
          </button>
        </div>
        {requestExport.data && (
          <p className="text-sm text-ink-700">{requestExport.data.message}</p>
        )}
      </section>

      <section className="card text-sm text-ink-700">
        <h2 className="mb-1 text-sm font-medium">AI provider</h2>
        <p>
          Active provider: <span className="font-medium">{data.ai_provider}</span>. Model names are
          configured on the server, never in the browser.
        </p>
      </section>
    </div>
  );
}
