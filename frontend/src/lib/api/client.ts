/** Browser-side JSON call to the backend through the same-origin /api proxy. */
export async function api<T>(path: string, init?: { method?: string; body?: unknown }): Promise<T> {
  const r = await fetch(path, {
    method: init?.method ?? "GET",
    headers: init?.body ? { "content-type": "application/json" } : undefined,
    body: init?.body ? JSON.stringify(init.body) : undefined,
  });
  if (!r.ok) throw new Error(errorMessage(await r.json().catch(() => null), r.status));
  return (r.status === 204 ? undefined : await r.json()) as T;
}

/** The backend's error shapes: {error: {message}}, {detail: string} or validation {detail: [...]}. */
export function errorMessage(body: unknown, status: number): string {
  const b = body as { error?: { message?: string }; detail?: unknown } | null;
  if (b?.error?.message) return b.error.message;
  if (typeof b?.detail === "string") return b.detail;
  if (Array.isArray(b?.detail)) {
    return b.detail
      .map((d: { loc?: unknown[]; msg?: string }) => `${String(d.loc?.at(-1) ?? "")}: ${d.msg ?? ""}`.replace(/^: /, ""))
      .join("; ");
  }
  return `Request failed (${status})`;
}

/** Form choices only; the backend validates and normalises every value. */
export const CITIES = ["Bengaluru", "Mumbai", "Delhi", "Hyderabad", "Chennai", "Pune"] as const;
export const DIETS = ["veg", "jain", "eggetarian", "nonveg"] as const;
export const ALLERGENS = ["peanut", "tree_nut", "dairy", "gluten", "soy", "egg", "shellfish"] as const;
