import type { Item, SuggestedAction, View } from "./types";

export const VIEW_LABELS: Record<View, string> = {
  inbox: "Inbox",
  kept: "Kept",
  snoozed: "Snoozed",
  acted_on: "Done",
  dismissed: "Dismissed",
  archived: "Archived",
  all: "All",
};

export const ACTION_LABELS: Record<SuggestedAction, string> = {
  apply: "Apply",
  build: "Build",
  learn: "Learn",
  read: "Read",
  get_link: "Get the link",
  none: "No action",
};

export const RELEVANCE_LABELS = ["Not relevant", "Low", "Medium", "High"] as const;

export function relevanceLabel(relevance: number | null): string {
  if (relevance === null) return "Not analysed yet";
  return RELEVANCE_LABELS[relevance] ?? "Unknown";
}

/** Local calendar date as YYYY-MM-DD (what a date input shows). */
export function localDate(d: Date = new Date()): string {
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}

function dayNumber(isoDate: string): number {
  const [y, m, d] = isoDate.split("-").map(Number);
  return Date.UTC(y ?? 1970, (m ?? 1) - 1, d ?? 1) / 86_400_000;
}

export type Tone = "danger" | "warn" | "neutral" | "muted";

export function deadlineLabel(expiresOn: string | null, today: string = localDate()): { text: string; tone: Tone } | null {
  if (!expiresOn) return null;
  const days = dayNumber(expiresOn) - dayNumber(today);
  if (days < 0) return { text: `Expired ${formatDate(expiresOn)}`, tone: "muted" };
  if (days === 0) return { text: "Due today", tone: "danger" };
  if (days === 1) return { text: "Due tomorrow", tone: "danger" };
  if (days <= 7) return { text: `Due in ${days} days`, tone: "warn" };
  return { text: `Due ${formatDate(expiresOn)}`, tone: "neutral" };
}

export function formatDate(iso: string): string {
  const date = iso.length === 10 ? new Date(`${iso}T12:00:00`) : new Date(iso);
  return date.toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" });
}

export const SNOOZE_PRESETS = [
  { label: "Tomorrow", days: 1 },
  { label: "Next week", days: 7 },
  { label: "Next month", days: 30 },
] as const;

/** 8 AM local time, `days` from now, as an ISO timestamp the API accepts. */
export function snoozeUntil(days: number, now: Date = new Date()): string {
  const d = new Date(now);
  d.setDate(d.getDate() + days);
  d.setHours(8, 0, 0, 0);
  return d.toISOString();
}

export function platformLabel(item: Item): string {
  const platform = item.platform === "x" ? "X" : item.platform.charAt(0).toUpperCase() + item.platform.slice(1);
  return item.item_type ? `${platform} ${item.item_type}` : platform;
}

/** The text to show: the AI summary when there is one, else the caption. */
export function bodyText(item: Item): string {
  return item.summary?.trim() || item.caption?.trim() || "No caption.";
}
