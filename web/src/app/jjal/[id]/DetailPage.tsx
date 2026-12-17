"use client";

import { useRouter } from "next/navigation";
import type { ItemDetail } from "@/lib/api";
import { DetailView } from "@/components/DetailView";

export function DetailPage({ detail }: { detail: ItemDetail }) {
  const router = useRouter();
  return <DetailView detail={detail} onOpenRelated={(item) => router.push(`/jjal/${item.id}`)} />;
}
