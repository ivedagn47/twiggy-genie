import type { Awaiting, Cart, GenieEvent, Preview } from "./events";

export type ToolStatus = "running" | "ok" | "error";

export interface ToolCall {
  id: string;
  name: string;
  args: Record<string, unknown>;
  status: ToolStatus;
  code?: string | null;
}

/** A dish Genie found that the user may order, shown as a clickable card. */
export interface Message {
  id: string;
  role: "user" | "assistant";
  text: string;
  tools: ToolCall[];
  /** Streamed in this session (typed out); false for messages restored from history. */
  live?: boolean;
  error?: string;
}

export interface RunStats {
  outcome: string;
  tool_calls: number;
  latency_ms: number;
}

export interface ChatState {
  threadId: string | null;
  messages: Message[];
  cart: Cart | null;
  /** The latest order preview, until it is placed, declined or the cart changes. */
  preview: Preview | null;
  /** What Genie is paused on; the Confirm / Decline buttons answer it. */
  awaiting: Awaiting | null;
  /** The order id of the last placed order, shown in the cart panel. */
  placedOrderId: string | null;
  streaming: boolean;
  /** What Genie is doing right now ("Searching restaurants…"), while a reply streams. */
  status: string | null;
  lastRun: RunStats | null;
}

export type Action =
  | { type: "send"; text: string }
  | { type: "history"; threadId: string; messages: { role: "user" | "assistant"; text: string }[]; awaiting: Awaiting | null }
  | { type: "cart"; cart: Cart | null }
  | { type: "failed"; message: string }
  | { type: "reset" }
  | { type: "stream_end" }
  | GenieEvent;

export const initialState: ChatState = {
  threadId: null,
  messages: [],
  cart: null,
  preview: null,
  awaiting: null,
  placedOrderId: null,
  streaming: false,
  status: null,
  lastRun: null,
};

let seq = 0;
const nextId = () => `m${++seq}`;

/** Apply fn to the assistant message being streamed (the last one). */
function onLast(state: ChatState, fn: (m: Message) => Message): ChatState {
  const last = state.messages.at(-1);
  if (!last || last.role !== "assistant") return state;
  return { ...state, messages: [...state.messages.slice(0, -1), fn(last)] };
}

const CART_CHANGING = new Set(["add_to_cart", "update_cart_item", "clear_cart"]);

/** One reducer over every chat action and stream event. Display state only: no rule here
 * decides what may be ordered; the server enforces all of that. */
export function chatReducer(state: ChatState, action: Action): ChatState {
  switch (action.type) {
    case "send":
      return {
        ...state,
        streaming: true,
        status: null,
        awaiting: null,
        messages: [
          ...state.messages,
          { id: nextId(), role: "user", text: action.text, tools: [] },
          { id: nextId(), role: "assistant", text: "", tools: [], live: true },
        ],
      };
    case "history":
      return {
        ...state,
        threadId: action.threadId,
        awaiting: action.awaiting,
        messages: action.messages.map((m) => ({ id: nextId(), ...m, tools: [] })),
      };
    case "cart":
      return { ...state, cart: action.cart };
    case "reset":
      return { ...initialState, cart: state.cart };
    case "stream_end":
      return { ...state, streaming: false, status: null };
    case "status":
      return { ...state, status: action.text };
    case "failed":
      return {
        ...onLast(state, (m) => ({ ...m, error: action.message })),
        streaming: false,
        status: null,
      };
    case "thread":
      return { ...state, threadId: action.thread_id };
    case "text":
      return onLast(state, (m) => ({ ...m, text: m.text + action.delta }));
    case "tool_call":
      return onLast(state, (m) => ({
        ...m,
        tools: [...m.tools, { id: action.id, name: action.name, args: action.args, status: "running" }],
      }));
    case "tool_result": {
      const next = onLast(state, (m) => ({
        ...m,
        tools: m.tools.map((t) =>
          t.id === action.id ? { ...t, status: action.ok ? "ok" : "error", code: action.code } : t,
        ),
      }));
      if (!action.ok) return next;
      if (action.name === "preview_order") {
        return { ...next, preview: action.result as Preview, placedOrderId: null };
      }
      if (action.name === "place_order") {
        const order = action.result as { id?: string } | undefined;
        return { ...next, preview: null, placedOrderId: order?.id ?? null };
      }
      if (CART_CHANGING.has(action.name)) return { ...next, preview: null };
      return next;
    }
    case "cart_updated":
      return { ...state, cart: action.cart };
    case "awaiting_confirmation": {
      const awaiting: Record<string, unknown> = { ...action };
      delete awaiting.type;
      return { ...state, awaiting: awaiting as unknown as Awaiting };
    }
    case "error":
      return onLast(state, (m) => ({ ...m, error: action.message }));
    case "done":
      return {
        ...state,
        streaming: false,
        status: null,
        // A declined or placed preview is finished; anything else keeps the last one visible.
        preview: action.outcome === "declined" || action.outcome === "placed" ? null : state.preview,
        lastRun: { outcome: action.outcome, tool_calls: action.tool_calls, latency_ms: action.latency_ms },
      };
    default:
      return state;
  }
}

/** A short one-line summary of tool arguments for the trace, e.g. `q: masala dosa · max_price: 300`. */
export function summariseArgs(args: Record<string, unknown>, max = 80): string {
  const parts = Object.entries(args)
    .filter(([, v]) => v !== null && v !== undefined && v !== "" && !(Array.isArray(v) && !v.length))
    .map(([k, v]) => `${k}: ${Array.isArray(v) ? v.join(", ") : typeof v === "object" ? "{…}" : String(v)}`);
  const s = parts.join(" · ");
  return s.length > max ? `${s.slice(0, max - 1)}…` : s;
}
