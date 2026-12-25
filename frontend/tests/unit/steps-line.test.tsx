import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { StepsLine, toSteps } from "@/components/chat/steps-line";
import { type ToolCall } from "@/lib/genie/reducer";

afterEach(cleanup);

describe("steps line", () => {
  const tools: ToolCall[] = [
    { id: "1", name: "search_restaurants", args: { q: "dosa" }, status: "ok" },
    { id: "2", name: "search_restaurants", args: { q: "x" }, status: "error", code: "INVALID_ARGUMENT" },
    { id: "3", name: "add_to_cart", args: { dish_id: "D1" }, status: "ok" },
    { id: "4", name: "preview_order", args: {}, status: "ok" },
  ];

  it("describes tools in plain words and collapses repeats", () => {
    expect(toSteps(tools)).toEqual([
      { label: "Searched", count: 2, failed: 1 },
      { label: "Added to cart", count: 1, failed: 0 },
      { label: "Prepared preview", count: 1, failed: 0 },
    ]);
  });

  it("never shows raw tool names or arguments", () => {
    render(<StepsLine tools={tools} />);
    expect(screen.getAllByTestId("step").map((s) => s.textContent)).toEqual([
      "Searched ×2 (1 failed)",
      "Added to cart",
      "Prepared preview",
    ]);
    expect(screen.queryByText("search_restaurants")).toBeNull();
    expect(screen.queryByText(/dosa/)).toBeNull();
  });
});
