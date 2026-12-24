"use client";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardFooter, CardHeader, CardTitle } from "@/components/ui/card";
import type { Awaiting, Cart, Preview } from "@/lib/genie/events";

const inr = (n: number) => `₹${n.toLocaleString("en-IN")}`;

const QUESTION: Record<Awaiting["kind"], string> = {
  confirm_order: "Place this order?",
  confirm_high_value: "Above ₹2,000: confirm again to place it.",
  confirm_switch: "Clear your cart and start one from the new restaurant?",
  confirm_cancel: "Cancel this order?",
};

interface Props {
  cart: Cart | null;
  preview: Preview | null;
  awaiting: Awaiting | null;
  placedOrderId: string | null;
  busy: boolean;
  onAnswer: (type: "confirm" | "decline") => void;
}

/** Live cart, the current preview and the pending confirmation. Display only: totals, ETA and
 * whether a confirmation is needed all come from the server. */
export function CartPanel({ cart, preview, awaiting, placedOrderId, busy, onAnswer }: Props) {
  const items = cart?.items ?? [];
  return (
    <Card className="h-fit" data-testid="cart-panel">
      <CardHeader>
        <CardTitle>Your cart</CardTitle>
        {cart?.restaurant && <p className="text-sm text-muted-foreground">{cart.restaurant.name}</p>}
      </CardHeader>
      <CardContent className="space-y-4 text-sm">
        {items.length === 0 ? (
          <p className="text-muted-foreground">Empty. Ask Genie for something to eat.</p>
        ) : (
          <ul className="space-y-1" aria-label="Cart items">
            {items.map((i) => (
              <li key={i.dish_id} className="flex justify-between gap-2" data-testid="cart-item">
                <span>
                  <span className="tabular-nums">{i.quantity}×</span> {i.name}
                  {!i.allowed && <Badge variant="destructive" className="ml-1">not allowed</Badge>}
                </span>
                <span className="tabular-nums">{inr(i.line_total)}</span>
              </li>
            ))}
          </ul>
        )}
        {cart && items.length > 0 && (
          <dl className="grid grid-cols-2 gap-y-1 border-t pt-3">
            <dt>Subtotal</dt>
            <dd className="text-right tabular-nums" data-testid="cart-total">{inr(cart.subtotal)}</dd>
            {cart.eta_minutes != null && (
              <>
                <dt>ETA</dt>
                <dd className="text-right">{cart.eta_minutes} min</dd>
              </>
            )}
          </dl>
        )}
        {cart?.warnings?.map((w) => (
          <p key={w.code} className="rounded bg-amber-50 px-2 py-1 text-amber-900 dark:bg-amber-950 dark:text-amber-200">
            {w.message}
          </p>
        ))}

        {preview && (
          <section className="space-y-1 rounded-md border p-3" data-testid="preview">
            <h3 className="font-medium">Order preview</h3>
            <p>
              Total <strong className="tabular-nums">{inr(preview.total)}</strong> · arrives in about{" "}
              {preview.eta_minutes} min
            </p>
            {preview.delivery_address && <p className="text-muted-foreground">To {preview.delivery_address}</p>}
            {preview.requires_high_value_ack && <p>Above ₹2,000: you&apos;ll be asked twice.</p>}
          </section>
        )}
        {placedOrderId && !preview && (
          <p className="rounded bg-emerald-50 px-2 py-1 text-emerald-900 dark:bg-emerald-950 dark:text-emerald-200" data-testid="placed">
            Order placed · {placedOrderId.slice(0, 8)}
          </p>
        )}
      </CardContent>
      {awaiting && (
        <CardFooter className="flex-col items-stretch gap-2">
          <p className="text-sm font-medium">{QUESTION[awaiting.kind]}</p>
          <div className="flex gap-2">
            <Button className="flex-1" disabled={busy} onClick={() => onAnswer("confirm")}>
              {awaiting.kind === "confirm_cancel" ? "Yes, cancel" : "Confirm"}
            </Button>
            <Button className="flex-1" variant="outline" disabled={busy} onClick={() => onAnswer("decline")}>
              No
            </Button>
          </div>
        </CardFooter>
      )}
    </Card>
  );
}
