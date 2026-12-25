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
    <nav className="flex items-center gap-4 border-b border-orange-100 bg-white/80 px-4 py-2.5 text-sm backdrop-blur">
      <Link href="/" className="flex items-center gap-1.5 font-bold">
        <span aria-hidden>🍜</span>
        <span className="bg-gradient-to-r from-orange-600 to-rose-600 bg-clip-text text-transparent">Twiggy Genie</span>
      </Link>
      <Link href="/profile" className="text-muted-foreground hover:text-foreground">Profile</Link>
      <Button size="sm" variant="ghost" className="ml-auto" onClick={logout}>Log out</Button>
    </nav>
  );
}
