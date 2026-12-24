"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { Button } from "@/components/ui/button";

export function Nav() {
  const router = useRouter();
  const logout = async () => {
    await fetch("/api/auth/logout", { method: "POST" });
    localStorage.removeItem("genie.thread");
    router.replace("/login");
    router.refresh();
  };
  return (
    <nav className="flex items-center gap-4 border-b px-4 py-2 text-sm">
      <Link href="/" className="font-semibold">Twiggy Genie</Link>
      <Link href="/profile" className="text-muted-foreground hover:text-foreground">Profile</Link>
      <Button size="sm" variant="ghost" className="ml-auto" onClick={logout}>Log out</Button>
    </nav>
  );
}
