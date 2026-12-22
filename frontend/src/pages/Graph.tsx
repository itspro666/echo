import { useQuery } from "@tanstack/react-query";

import { api } from "../lib/api";

interface GraphData {
  nodes: { id: string; label: string; type: string; description: string | null }[];
  edges: { id: string; source: string; target: string; type: string; confidence: number }[];
}

export default function Graph() {
  const { data } = useQuery({
    queryKey: ["graph"],
    queryFn: () => api.get<GraphData>("/graph"),
  });

  const nodes = data?.nodes ?? [];
  const edges = data?.edges ?? [];

  return (
    <div className="space-y-4">
      <header>
        <h1 className="text-xl font-semibold tracking-tight">Knowledge Graph</h1>
        <p className="text-sm text-ink-500">
          People, projects and topics ECHO has connected. Only stored relationships are shown.
        </p>
      </header>

      {nodes.length === 0 && (
        <div className="card text-sm text-ink-500">
          No entities yet. They are created when memories mention people, projects or topics.
        </div>
      )}

      <div className="grid gap-3 sm:grid-cols-2">
        {nodes.map((node) => (
          <article key={node.id} className="card">
            <h2 className="font-medium">{node.label}</h2>
            <p className="text-xs uppercase tracking-wide text-ink-500">{node.type}</p>
            {node.description && <p className="mt-1 text-sm text-ink-700">{node.description}</p>}
          </article>
        ))}
      </div>

      {edges.length > 0 && (
        <div className="card">
          <h2 className="mb-2 text-sm font-medium">Relationships</h2>
          <ul className="space-y-1 text-sm text-ink-700">
            {edges.map((edge) => (
              <li key={edge.id}>
                {edge.source.slice(0, 8)} → {edge.type} → {edge.target.slice(0, 8)} (confidence{" "}
                {(edge.confidence * 100).toFixed(0)}%)
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
