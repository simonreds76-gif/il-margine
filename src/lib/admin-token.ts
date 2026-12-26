import { createHmac, timingSafeEqual } from "crypto";

export const ADMIN_LOGIN_DAYS = 30;
const LIFE_MS = ADMIN_LOGIN_DAYS * 24 * 60 * 60 * 1000;

const sign = (password: string, end: number) =>
  createHmac("sha256", password).update(`admin_session:${end}`).digest("base64url");

/** A login that carries its own end date, signed, so the server ends it and not only the browser. */
export function makeAdminToken(password: string, now = Date.now()): string {
  const end = now + LIFE_MS;
  return `${end}.${sign(password, end)}`;
}

export function validAdminToken(password: string | undefined, token: string | undefined, now = Date.now()): boolean {
  const parts = /^(\d{13})\.([\w-]{43})$/.exec(token ?? "");
  if (!password || !parts) return false;
  const end = Number(parts[1]);
  if (end <= now || end > now + LIFE_MS + 60_000) return false;
  return timingSafeEqual(Buffer.from(parts[2]), Buffer.from(sign(password, end)));
}
