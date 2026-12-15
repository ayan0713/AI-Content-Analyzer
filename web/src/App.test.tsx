import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { App, belongsTo } from "./App";
import { makeItem } from "./test-fixtures";
import type { Item } from "./types";

type Call = { method: string; url: string; body: unknown };

function fakeApi(initial: Item[]) {
  const db = new Map(initial.map((i) => [i.id, { ...i }]));
  const calls: Call[] = [];
  const json = (data: unknown, status = 200) =>
    new Response(JSON.stringify(data), { status, headers: { "Content-Type": "application/json" } });

  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(String(input), "http://localhost");
    const method = init?.method ?? "GET";
    const body: unknown = init?.body ? JSON.parse(String(init.body)) : undefined;
    calls.push({ method, url: url.pathname + url.search, body });

    if (url.pathname === "/api/stats") {
      const triage: Record<string, number> = {};
      for (const i of db.values()) triage[i.triage_status] = (triage[i.triage_status] ?? 0) + 1;
      return json({ triage, processing: {}, availability: {}, llm_spent_today_usd: "0.0123" });
    }
    if (url.pathname === "/api/items" && method === "GET") {
      const view = url.searchParams.get("view") ?? "inbox";
      const items = [...db.values()].filter((i) => view === "all" || i.triage_status === view);
      return json({ total: items.length, items });
    }
    const match = /^\/api\/items\/(\d+)$/.exec(url.pathname);
    if (match && method === "PATCH") {
      const item = db.get(Number(match[1]));
      if (!item) return json({ detail: "no such item" }, 404);
      Object.assign(item, body);
      return json(item);
    }
    return json({ detail: "not found" }, 404);
  });
  vi.stubGlobal("fetch", fetchMock);
  return { calls, db };
}

describe("belongsTo", () => {
  const now = new Date("2026-12-15T12:00:00Z");
  it("returns snoozed items to the inbox once the snooze ends", () => {
    const over = makeItem({ triage_status: "snoozed", snoozed_until: "2026-12-15T08:00:00Z" });
    const later = makeItem({ triage_status: "snoozed", snoozed_until: "2026-12-20T08:00:00Z" });
    expect(belongsTo("inbox", over, now)).toBe(true);
    expect(belongsTo("snoozed", over, now)).toBe(false);
    expect(belongsTo("snoozed", later, now)).toBe(true);
    expect(belongsTo("inbox", later, now)).toBe(false);
  });
  it("matches plain statuses and all", () => {
    const kept = makeItem({ triage_status: "kept" });
    expect(belongsTo("kept", kept, now)).toBe(true);
    expect(belongsTo("inbox", kept, now)).toBe(false);
    expect(belongsTo("all", kept, now)).toBe(true);
  });
});

describe("App", () => {
  beforeEach(() => vi.unstubAllGlobals());

  it("lists the inbox with ranking signals and spend", async () => {
    fakeApi([
      makeItem({ author_username: "alpha", relevance: 3, suggested_action: "apply", expires_on: "2999-01-01" }),
      makeItem({ author_username: "beta", relevance: null, content_availability: "lure" }),
    ]);
    render(<App />);
    const alpha = await screen.findByRole("article", { name: "@alpha" });
    expect(within(alpha).getByText("High")).toBeInTheDocument();
    expect(within(alpha).getByText("Apply")).toBeInTheDocument();
    expect(within(alpha).getByText(/^Due /)).toBeInTheDocument();
    const beta = screen.getByRole("article", { name: "@beta" });
    expect(within(beta).getByText("Not analysed yet")).toBeInTheDocument();
    expect(within(beta).getByText("Comment-for-DM")).toBeInTheDocument();
    expect(await screen.findByText(/AI spend today \$0\.01/)).toBeInTheDocument();
    expect(screen.getByText("2 saves")).toBeInTheDocument();
  });

  it("keeps an item, removes it from the inbox and can undo", async () => {
    const user = userEvent.setup();
    const item = makeItem({ author_username: "gamma" });
    const { calls, db } = fakeApi([item]);
    render(<App />);
    const card = await screen.findByRole("article", { name: "@gamma" });

    await user.click(within(card).getByRole("button", { name: "Keep" }));
    expect(calls).toContainEqual({ method: "PATCH", url: `/api/items/${item.id}`, body: { triage_status: "kept" } });
    await waitFor(() => expect(screen.queryByRole("article", { name: "@gamma" })).not.toBeInTheDocument());
    expect(screen.getByRole("status")).toHaveTextContent("Moved to Kept");

    await user.click(screen.getByRole("button", { name: "Undo" }));
    await screen.findByRole("article", { name: "@gamma" });
    expect(db.get(item.id)?.triage_status).toBe("inbox");
  });

  it("snoozes with a date and saves a note", async () => {
    const user = userEvent.setup();
    const item = makeItem({ author_username: "delta" });
    const { calls } = fakeApi([item]);
    render(<App />);
    const card = await screen.findByRole("article", { name: "@delta" });

    await user.click(within(card).getByRole("button", { name: "Add note" }));
    await user.type(within(card).getByLabelText("Note"), "try this for the RAG demo");
    await user.click(within(card).getByRole("button", { name: "Save note" }));
    expect(calls).toContainEqual({
      method: "PATCH",
      url: `/api/items/${item.id}`,
      body: { user_note: "try this for the RAG demo" },
    });
    expect(await within(card).findByText("Note: try this for the RAG demo")).toBeInTheDocument();

    await user.selectOptions(within(card).getByLabelText("Snooze"), "Next week");
    const snooze = calls.find((c) => c.method === "PATCH" && (c.body as { triage_status?: string }).triage_status === "snoozed");
    expect(snooze?.body).toMatchObject({ snoozed_until: expect.stringMatching(/^\d{4}-\d\d-\d\dT/) });
    await waitFor(() => expect(screen.queryByRole("article", { name: "@delta" })).not.toBeInTheDocument());
  });

  it("switches views and searches", async () => {
    const user = userEvent.setup();
    const { calls } = fakeApi([makeItem({ author_username: "eps", triage_status: "kept" })]);
    render(<App />);
    await screen.findByText("Inbox zero. Nothing waiting.");

    await user.click(screen.getByRole("button", { name: /^Kept/ }));
    await screen.findByRole("article", { name: "@eps" });

    await user.type(screen.getByRole("searchbox"), "agents");
    await waitFor(() => expect(calls.some((c) => c.url.includes("view=kept") && c.url.includes("q=agents"))).toBe(true));
  });

  it("shows an error when the API is down", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => new Response("{}", { status: 503, statusText: "Service Unavailable" })),
    );
    render(<App />);
    expect(await screen.findByRole("alert")).toHaveTextContent("Could not load saves");
  });
});
