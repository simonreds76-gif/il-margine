import portraits from "../../public/manager-atlas/portraits.json";

const credited = new Set(Object.values(portraits).map(photo => photo.file));
export function managerPhoto(src: string | null | undefined) {
  return src && credited.has(src) ? src : null;
}
