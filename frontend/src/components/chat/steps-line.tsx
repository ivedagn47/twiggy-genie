"use client";

import type { ToolCall } from "@/lib/genie/reducer";

/** Plain-language names for what each MCP tool did. */
const STEP: Record<string, string> = {
  search_restaurants: "Searched",
  get_menu: "Checked a menu",
  add_to_cart: "Added to cart",
  update_cart_item: "Updated cart",
  clear_cart: "Cleared cart",
  view_cart: "Checked cart",
  preview_order: "Prepared preview",
  place_order: "Placed order",
  track_order: "Checked status",
  cancel_order: "Cancelled order",
};

export interface Step {
  label: string;
  count: number;
  failed: number;
}

/** Consecutive calls of the same tool collapse into one step ("Searched ×3"). */
export function toSteps(tools: ToolCall[]): Step[] {
  const steps: Step[] = [];
  for (const t of tools) {
    const label = STEP[t.name] ?? t.name;
    const last = steps.at(-1);
    const failed = t.status === "error" ? 1 : 0;
    if (last && last.label === label) {
      last.count += 1;
      last.failed += failed;
    } else {
      steps.push({ label, count: 1, failed });
    }
  }
  return steps;
}

/** What Genie did, in words, shown as plain labels (no tool names or arguments). */
export function StepsLine({ tools }: { tools: ToolCall[] }) {
  if (!tools.length) return null;
  const steps = toSteps(tools);
  const running = tools.some((t) => t.status === "running");
  return (
    <div className="mt-3 text-xs">
      <div className="flex flex-wrap items-center gap-1.5" aria-label="What Genie did">
        {steps.map((s, i) => (
          <span
            key={i}
            data-testid="step"
            className={
              s.failed === s.count
                ? "rounded-full bg-rose-50 px-2 py-0.5 text-rose-700"
                : "rounded-full bg-violet-50 px-2 py-0.5 text-violet-700"
            }
          >
            {s.label}
            {s.count > 1 ? ` ×${s.count}` : ""}
            {s.failed && s.failed < s.count ? ` (${s.failed} failed)` : ""}
          </span>
        ))}
        {running && <span className="animate-pulse text-muted-foreground">working…</span>}
      </div>
    </div>
  );
}
