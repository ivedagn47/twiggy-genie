import { describe, expect, it } from "vitest";
import type { Cart, GenieEvent } from "@/lib/genie/events";
import { chatReducer, initialState, summariseArgs, type ChatState } from "@/lib/genie/reducer";
import { parseBlock } from "@/lib/genie/sse";

const cart = { items: [{ dish_id: "D0001", name: "Paneer", quantity: 1, line_total: 343 }], subtotal: 343 } as unknown as Cart;

function run(events: (GenieEvent | { type: "send"; text: string })[], from: ChatState = initialState) {
  return events.reduce(chatReducer, from);
}

describe("chatReducer", () => {
  it("streams text into a new assistant message", () => {
    const s = run([
      { type: "send", text: "hi" },
      { type: "thread", thread_id: "t1" },
      { type: "text", delta: "Hel" },
      { type: "text", delta: "lo" },
    ]);
    expect(s.threadId).toBe("t1");
    expect(s.streaming).toBe(true);
    expect(s.messages.map((m) => [m.role, m.text])).toEqual([["user", "hi"], ["assistant", "Hello"]]);
  });

  it("tracks tool calls by id and their result status", () => {
    const s = run([
      { type: "send", text: "x" },
      { type: "tool_call", id: "a", name: "search_restaurants", args: { q: "dosa" } },
      { type: "tool_call", id: "b", name: "add_to_cart", args: { dish_id: "D0010" } },
      { type: "tool_result", id: "a", name: "search_restaurants", ok: true },
      { type: "tool_result", id: "b", name: "add_to_cart", ok: false, code: "ALLERGEN_CONFLICT" },
    ]);
    expect(s.messages[1].tools.map((t) => [t.name, t.status, t.code])).toEqual([
      ["search_restaurants", "ok", undefined],
      ["add_to_cart", "error", "ALLERGEN_CONFLICT"],
    ]);
  });

  it("keeps cart, preview and pending confirmation for the panel", () => {
    const preview = { confirmation_id: "c1", total: 343, eta_minutes: 31 };
    const s = run([
      { type: "send", text: "order" },
      { type: "cart_updated", cart },
      { type: "tool_result", id: "p", name: "preview_order", ok: true, result: preview },
      { type: "awaiting_confirmation", kind: "confirm_order", total: 343, confirmation_id: "c1" },
      { type: "done", outcome: "preview", tool_calls: 3, latency_ms: 900, input_tokens: 1, output_tokens: 1 },
    ]);
    expect(s.cart).toBe(cart);
    expect(s.preview?.confirmation_id).toBe("c1");
    expect(s.awaiting).toEqual({ kind: "confirm_order", total: 343, confirmation_id: "c1" });
    expect(s.streaming).toBe(false);
  });

  it("an edit to the cart drops the stale preview; sending clears the pending question", () => {
    let s = run([
      { type: "send", text: "order" },
      { type: "tool_result", id: "p", name: "preview_order", ok: true, result: { confirmation_id: "c1" } },
      { type: "awaiting_confirmation", kind: "confirm_order", total: 1, confirmation_id: "c1" },
    ]);
    s = run([{ type: "send", text: "make it two" }], s);
    expect(s.awaiting).toBeNull();
    s = run([{ type: "tool_result", id: "u", name: "update_cart_item", ok: true }], s);
    expect(s.preview).toBeNull();
  });

  it("placing clears the preview and records the order", () => {
    const s = run([
      { type: "send", text: "Confirm" },
      { type: "tool_result", id: "x", name: "place_order", ok: true, result: { id: "order-123" } },
      { type: "done", outcome: "placed", tool_calls: 2, latency_ms: 1, input_tokens: 0, output_tokens: 0 },
    ]);
    expect(s.preview).toBeNull();
    expect(s.placedOrderId).toBe("order-123");
  });

  it("shows errors on the reply", () => {
    const s = run([{ type: "send", text: "x" }, { type: "error", message: "Genie ran into a problem." }]);
    expect(s.messages[1].error).toBe("Genie ran into a problem.");
  });
});

describe("SSE parsing and arg summary", () => {
  it("parses an event block and adds the event name as type", () => {
    expect(parseBlock('event: thread\ndata: {"thread_id": "t1"}')).toEqual({ type: "thread", thread_id: "t1" });
    expect(parseBlock(": ping")).toBeNull();
  });

  it("summarises args, skipping empty values and truncating", () => {
    expect(summariseArgs({ q: "dosa", max_price: 300, allergens: [], diet: null })).toBe("q: dosa · max_price: 300");
    expect(summariseArgs({ q: "x".repeat(200) }, 20)).toHaveLength(20);
  });
});
