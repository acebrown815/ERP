import { redirect } from "next/navigation";

/** The team's reports moved to /weekly-report (the "My team" view); old links and notifications still land there. */
export default async function TeamReportsPage({ searchParams }: { searchParams: Promise<{ week?: string }> }) {
  const { week } = await searchParams;
  redirect(`/weekly-report?view=team${week ? `&week=${encodeURIComponent(week)}` : ""}`);
}
