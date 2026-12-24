import { redirect } from "next/navigation";

/** Skyline v1 stopped on 24 December 2026. Its place in Monitor is now the Air Control paper record. */
export default function SkylinePage() {
  redirect("/admin/models#family-air-control");
}
