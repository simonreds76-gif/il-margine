import { NextResponse } from "next/server";
import { cookies } from "next/headers";

import { ADMIN_COOKIE, isAdminSession } from "@/lib/admin-auth";
import { ADMIN_LOGIN_DAYS, makeAdminToken } from "@/lib/admin-token";

const ADMIN_PASSWORD = process.env.ADMIN_PASSWORD;

/** Is this browser still signed in? The Admin page asks, because a login ends after 30 days. */
export async function GET() {
  return NextResponse.json({ ok: await isAdminSession() }, { headers: { "Cache-Control": "private, no-store" } });
}

export async function POST(req: Request) {
  if (!ADMIN_PASSWORD) {
    return NextResponse.json({ error: "Admin not configured" }, { status: 500 });
  }
  const { password } = (await req.json()) as { password?: string };
  if (password !== ADMIN_PASSWORD) {
    return NextResponse.json({ error: "Wrong password" }, { status: 401 });
  }
  const cookieStore = await cookies();
  cookieStore.set(ADMIN_COOKIE, makeAdminToken(ADMIN_PASSWORD), {
    httpOnly: true,
    secure: process.env.NODE_ENV === "production",
    sameSite: "lax",
    maxAge: ADMIN_LOGIN_DAYS * 24 * 60 * 60,
    path: "/",
  });
  return NextResponse.json({ ok: true });
}
