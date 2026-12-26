import portraits from "../../public/manager-atlas/portraits.json";

const credited = new Set(Object.values(portraits).map(photo => photo.file));
const byId = new Map(Object.entries(portraits).map(([id, photo]) => [id, photo.file]));
export function managerPhoto(src: string | null | undefined, managerId?: string | null) {
  return src && credited.has(src) ? src : (managerId && byId.get(managerId)) || null;
}
