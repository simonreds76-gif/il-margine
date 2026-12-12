import { isIdentityImage } from "@/lib/identity-image-params";
export const savedFootballPhoto = (value?: string | null) =>
  isIdentityImage(value, "player");
