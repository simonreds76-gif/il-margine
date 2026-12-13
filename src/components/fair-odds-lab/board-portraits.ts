import { isIdentityImage } from "../../lib/identity-image-params";
export const savedFootballPhoto = (value?: string | null) =>
  isIdentityImage(value, "player") ||
  /^\/players\/football\/[a-z0-9-]+-[a-f0-9]{12}\.webp$/.test(value ?? "");
