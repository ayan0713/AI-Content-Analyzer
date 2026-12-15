import type { Item } from "./types";

let nextId = 1;

/** Invented data only: this repo is public. */
export function makeItem(overrides: Partial<Item> = {}): Item {
  const id = nextId++;
  return {
    id,
    platform: "instagram",
    canonical_url: `https://www.instagram.com/reel/FAKE${id}/`,
    item_type: "reel",
    author_username: `creator_${id}`,
    author_name: null,
    caption: `Invented caption ${id}`,
    hashtags: [],
    summary: `Invented summary ${id}`,
    topics: ["agents"],
    relevance: 2,
    suggested_action: "learn",
    content_availability: "rich",
    processing_status: "processed",
    triage_status: "inbox",
    snoozed_until: null,
    user_note: null,
    expires_on: null,
    expires_on_source: null,
    expires_on_confidence: null,
    published_at: "2026-11-01T12:00:00Z",
    last_saved_at: "2026-11-02T12:00:00Z",
    ...overrides,
  };
}
