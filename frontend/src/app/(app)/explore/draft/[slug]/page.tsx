import type { Metadata } from "next";

import { CareerDraftView } from "@/components/careers/CareerDraftView";

export const metadata: Metadata = { title: "Career draft (not yet checked)" };

export default async function CareerDraftPage({ params }: { params: Promise<{ slug: string }> }) {
  const { slug } = await params;

  return <CareerDraftView slug={slug} />;
}
