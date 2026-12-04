"use client";

import { useEffect } from "react";
import { useRouter } from "next/navigation";
import { useAuth } from "@/lib/auth";
import { Loader } from "@/components/brand";

export default function Home() {
  const { me, loading } = useAuth();
  const router = useRouter();
  useEffect(() => {
    if (loading) return;
    if (!me) router.replace("/login");
    else if (me.memberships.length === 0) router.replace("/onboarding");
    else router.replace("/app");
  }, [me, loading, router]);
  return <Loader />;
}
