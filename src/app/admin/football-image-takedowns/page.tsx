import { redirect } from "next/navigation";
import { isAdminSession } from "@/lib/admin-auth";
import ImageTakedownForm from "./ImageTakedownForm";

export const dynamic = "force-dynamic";
export const metadata = { title: "Football image takedowns", robots: { index: false, follow: false } };

export default async function FootballImageTakedownsPage() {
  if (!await isAdminSession()) redirect("/admin");
  return (
    <main className="min-h-screen bg-[#0f1117] px-4 py-8 text-slate-100">
      <div className="mx-auto max-w-xl">
        <a href="/admin" className="text-sm text-emerald-300 underline">Back to Admin</a>
        <h1 className="mb-3 mt-5 text-3xl font-bold">Football image takedowns</h1>
        <p className="mb-6 text-sm leading-relaxed text-slate-300">
          Block the image for one player, club or league by canonical ID. The site will serve a placeholder.
        </p>
        <ImageTakedownForm />
      </div>
    </main>
  );
}
