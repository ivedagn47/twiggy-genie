import "server-only";
import { cookies } from "next/headers";
import type { User } from "@/lib/api/types";

const BACKEND_URL = process.env.BACKEND_URL ?? "http://127.0.0.1:8000";
const COOKIE = "twiggy_token";

/** The signed-in user, checked against the backend with the request's cookie; null if none. */
export async function currentUser(): Promise<User | null> {
  const token = (await cookies()).get(COOKIE)?.value;
  if (!token) return null;
  const r = await fetch(`${BACKEND_URL}/api/auth/me`, {
    headers: { cookie: `${COOKIE}=${token}` },
    cache: "no-store",
  });
  return r.ok ? ((await r.json()) as User) : null;
}
