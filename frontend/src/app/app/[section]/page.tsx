"use client";

import { notFound, useParams } from "next/navigation";
import { NotImplemented } from "@/components/NotImplemented";
import { navBySlug } from "@/lib/nav";

export default function SectionPage() {
  const { section } = useParams<{ section: string }>();
  const item = navBySlug(section);
  if (!item) notFound();
  return <NotImplemented item={item} />;
}
