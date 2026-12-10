import { imageKindForId } from "./identity-image-params";

export function footballImageTag(id: string) {
  return "football-image-" + id;
}

type TakedownServices = {
  block: (id: string) => Promise<void>;
  purge: (tag: string) => Promise<void>;
  remove: (id: string) => Promise<void>;
};

export async function takeDownImage(id: string, services: TakedownServices) {
  if (!imageKindForId(id)) throw Error("Invalid canonical football image ID");
  await services.block(id);
  const [purge, removal] = await Promise.allSettled([
    services.purge(footballImageTag(id)),
    services.remove(id),
  ]);
  return {
    blocked: true,
    purged: purge.status === "fulfilled",
    removed: removal.status === "fulfilled",
  };
}
