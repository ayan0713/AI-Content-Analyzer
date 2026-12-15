// Mirrors src/content_analyzer/api_items.py. Keep the two in step.

export const VIEWS = ["inbox", "kept", "snoozed", "acted_on", "dismissed", "archived", "all"] as const;
export type View = (typeof VIEWS)[number];

export type TriageStatus = Exclude<View, "all">;

export const ACTIONS = ["apply", "build", "learn", "read", "get_link", "none"] as const;
export type SuggestedAction = (typeof ACTIONS)[number];

export interface Item {
  id: number;
  platform: string;
  canonical_url: string;
  item_type: string | null;
  author_username: string | null;
  author_name: string | null;
  caption: string | null;
  hashtags: string[];
  summary: string | null;
  topics: string[];
  relevance: number | null;
  suggested_action: SuggestedAction | null;
  content_availability: "none" | "thin" | "lure" | "rich";
  processing_status: string;
  triage_status: TriageStatus;
  snoozed_until: string | null;
  user_note: string | null;
  expires_on: string | null;
  expires_on_source: string | null;
  expires_on_confidence: string | null;
  published_at: string | null;
  last_saved_at: string | null;
}

export interface ItemPage {
  total: number;
  items: Item[];
}

export interface ItemPatch {
  triage_status?: TriageStatus;
  snoozed_until?: string | null;
  user_note?: string | null;
  expires_on?: string | null;
}

export interface Stats {
  triage: Record<string, number>;
  processing: Record<string, number>;
  availability: Record<string, number>;
  llm_spent_today_usd: string;
}

export interface Filters {
  view: View;
  q: string;
  action: SuggestedAction | "";
  minRelevance: number | null;
}
