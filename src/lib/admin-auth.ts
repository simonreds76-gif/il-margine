import { cookies } from "next/headers";

import { validAdminToken } from "@/lib/admin-token";

export const ADMIN_COOKIE = "admin_session";

export async function isAdminSession(): Promise<boolean> {
  const cookieStore = await cookies();
  return validAdminToken(process.env.ADMIN_PASSWORD, cookieStore.get(ADMIN_COOKIE)?.value);
}
