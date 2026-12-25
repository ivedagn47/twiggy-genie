"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ALLERGENS, api, CITIES, DIETS } from "@/lib/api/client";

const selectClass = "h-9 w-full rounded-md border bg-transparent px-2 text-sm";

export function AuthForm() {
  const router = useRouter();
  const [mode, setMode] = useState<"login" | "signup">("login");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function onSubmit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    const body =
      mode === "login"
        ? { email: f.get("email"), password: f.get("password") }
        : {
            email: f.get("email"),
            password: f.get("password"),
            name: f.get("name") || null,
            address: f.get("address") || null,
            city: f.get("city"),
            diet: f.get("diet"),
            allergens: f.getAll("allergens"),
            budget: f.get("budget") ? Number(f.get("budget")) : null,
          };
    setBusy(true);
    setError(null);
    try {
      await api(`/api/auth/${mode}`, { method: "POST", body });
      localStorage.removeItem("genie.thread");
      router.replace("/");
      router.refresh();
    } catch (err) {
      setError((err as Error).message);
      setBusy(false);
    }
  }

  return (
    <Card className="w-full max-w-md border-orange-100 shadow-lg">
      <CardHeader className="text-center">
        <div className="text-4xl" aria-hidden>🧞</div>
        <CardTitle className="bg-gradient-to-r from-orange-600 to-rose-600 bg-clip-text text-2xl text-transparent">
          {mode === "login" ? "Welcome back" : "Join Twiggy Genie"}
        </CardTitle>
        <p className="text-sm text-muted-foreground">Order food just by chatting.</p>
      </CardHeader>
      <CardContent>
        <form className="space-y-3" onSubmit={onSubmit}>
          <div className="space-y-1">
            <Label htmlFor="email">Email</Label>
            <Input id="email" name="email" type="email" required autoComplete="email" />
          </div>
          <div className="space-y-1">
            <Label htmlFor="password">Password</Label>
            <Input id="password" name="password" type="password" required minLength={8}
              autoComplete={mode === "login" ? "current-password" : "new-password"} />
          </div>
          {mode === "signup" && (
            <>
              <div className="space-y-1">
                <Label htmlFor="name">Name</Label>
                <Input id="name" name="name" />
              </div>
              <div className="space-y-1">
                <Label htmlFor="address">Delivery address</Label>
                <Input id="address" name="address" />
              </div>
              <div className="grid grid-cols-2 gap-3">
                <div className="space-y-1">
                  <Label htmlFor="city">City</Label>
                  <select id="city" name="city" className={selectClass} defaultValue="Bengaluru">
                    {CITIES.map((c) => <option key={c}>{c}</option>)}
                  </select>
                </div>
                <div className="space-y-1">
                  <Label htmlFor="diet">Diet</Label>
                  <select id="diet" name="diet" className={selectClass} defaultValue="veg">
                    {DIETS.map((d) => <option key={d}>{d}</option>)}
                  </select>
                </div>
              </div>
              <fieldset className="space-y-1">
                <legend className="text-sm font-medium">Allergies</legend>
                <div className="flex flex-wrap gap-3 text-sm">
                  {ALLERGENS.map((a) => (
                    <label key={a} className="flex items-center gap-1">
                      <input type="checkbox" name="allergens" value={a} /> {a.replace("_", " ")}
                    </label>
                  ))}
                </div>
              </fieldset>
              <div className="space-y-1">
                <Label htmlFor="budget">Usual budget per order (₹)</Label>
                <Input id="budget" name="budget" type="number" min={0} />
              </div>
            </>
          )}
          {error && <p className="text-sm text-destructive" role="alert">{error}</p>}
          <Button
            type="submit"
            className="w-full bg-gradient-to-r from-orange-500 to-rose-500 text-white hover:opacity-90"
            disabled={busy}
          >
            {mode === "login" ? "Log in" : "Sign up"}
          </Button>
          <button type="button" className="w-full text-sm text-muted-foreground underline"
            onClick={() => { setMode(mode === "login" ? "signup" : "login"); setError(null); }}>
            {mode === "login" ? "New here? Create an account" : "Have an account? Log in"}
          </button>
        </form>
      </CardContent>
    </Card>
  );
}
