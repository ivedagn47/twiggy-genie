import { redirect } from "next/navigation";
import { Suspense } from "react";
import { Chat } from "@/components/chat/chat";
import { Nav } from "@/components/nav";
import { currentUser } from "@/lib/server";

async function Gate() {
  const user = await currentUser();
  if (!user) redirect("/login");
  return <Chat userName={user.name} />;
}

export default function Home() {
  return (
    <>
      <Nav />
      <Suspense fallback={<p className="p-6 text-sm text-muted-foreground">Loading…</p>}>
        <Gate />
      </Suspense>
    </>
  );
}
