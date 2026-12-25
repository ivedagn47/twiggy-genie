import { act, cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { TypedText } from "@/components/chat/typed-text";
import { chatReducer, initialState } from "@/lib/genie/reducer";

afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

describe("status", () => {
  it("shows the latest step while streaming and clears when done", () => {
    let s = chatReducer(initialState, { type: "send", text: "dosa" });
    s = chatReducer(s, { type: "status", text: "Understanding your request…" });
    s = chatReducer(s, { type: "status", text: "Searching restaurants…" });
    expect(s.status).toBe("Searching restaurants…");
    expect(s.messages[1].live).toBe(true);
    s = chatReducer(s, { type: "done", outcome: "preview", tool_calls: 1, latency_ms: 1, input_tokens: 0, output_tokens: 0 });
    expect(s.status).toBeNull();
  });

  it("restored history is not typed out", () => {
    const s = chatReducer(initialState, {
      type: "history", threadId: "t", awaiting: null, messages: [{ role: "assistant", text: "hi" }],
    });
    expect(s.messages[0].live).toBeFalsy();
  });
});

describe("TypedText", () => {
  it("types a live message out progressively", () => {
    vi.useFakeTimers();
    const text = "Here is your order from Chaat Hub 1, arriving in about 31 minutes.";
    const { container } = render(<TypedText text={text} live />);
    expect(container.textContent).toBe("");
    act(() => vi.advanceTimersByTime(50));
    const partial = container.textContent ?? "";
    expect(partial.length).toBeGreaterThan(0);
    expect(partial.length).toBeLessThan(text.length);
    act(() => vi.advanceTimersByTime(2000));
    expect(container.textContent).toBe(text);
  });

  it("shows a non-live message in full at once", () => {
    render(<TypedText text="Order placed!" live={false} />);
    expect(screen.getByText("Order placed!")).toBeTruthy();
  });
});
