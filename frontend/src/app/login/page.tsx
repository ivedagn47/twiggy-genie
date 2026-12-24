import { redirect } from "next/navigation";
import { Suspense } from "react";
import { AuthForm } from "@/components/auth/auth-form";
import { currentUser } from "@/lib/server";

async function Gate() {
  if (await currentUser()) redirect("/");
  return <AuthForm />;
}

export default function LoginPage() {
  return (
    <main className="flex flex-1 items-center justify-center p-4">
      <Suspense fallback={null}>
        <Gate />
      </Suspense>
    </main>
  );
}
