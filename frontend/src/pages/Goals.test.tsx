/** @vitest-environment jsdom */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";

import { api } from "../lib/api";
import Goals from "./Goals";

vi.mock("../lib/api", async () => {
  const actual = await vi.importActual<typeof import("../lib/api")>("../lib/api");
  return {
    ...actual,
    api: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), delete: vi.fn() },
  };
});

const get = vi.mocked(api.get);
const post = vi.mocked(api.post);

function renderGoals() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>
      <Goals />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  get.mockReset();
  post.mockReset();
  get.mockResolvedValue([]);
});

afterEach(cleanup);

describe("Goals form", () => {
  it("exposes an accessible name for the goal title input", () => {
    renderGoals();

    const input = screen.getByRole("textbox", { name: "New goal title" });
    expect(input).toHaveProperty("placeholder", "Add a goal, e.g. Become a backend developer");
  });

  it("still creates a goal from what was typed", async () => {
    post.mockResolvedValue({
      id: "goal-1",
      title: "Become a backend developer",
      status: "active",
      progress: 0,
    });
    renderGoals();
    const input = screen.getByRole("textbox", { name: "New goal title" });

    fireEvent.change(input, { target: { value: "Become a backend developer" } });
    fireEvent.submit(input.closest("form") as HTMLFormElement);

    await waitFor(() =>
      expect(post).toHaveBeenCalledWith("/goals", { title: "Become a backend developer" }),
    );
  });

  it("keeps the input keyboard reachable", () => {
    renderGoals();
    const input = screen.getByRole("textbox", { name: "New goal title" });

    input.focus();

    expect(document.activeElement).toBe(input);
  });
});
