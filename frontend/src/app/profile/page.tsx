import { redirect } from "next/navigation";
import { Suspense } from "react";
import { ProfileForm } from "@/components/auth/profile-form";
import { Nav } from "@/components/nav";
import { currentUser } from "@/lib/server";

async function Gate() {
  const user = await currentUser();
  if (!user) redirect("/login");
  return <ProfileForm user={user} />;
}

export default function ProfilePage() {
  return (
    <>
      <Nav />
      <main className="flex flex-1 justify-center p-4">
        <Suspense fallback={null}>
          <Gate />
        </Suspense>
      </main>
    </>
  );
}
