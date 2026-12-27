import { redirect } from "next/navigation";
import { preload } from "react-dom";
import { isAdminSession } from "@/lib/admin-auth";
import Desk from "./Board";
import { API, listQuery } from "./query";
import SideDesk from "./SideDesk";

export const dynamic = "force-dynamic";
export const fetchCache = "force-no-store";
export const metadata = {
  title: "Odds Drop Desk",
  robots: { index: false, follow: false, noarchive: true },
};

// The page holds no odds. The desk asks its private route for them, so there
// is one opened file on the server and every request after the first is quick.
export default async function Page({ searchParams }: { searchParams: Promise<{ sport?: string }> }) {
  if (!(await isAdminSession())) redirect("/admin");
  const asked = (await searchParams).sport;
  if (asked === "side") return <SideDesk />;
  const sport = asked === "basketball" ? "basketball" : "football";
  // The browser starts on the list while it is still loading the page's code.
  preload(API + listQuery(sport, "upcoming"), { as: "fetch", crossOrigin: "anonymous" });
  return <Desk key={sport} sport={sport} />;
}
