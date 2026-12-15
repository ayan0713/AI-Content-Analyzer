import type { Filters, Item, ItemPage, ItemPatch, Stats } from "./types";

export const PAGE_SIZE = 50;

export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, {
    ...init,
    headers: { Accept: "application/json", ...(init?.body ? { "Content-Type": "application/json" } : {}) },
  });
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const body: unknown = await res.json();
      if (body && typeof body === "object" && "detail" in body) {
        detail = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
      }
    } catch {
      // keep statusText
    }
    throw new ApiError(res.status, detail || `HTTP ${res.status}`);
  }
  return (await res.json()) as T;
}

export function itemsQuery(filters: Filters, offset = 0): string {
  const params = new URLSearchParams({ view: filters.view, limit: String(PAGE_SIZE), offset: String(offset) });
  const q = filters.q.trim();
  if (q) params.set("q", q);
  if (filters.action) params.set("action", filters.action);
  if (filters.minRelevance !== null) params.set("min_relevance", String(filters.minRelevance));
  return `/api/items?${params.toString()}`;
}

export function listItems(filters: Filters, offset = 0): Promise<ItemPage> {
  return request<ItemPage>(itemsQuery(filters, offset));
}

export function updateItem(id: number, patch: ItemPatch): Promise<Item> {
  return request<Item>(`/api/items/${id}`, { method: "PATCH", body: JSON.stringify(patch) });
}

export function getStats(): Promise<Stats> {
  return request<Stats>("/api/stats");
}
