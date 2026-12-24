import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it } from "vitest";
import { ToolTrace } from "@/components/chat/tool-trace";
import { MessageText } from "@/components/chat/message-text";
import type { ToolCall } from "@/lib/genie/reducer";

afterEach(cleanup);

const tools: ToolCall[] = [
  { id: "1", name: "search_restaurants", args: { q: "paneer", max_price: 300 }, status: "ok" },
  { id: "2", name: "add_to_cart", args: { dish_id: "D0010" }, status: "error", code: "ALLERGEN_CONFLICT" },
  { id: "3", name: "view_cart", args: {}, status: "running" },
];

describe("ToolTrace", () => {
  it("is collapsed with a count, and expands to name, args and status", async () => {
    render(<ToolTrace tools={tools} />);
    const trigger = screen.getByRole("button", { name: /3 tool calls · 1 failed/ });
    expect(screen.queryByText("search_restaurants")).toBeNull();
    await userEvent.click(trigger);
    const rows = screen.getAllByTestId("tool-row");
    expect(rows).toHaveLength(3);
    expect(rows[0].textContent).toContain("search_restaurants");
    expect(rows[0].textContent).toContain("q: paneer · max_price: 300");
    expect(rows[1].textContent).toContain("ALLERGEN_CONFLICT");
    expect(rows[2].textContent).toContain("running");
  });

  it("renders nothing without tool calls", () => {
    const { container } = render(<ToolTrace tools={[]} />);
    expect(container.innerHTML).toBe("");
  });
});

describe("MessageText", () => {
  it("never renders raw HTML or live links from model text", () => {
    const { container } = render(
      <MessageText text={'**Paneer** <img src=x onerror="alert(1)"><script>alert(1)</script> [pay](https://evil.example)'} />,
    );
    expect(container.querySelector("strong")?.textContent).toBe("Paneer");
    expect(container.querySelector("img, script, a")).toBeNull();
    expect(container.textContent).toContain("pay");
  });
});
