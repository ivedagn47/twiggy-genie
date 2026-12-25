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
import { TypedText } from "./typed-text";
import { StepsLine } from "./steps-line";

const THREAD_KEY = "genie.thread";

const SUGGESTIONS = [
  "Something spicy under ₹300 in 30 minutes",
  "A light veg lunch",
  "Dessert under ₹150",
];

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

  const ask = (text: string) => {
    if (state.streaming) return;
    void send(text, { message: text });
  };

  const newChat = () => {
    localStorage.removeItem(THREAD_KEY);
    dispatch({ type: "reset" });
  };

  const lastId = state.messages.at(-1)?.id;
  return (
    <div className="mx-auto grid w-full max-w-6xl flex-1 gap-6 p-4 md:grid-cols-[1fr_340px]">
      <section className="flex min-h-[70vh] flex-col overflow-hidden rounded-2xl border border-orange-100 bg-white/90 shadow-sm backdrop-blur">
        <header className="flex items-center justify-between bg-gradient-to-r from-orange-500 via-rose-500 to-fuchsia-500 px-4 py-3 text-white">
          <div className="flex items-center gap-2">
            <span className="flex size-8 items-center justify-center rounded-full bg-white/20 text-lg" aria-hidden>
              🧞
            </span>
            <div>
              <h1 className="font-semibold leading-tight">Genie</h1>
              <p className="text-xs text-white/80">{state.streaming ? "typing…" : "your food assistant"}</p>
            </div>
          </div>
          <Button
            size="sm"
            variant="ghost"
            onClick={newChat}
            disabled={state.streaming}
            className="text-white hover:bg-white/20 hover:text-white"
          >
            New chat
          </Button>
        </header>
        <div className="flex-1 space-y-5 overflow-y-auto bg-gradient-to-b from-orange-50/60 to-white p-4" aria-live="polite">
          {state.messages.length === 0 && (
            <div className="mx-auto max-w-md py-8 text-center">
              <div className="text-4xl" aria-hidden>🍛</div>
              <p className="mt-2 font-medium">Hi{userName ? ` ${userName}` : ""}! What are you craving?</p>
              <p className="mt-1 text-sm text-muted-foreground">Tell me a dish, a budget or how fast you need it.</p>
              <div className="mt-4 flex flex-wrap justify-center gap-2">
                {SUGGESTIONS.map((q) => (
                  <button
                    key={q}
                    type="button"
                    onClick={() => ask(q)}
                    className="rounded-full border border-orange-200 bg-white px-3 py-1.5 text-sm text-orange-700 shadow-sm transition hover:bg-orange-50"
                  >
                    {q}
                  </button>
                ))}
              </div>
            </div>
          )}
          {state.messages.map((m) =>
            m.role === "user" ? (
              <div key={m.id} className="flex justify-end" data-testid="msg-user">
                <div className="max-w-[80%] whitespace-pre-wrap rounded-2xl rounded-br-sm bg-gradient-to-br from-orange-500 to-rose-500 px-4 py-2 text-sm text-white shadow-sm">
                  {m.text}
                </div>
              </div>
            ) : (
              <div key={m.id} className="flex gap-2" data-testid="msg-assistant">
                <span className="mt-1 flex size-7 shrink-0 items-center justify-center rounded-full bg-orange-100 text-sm" aria-hidden>
                  🧞
                </span>
                <div className="min-w-0 max-w-[90%] flex-1">
                  <div className="rounded-2xl rounded-tl-sm border border-orange-100 bg-white px-4 py-2 shadow-sm">
                    {m.text.trim() && <TypedText text={m.text.trim()} live={!!m.live} />}
                    {state.streaming && m.id === lastId && (
                      <span
                        className={`flex items-center gap-2 text-sm text-orange-700/80 ${m.text.trim() ? "mt-2" : "py-1"}`}
                        aria-label="Genie is thinking"
                        data-testid="status"
                      >
                        <span className="inline-flex gap-1">
                          <span className="size-1.5 animate-bounce rounded-full bg-orange-400" />
                          <span className="size-1.5 animate-bounce rounded-full bg-orange-400 [animation-delay:150ms]" />
                          <span className="size-1.5 animate-bounce rounded-full bg-orange-400 [animation-delay:300ms]" />
                        </span>
                        {state.status ?? "Thinking…"}
                      </span>
                    )}
                    {m.error && <p className="mt-1 text-sm text-destructive">{m.error}</p>}
                  </div>
                  <StepsLine tools={m.tools} />
                </div>
              </div>
            ),
          )}
          <div ref={bottom} />
        </div>
        <form
          className="flex gap-2 border-t border-orange-100 bg-white p-3"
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
            className="min-h-10 resize-none rounded-xl border-orange-200 focus-visible:ring-orange-300"
          />
          <Button
            type="submit"
            disabled={state.streaming || !draft.trim()}
            className="rounded-xl bg-gradient-to-r from-orange-500 to-rose-500 text-white hover:opacity-90"
          >
            Send
          </Button>
        </form>
      </section>
      <aside className="space-y-2">
        <CartPanel
          cart={state.cart}
          preview={state.preview}
          awaiting={state.awaiting}
          placedOrderId={state.placedOrderId}
          busy={state.streaming}
          onAnswer={answer}
        />
        {state.lastRun && (
          <p className="text-xs text-muted-foreground">
            Last reply: {state.lastRun.tool_calls} tool calls · {(state.lastRun.latency_ms / 1000).toFixed(1)} s
          </p>
        )}
      </aside>
    </div>
  );
}
