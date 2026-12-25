"use client";

import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ALLERGENS, api, CITIES, DIETS } from "@/lib/api/client";
import type { User } from "@/lib/api/types";

const selectClass = "h-9 w-full rounded-md border bg-transparent px-2 text-sm";

export function ProfileForm({ user: initial }: { user: User }) {
  const [user, setUser] = useState(initial);
  const [status, setStatus] = useState<{ ok: boolean; text: string } | null>(null);

  async function onSubmit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    try {
      const updated = await api<User>("/api/auth/me", {
        method: "PATCH",
        body: {
          name: f.get("name") || null,
          address: f.get("address") || null,
          city: f.get("city"),
          diet: f.get("diet"),
          allergens: f.getAll("allergens"),
          budget: f.get("budget") ? Number(f.get("budget")) : null,
        },
      });
      setUser(updated);
      setStatus({ ok: true, text: "Saved. Genie uses this from your next message." });
    } catch (err) {
      setStatus({ ok: false, text: (err as Error).message });
    }
  }

  return (
    <Card className="w-full max-w-lg border-orange-100 shadow-sm">
      <CardHeader>
        <CardTitle>Profile</CardTitle>
        {user.email && <p className="text-sm text-muted-foreground">{user.email}</p>}
      </CardHeader>
      <CardContent>
        <form className="space-y-3" onSubmit={onSubmit} key={user.id + JSON.stringify(user)}>
          <div className="space-y-1">
            <Label htmlFor="name">Name</Label>
            <Input id="name" name="name" defaultValue={user.name ?? ""} />
          </div>
          <div className="space-y-1">
            <Label htmlFor="address">Delivery address</Label>
            <Input id="address" name="address" defaultValue={user.address ?? ""} />
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div className="space-y-1">
              <Label htmlFor="city">City</Label>
              <select id="city" name="city" className={selectClass} defaultValue={user.city ?? "Bengaluru"}>
                {CITIES.map((c) => <option key={c}>{c}</option>)}
              </select>
            </div>
            <div className="space-y-1">
              <Label htmlFor="diet">Diet</Label>
              <select id="diet" name="diet" className={selectClass} defaultValue={user.diet}>
                {DIETS.map((d) => <option key={d}>{d}</option>)}
              </select>
            </div>
          </div>
          <fieldset className="space-y-1">
            <legend className="text-sm font-medium">Allergies</legend>
            <div className="flex flex-wrap gap-3 text-sm">
              {ALLERGENS.map((a) => (
                <label key={a} className="flex items-center gap-1">
                  <input type="checkbox" name="allergens" value={a} defaultChecked={user.allergens.includes(a)} />{" "}
                  {a.replace("_", " ")}
                </label>
              ))}
            </div>
          </fieldset>
          <div className="space-y-1">
            <Label htmlFor="budget">Usual budget per order (₹)</Label>
            <Input id="budget" name="budget" type="number" min={0} defaultValue={user.budget ?? ""} />
          </div>
          {status && (
            <p className={status.ok ? "text-sm text-emerald-700" : "text-sm text-destructive"} role="status">
              {status.text}
            </p>
          )}
          <Button type="submit" className="bg-gradient-to-r from-orange-500 to-rose-500 text-white hover:opacity-90">
            Save
          </Button>
        </form>
      </CardContent>
    </Card>
  );
}
