import { FormEvent, useEffect, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import ReactMarkdown from "react-markdown";

import { api, streamChat } from "../lib/api";
import type { Conversation, Message } from "../lib/types";

interface Bubble {
  id: string;
  role: "user" | "assistant";
  content: string;
  streaming?: boolean;
}

export default function Chat() {
  const queryClient = useQueryClient();
  const [conversationId, setConversationId] = useState<string | null>(null);
  const [bubbles, setBubbles] = useState<Bubble[]>([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // A status phrase only: the reply itself is a normal message the user can read
  // at their own pace, and putting streamed text in a live region would announce
  // it token by token.
  const [announcement, setAnnouncement] = useState("");
  const endRef = useRef<HTMLDivElement | null>(null);

  const { data: conversations = [] } = useQuery({
    queryKey: ["conversations"],
    queryFn: () => api.get<Conversation[]>("/conversations"),
  });

  useEffect(() => {
    if (!conversationId) return;
    // Ignore a response for a conversation the user has already left.
    let cancelled = false;
    api
      .get<Message[]>(`/conversations/${conversationId}/messages`)
      .then((messages) => {
        if (cancelled) return;
        setBubbles(
          messages.map((message) => ({
            id: message.id,
            role: message.role === "assistant" ? "assistant" : "user",
            content: message.content,
          })),
        );
      })
      .catch((err: Error) => {
        if (!cancelled) setError(err.message);
      });
    return () => {
      cancelled = true;
    };
  }, [conversationId]);

  function selectConversation(id: string | null) {
    setConversationId(id);
    // Reset here rather than in the effect: a synchronous setState inside an
    // effect renders twice for every switch, and the effect only loads history.
    setBubbles([]);
    setError(null);
  }

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [bubbles]);

  async function send(event: FormEvent) {
    event.preventDefault();
    const text = input.trim();
    if (!text || busy) return;

    setInput("");
    setError(null);
    setBusy(true);
    setAnnouncement("ECHO is responding.");
    setBubbles((current) => [
      ...current,
      { id: `local-${Date.now()}`, role: "user", content: text },
      { id: `stream-${Date.now()}`, role: "assistant", content: "", streaming: true },
    ]);

    try {
      await streamChat(
        text,
        conversationId,
        (delta) =>
          setBubbles((current) => {
            const next = [...current];
            const last = next[next.length - 1];
            next[next.length - 1] = { ...last, content: last.content + delta };
            return next;
          }),
        () => undefined,
      );
      setBubbles((current) =>
        current.map((bubble) => (bubble.streaming ? { ...bubble, streaming: false } : bubble)),
      );
      setAnnouncement("Response ready.");
      await queryClient.invalidateQueries({ queryKey: ["conversations"] });
    } catch (err) {
      setError((err as Error).message);
      setBubbles((current) => current.filter((bubble) => !bubble.streaming));
      setAnnouncement("ECHO could not respond. Please try again.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="grid gap-4 lg:grid-cols-[240px_1fr]">
      <aside className="hidden lg:block">
        <button className="btn-ghost mb-3 w-full" onClick={() => selectConversation(null)}>
          New conversation
        </button>
        <div className="space-y-1">
          {conversations.map((conversation) => (
            <button
              key={conversation.id}
              onClick={() => selectConversation(conversation.id)}
              className={`w-full truncate rounded-lg px-3 py-2 text-left text-sm ${
                conversationId === conversation.id
                  ? "bg-echo-50 font-medium text-echo-700"
                  : "text-ink-700 hover:bg-ink-100"
              }`}
            >
              {conversation.title}
            </button>
          ))}
        </div>
      </aside>

      <section className="flex min-h-[70vh] flex-col">
        <div className="flex-1 space-y-4 overflow-y-auto pb-4">
          {bubbles.length === 0 && (
            <div className="card text-sm text-ink-500">
              Ask something. ECHO will use the memories you have allowed it to keep, and will say
              so when it does not know.
            </div>
          )}

          {bubbles.map((bubble) => (
            <div
              key={bubble.id}
              className={`max-w-[85%] rounded-xl px-4 py-3 text-sm ${
                bubble.role === "user"
                  ? "ml-auto bg-echo-500 text-white"
                  : "bg-white text-ink-900 shadow-sm ring-1 ring-ink-100"
              }`}
            >
              {bubble.role === "assistant" ? (
                <div className="prose prose-sm max-w-none">
                  <ReactMarkdown>{bubble.content || (bubble.streaming ? "..." : "")}</ReactMarkdown>
                </div>
              ) : (
                bubble.content
              )}
            </div>
          ))}
          <div ref={endRef} />
        </div>

        <div role="status" aria-live="polite" aria-atomic="true" className="sr-only">
          {announcement}
        </div>

        {error && <p className="mb-2 text-sm text-red-600">{error}</p>}

        <form onSubmit={send} className="flex gap-2">
          <input
            className="input"
            aria-label="Send a message"
            placeholder="Message ECHO..."
            value={input}
            onChange={(event) => setInput(event.target.value)}
            disabled={busy}
          />
          <button className="btn-primary" disabled={busy || !input.trim()}>
            {busy ? "Thinking" : "Send"}
          </button>
        </form>
      </section>
    </div>
  );
}
