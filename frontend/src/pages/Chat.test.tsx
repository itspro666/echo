/** @vitest-environment jsdom */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";

import { api, streamChat } from "../lib/api";
import Chat from "./Chat";

vi.mock("../lib/api", async () => {
  const actual = await vi.importActual<typeof import("../lib/api")>("../lib/api");
  return {
    ...actual,
    api: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), delete: vi.fn() },
    streamChat: vi.fn(),
  };
});

const get = vi.mocked(api.get);
const stream = vi.mocked(streamChat);

function renderChat() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>
      <Chat />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  // jsdom has no layout engine; the auto-scroll effect would throw without this.
  Element.prototype.scrollIntoView = vi.fn();
  get.mockReset();
  stream.mockReset();
  get.mockResolvedValue([]);
  stream.mockResolvedValue(undefined);
});

afterEach(cleanup);

describe("Chat composer", () => {
  it("exposes an accessible name that is not just the placeholder", () => {
    renderChat();

    const input = screen.getByRole("textbox", { name: "Send a message" });
    expect(input).toHaveProperty("placeholder", "Message ECHO...");
  });

  it("is reachable by keyboard and still sends what was typed", async () => {
    renderChat();
    const input = screen.getByRole("textbox", { name: "Send a message" });

    input.focus();
    expect(document.activeElement).toBe(input);

    fireEvent.change(input, { target: { value: "What do you remember?" } });
    fireEvent.submit(input.closest("form") as HTMLFormElement);

    await waitFor(() =>
      expect(stream).toHaveBeenCalledWith(
        "What do you remember?",
        null,
        expect.any(Function),
        expect.any(Function),
      ),
    );
  });

  it("does not send an empty message", () => {
    renderChat();
    const input = screen.getByRole("textbox", { name: "Send a message" });

    fireEvent.change(input, { target: { value: "   " } });
    fireEvent.submit(input.closest("form") as HTMLFormElement);

    expect(stream).not.toHaveBeenCalled();
  });
});

describe("Chat streaming announcements", () => {
  function liveRegion(): HTMLElement {
    const region = document.querySelector<HTMLElement>('[role="status"][aria-live="polite"]');
    if (!region) throw new Error("chat live region is missing");
    return region;
  }

  function deferred() {
    let resolve!: () => void;
    const promise = new Promise<void>((settle) => {
      resolve = settle;
    });
    return { promise, resolve };
  }

  function controlledStream() {
    const gate = deferred();
    const captured: { delta?: (text: string) => void } = {};
    stream.mockImplementation(
      async (_text: string, _conversationId: string | null, onDelta: (text: string) => void) => {
        captured.delta = onDelta;
        await gate.promise;
      },
    );
    return { gate, captured };
  }

  function ask(text: string) {
    const input = screen.getByRole("textbox", { name: "Send a message" });
    fireEvent.change(input, { target: { value: text } });
    fireEvent.submit(input.closest("form") as HTMLFormElement);
    return input;
  }

  it("announces that ECHO is responding as soon as a reply starts", async () => {
    controlledStream();
    renderChat();

    ask("What do you remember?");

    await waitFor(() => expect(liveRegion().textContent).toBe("ECHO is responding."));
  });

  it("does not announce individual streamed chunks", async () => {
    const { captured } = controlledStream();
    renderChat();
    ask("Tell me something");

    await waitFor(() => expect(liveRegion().textContent).toBe("ECHO is responding."));

    await act(async () => {
      captured.delta?.("Hel");
      captured.delta?.("lo ");
      captured.delta?.("there");
    });

    expect(liveRegion().textContent).toBe("ECHO is responding.");
    expect(liveRegion().textContent).not.toContain("Hello");
    // The chunks did reach the message itself.
    expect(screen.getByText("Hello there")).toBeTruthy();
  });

  it("announces completion once the stream ends", async () => {
    const { gate } = controlledStream();
    renderChat();
    ask("Tell me something");
    await waitFor(() => expect(liveRegion().textContent).toBe("ECHO is responding."));

    await act(async () => {
      gate.resolve();
    });

    await waitFor(() => expect(liveRegion().textContent).toBe("Response ready."));
  });

  it("announces a failure without reading out the underlying error", async () => {
    stream.mockRejectedValue(new Error("provider exploded with key sk-123"));
    renderChat();

    ask("Break please");

    await waitFor(() =>
      expect(liveRegion().textContent).toBe("ECHO could not respond. Please try again."),
    );
    expect(liveRegion().textContent).not.toContain("sk-123");
    expect(liveRegion().textContent).not.toContain("provider exploded");
  });

  it("announces each message in turn and never carries stale text", async () => {
    const first = controlledStream();
    renderChat();

    ask("First question");
    await waitFor(() => expect(liveRegion().textContent).toBe("ECHO is responding."));
    await act(async () => {
      first.captured.delta?.("First answer");
      first.gate.resolve();
    });
    await waitFor(() => expect(liveRegion().textContent).toBe("Response ready."));

    const second = controlledStream();
    ask("Second question");
    await waitFor(() => expect(liveRegion().textContent).toBe("ECHO is responding."));
    expect(liveRegion().textContent).not.toContain("First answer");

    await act(async () => {
      second.captured.delta?.("Second answer");
      second.gate.resolve();
    });
    await waitFor(() => expect(liveRegion().textContent).toBe("Response ready."));
    expect(liveRegion().textContent).not.toContain("First answer");
    expect(liveRegion().textContent).not.toContain("Second answer");
  });

  it("never announces the user's own message as a response", async () => {
    controlledStream();
    renderChat();

    ask("My private question");

    await waitFor(() => expect(liveRegion().textContent).toBe("ECHO is responding."));
    expect(liveRegion().textContent).not.toContain("My private question");
  });

  it("keeps the live region out of sight but in the accessibility tree", () => {
    renderChat();

    const region = liveRegion();
    expect(region.getAttribute("aria-atomic")).toBe("true");
    expect(region.className).toContain("sr-only");
    expect(region.textContent).toBe("");
  });
});
