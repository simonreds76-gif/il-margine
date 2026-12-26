export type ImageKind = "player" | "club" | "league";
export type ImageQuery = { kind: ImageKind; id: string; size: number };
export type ImageMeta = {
  blocked: boolean;
  saved: boolean;
  version: string | null;
  on_demand?: boolean;
  label?: string;
};
const ids = {
  player: /^IMP-\d{6}$/,
  club: /^IMC-\d{5}$/,
  league: /^IML-\d{4}$/,
};

export function imageKindForId(id: unknown): ImageKind | null {
  if (typeof id !== "string") return null;
  for (const kind of ["player", "club", "league"] as const) {
    if (ids[kind].test(id)) return kind;
  }
  return null;
}

export function imageParams(
  kind: string,
  id: string,
  size: string,
): ImageQuery | null {
  if (kind !== "player" && kind !== "club" && kind !== "league") return null;
  const sizes = kind === "player" ? ["96", "256"] : ["64", "128"];
  return imageKindForId(id) === kind && sizes.includes(size)
    ? { kind, id, size: Number(size) }
    : null;
}

export function isIdentityImage(
  src: string | null | undefined,
  kind: ImageKind,
) {
  const match =
    /^\/api\/img\/(player|club|league)\/([^/]+)\/(\d+)\?v=(1|[a-f0-9]{12})$/.exec(
      src ?? "",
    );
  return (
    !!match && match[1] === kind && !!imageParams(match[1], match[2], match[3])
  );
}

export function clubInitials(name: string) {
  return name
    .split(/\s+/u)
    .flatMap((word) => word.match(/^\p{L}/u)?.[0] ?? [])
    .slice(0, 3)
    .join("")
    .toUpperCase();
}
