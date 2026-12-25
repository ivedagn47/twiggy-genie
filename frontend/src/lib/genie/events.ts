import type { Cart, Preview } from "@/lib/api/types";

/** Pending question Genie paused on (the payload of an `awaiting_confirmation` event). */
export type Awaiting =
  | { kind: "confirm_order"; total: number; confirmation_id: string }
  | { kind: "confirm_high_value"; total: number; confirmation_id?: string }
  | { kind: "confirm_switch"; dish_id: string }
  | { kind: "confirm_cancel"; order_id: string };

/** Events streamed by POST /api/genie/chat (see backend/app/api/genie.py). */
export type GenieEvent =
  | { type: "thread"; thread_id: string }
  | { type: "text"; delta: string }
  | { type: "status"; text: string }
  | { type: "tool_call"; id: string; name: string; args: Record<string, unknown> }
  | {
      type: "tool_result";
      id: string;
      name: string;
      ok: boolean;
      code?: string | null;
      result?: unknown;
    }
  | { type: "cart_updated"; cart: Cart }
  | ({ type: "awaiting_confirmation" } & Awaiting)
  | { type: "error"; message: string }
  | {
      type: "done";
      outcome: string;
      tool_calls: number;
      latency_ms: number;
      input_tokens: number;
      output_tokens: number;
    };

export type { Cart, Preview };
