import { IdentityMap } from "./identity-map";
import {
  imageParams,
  type ImageQuery,
  type ImageMeta,
} from "./identity-image-params";
export {
  imageParams,
  type ImageQuery,
  type ImageMeta,
  type ImageKind,
} from "./identity-image-params";
export const plural = {
  player: "players",
  club: "clubs",
  league: "leagues",
} as const;
let loaded: IdentityMap | null | undefined;
export function siteIdentities() {
  if (loaded === undefined) {
    try {
      loaded = IdentityMap.load();
    } catch (error) {
      if ((error as NodeJS.ErrnoException).code !== "ENOENT") throw error;
      loaded = null;
    }
  }
  return loaded;
}
export function imageFor(
  q: ImageQuery,
  image: ImageMeta | null = siteIdentities()?.image(plural[q.kind], q.id) ??
    null,
) {
  const fallback = {
    src:
      q.kind === "player"
        ? "/images/placeholder-player.svg"
        : "/images/placeholder-shield.svg",
    placeholder: true,
  };
  if (!imageParams(q.kind, q.id, String(q.size)) || !image || image.blocked)
    return fallback;
  const version = image.saved ? image.version : image.on_demand ? "1" : null;
  if (!version || !(image.saved ? /^[a-f0-9]{12}$/ : /^1$/).test(version))
    return fallback;
  return {
    src: `/api/img/${q.kind}/${q.id}/${q.size}?v=${version}`,
    placeholder: false,
  };
}
