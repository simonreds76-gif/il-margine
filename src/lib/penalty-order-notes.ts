import data from "@/data/penalty-order-notes.json";

const notes: Record<string, { order: string[]; text: string }> = data.notes;

/** Why the order is what it is. Nothing once the order has changed, so a note can never argue with the names above it. */
export function penaltyOrderNote(clubUrl: string, order: string[]): string {
  const note = notes[clubUrl];
  return note && note.order.length === order.length && note.order.every((name, i) => name === order[i]) ? note.text : "";
}
