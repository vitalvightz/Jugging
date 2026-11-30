import { CoachWorkspace } from "@/components/coach-workspace";
import { notFound } from "next/navigation";

export default async function FighterPage({
  params,
  searchParams,
}: {
  searchParams: Promise<{ view?: string }>;
  params: Promise<{ athleteId: string }>;
}) {
  const { athleteId } = await params;
  if (
    !/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(
      athleteId,
    )
  )
    notFound();
  return <CoachWorkspace fighterId={athleteId} view={(await searchParams).view === "training-history" ? "training-history" : "overview"} />;
}
