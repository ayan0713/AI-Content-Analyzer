import { describe, expect, it } from "vitest";
import { itemsQuery } from "./api";
import { bodyText, deadlineLabel, relevanceLabel, snoozeUntil } from "./format";
import { makeItem } from "./test-fixtures";

describe("deadlineLabel", () => {
  const today = "2026-12-15";
  it("is empty without a deadline", () => expect(deadlineLabel(null, today)).toBeNull());
  it("flags today and tomorrow as urgent", () => {
    expect(deadlineLabel("2026-12-15", today)).toEqual({ text: "Due today", tone: "danger" });
    expect(deadlineLabel("2026-12-16", today)).toEqual({ text: "Due tomorrow", tone: "danger" });
  });
  it("counts days within a week, across a month end", () => {
    expect(deadlineLabel("2026-12-20", today)).toEqual({ text: "Due in 5 days", tone: "warn" });
    expect(deadlineLabel("2027-01-01", "2026-12-28")).toEqual({ text: "Due in 4 days", tone: "warn" });
  });
  it("mutes expired deadlines", () => expect(deadlineLabel("2026-12-01", today)?.tone).toBe("muted"));
  it("is neutral further out", () => expect(deadlineLabel("2027-02-01", today)?.tone).toBe("neutral"));
});

describe("labels", () => {
  it("names relevance levels", () => {
    expect(relevanceLabel(null)).toBe("Not analysed yet");
    expect(relevanceLabel(3)).toBe("High");
    expect(relevanceLabel(0)).toBe("Not relevant");
  });
  it("prefers the summary over the caption", () => {
    expect(bodyText(makeItem({ summary: "Short summary", caption: "Long caption" }))).toBe("Short summary");
    expect(bodyText(makeItem({ summary: null, caption: "Long caption" }))).toBe("Long caption");
    expect(bodyText(makeItem({ summary: " ", caption: null }))).toBe("No caption.");
  });
});

describe("snoozeUntil", () => {
  it("lands at 8 AM local time", () => {
    const d = new Date(snoozeUntil(7, new Date(2026, 11, 15, 22, 30)));
    expect([d.getFullYear(), d.getMonth(), d.getDate(), d.getHours(), d.getMinutes()]).toEqual([2026, 11, 22, 8, 0]);
  });
});

describe("itemsQuery", () => {
  it("sends only the filters that are set", () => {
    expect(itemsQuery({ view: "inbox", q: "  ", action: "", minRelevance: null })).toBe(
      "/api/items?view=inbox&limit=50&offset=0",
    );
    expect(itemsQuery({ view: "kept", q: "rag agents", action: "build", minRelevance: 2 }, 50)).toBe(
      "/api/items?view=kept&limit=50&offset=50&q=rag+agents&action=build&min_relevance=2",
    );
  });
});
