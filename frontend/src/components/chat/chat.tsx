"use client";

import { useRouter } from "next/navigation";
import { useCallback, useEffect, useReducer, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import type { Cart, ThreadHistory } from "@/lib/api/types";
import type { Awaiting } from "@/lib/genie/events";
import { chatReducer, initialState } from "@/lib/genie/reducer";
import { readSSE } from "@/lib/genie/sse";
import { CartPanel } from "./cart-panel";
import { MessageText } from "./message-text";
import { ToolTrace } from "./tool-trace";

const THREAD_KEY = "genie.thread";

type Body = { message?: string; action?: { type: "confirm" | "decline"; confirmation_id?: string } };

export function Chat({ userName }: { userName: string | null }) {
  const router = useRouter();
  const [state, dispatch] = useReducer(chatReducer, initialState);
  const [draft, setDraft] = useState("");
  const bottom = useRef<HTMLDivElement>(null);

  // Restore the cart and the last conversation (including a pending confirmation) on load.
  useEffect(() => {
    fetch("/api/cart").then(async (r) => r.ok && dispatch({ type: "cart", cart: (await r.json()) as Cart }));
    const thread = localStorage.getItem(THREAD_KEY);
    if (!thread) return;
    fetch(`/api/genie/threads/${thread}`).then(async (r) => {
      if (!r.ok) return localStorage.removeItem(THREAD_KEY);
      const h = (await r.json()) as ThreadHistory;
      dispatch({
        type: "history",
        threadId: h.thread_id,
        messages: h.messages as { role: "user" | "assistant"; text: string }[],
        awaiting: (h.awaiting ?? null) as Awaiting | null,
      });
    });
  }, []);

  useEffect(() => {
    if (state.threadId) localStorage.setItem(THREAD_KEY, state.threadId);
  }, [state.threadId]);

  useEffect(() => {
    bottom.current?.scrollIntoView({ block: "end" });
  }, [state.messages]);

  const send = useCallback(
    async (shown: string, body: Body) => {
      dispatch({ type: "send", text: shown });
      try {
        const r = await fetch("/api/genie/chat", {
          method: "POST",
          headers: { "content-type": "application/json", accept: "text/event-stream" },
          body: JSON.stringify({ ...body, thread_id: state.threadId ?? undefined }),
        });
        if (r.status === 401) return router.replace("/login");
        if (!r.ok || !r.body) {
          const detail = await r.json().catch(() => null);
          return dispatch({ type: "failed", message: detail?.detail ?? `Request failed (${r.status})` });
        }
        for await (const ev of readSSE(r.body)) dispatch(ev);
      } catch {
        dispatch({ type: "failed", message: "Connection lost. Please try again." });
      } finally {
        dispatch({ type: "stream_end" }); // in case the stream ended without a done event
      }
    },
    [state.threadId, router],
  );

  const submit = () => {
    const text = draft.trim();
    if (!text || state.streaming) return;
    setDraft("");
    void send(text, { message: text });
  };

  const answer = (type: "confirm" | "decline") => {
    const a = state.awaiting;
    if (!a || state.streaming) return;
    const confirmation_id = "confirmation_id" in a ? a.confirmation_id : undefined;
    void send(type === "confirm" ? "Confirm" : "No", { action: { type, confirmation_id } });
  };

  const newChat = () => {
    localStorage.removeItem(THREAD_KEY);
    dispatch({ type: "reset" });
  };

  return (
    <div className="mx-auto grid w-full max-w-6xl flex-1 gap-6 p-4 md:grid-cols-[1fr_340px]">
      <section className="flex min-h-[70vh] flex-col rounded-xl border">
        <header className="flex items-center justify-between border-b px-4 py-2">
          <h1 className="font-semibold">Genie</h1>
          <Button size="sm" variant="ghost" onClick={newChat} disabled={state.streaming}>
            New chat
          </Button>
        </header>
        <div className="flex-1 space-y-4 overflow-y-auto p-4" aria-live="polite">
          {state.messages.length === 0 && (
            <p className="text-sm text-muted-foreground">
              Hi{userName ? ` ${userName}` : ""}! Tell me what you feel like eating, e.g. “something spicy under ₹300 in 30 minutes”.
            </p>
          )}
          {state.messages.map((m) => (
            <div key={m.id} className={m.role === "user" ? "flex justify-end" : ""} data-testid={`msg-${m.role}`}>
              <div className={m.role === "user" ? "max-w-[80%] rounded-2xl bg-primary px-4 py-2 text-sm text-primary-foreground whitespace-pre-wrap" : "max-w-[90%]"}>
                {m.role === "user" ? m.text : <MessageText text={m.text} />}
                {m.role === "assistant" && !m.text && state.streaming && m === state.messages.at(-1) && (
                  <span className="text-sm text-muted-foreground">Thinking…</span>
                )}
                {m.error && <p className="mt-1 text-sm text-destructive">{m.error}</p>}
                <ToolTrace tools={m.tools} />
              </div>
            </div>
          ))}
          <div ref={bottom} />
        </div>
        <form
          className="flex gap-2 border-t p-3"
          onSubmit={(e) => {
            e.preventDefault();
            submit();
          }}
        >
          <Textarea
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey) {
                e.preventDefault();
                submit();
              }
            }}
            placeholder={state.awaiting ? "Reply, or use the buttons beside the cart" : "Message Genie"}
            rows={1}
            maxLength={2000}
            aria-label="Message"
            className="min-h-10 resize-none"
          />
          <Button type="submit" disabled={state.streaming || !draft.trim()}>
            Send
          </Button>
        </form>
      </section>
      <aside>
        <CartPanel
          cart={state.cart}
          preview={state.preview}
          awaiting={state.awaiting}
          placedOrderId={state.placedOrderId}
          busy={state.streaming}
          onAnswer={answer}
        />
        {state.lastRun && (
          <p className="mt-2 text-xs text-muted-foreground">
            Last reply: {state.lastRun.tool_calls} tool calls · {(state.lastRun.latency_ms / 1000).toFixed(1)} s
          </p>
        )}
      </aside>
    </div>
  );
}
