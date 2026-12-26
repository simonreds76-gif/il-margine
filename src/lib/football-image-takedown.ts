import { imageKindForId } from "./identity-image-params";

export function footballImageTag(id: string) {
  if (!imageKindForId(id)) throw Error("Invalid canonical football image ID");
  return "football-image-" + id;
}

type TakedownServices = {
  block: (id: string) => Promise<void>;
  purge: (tag: string) => Promise<void>;
  remove: (id: string) => Promise<void>;
};

export async function takeDownImage(id: string, services: TakedownServices) {
  const tag = footballImageTag(id);
  await services.block(id);
  const [purge, removal] = await Promise.allSettled([
    Promise.resolve().then(() => services.purge(tag)),
    Promise.resolve().then(() => services.remove(id)),
  ]);
  return {
    blocked: true,
    purged: purge.status === "fulfilled",
    removed: removal.status === "fulfilled",
  };
}
