/** @vitest-environment jsdom */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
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
