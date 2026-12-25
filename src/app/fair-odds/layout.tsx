import type { Metadata } from "next";
import { redirect } from "next/navigation";
import { isAdminSession } from "@/lib/admin-auth";

export const metadata: Metadata = { title: "Tennis fair odds", robots: { index: false, follow: false } };

/** A private model page. Visitors use Tennis Matchday. */
export default async function FairOddsLayout({ children }: { children: React.ReactNode }) {
  if (!(await isAdminSession())) redirect("/admin");
  return <>{children}</>;
}
