"use client";

import { useEffect } from "react";
import { useRouter } from "next/navigation";
import { useAuth } from "@/lib/auth";
import { Spinner } from "@/components/ui";

export default function Home() {
  const { me, loading } = useAuth();
  const router = useRouter();
  useEffect(() => {
    if (loading) return;
    if (!me) router.replace("/login");
    else if (me.memberships.length === 0) router.replace("/onboarding");
    else router.replace("/app");
  }, [me, loading, router]);
  return (
    <main className="flex min-h-screen items-center justify-center">
      <Spinner />
    </main>
  );
}
