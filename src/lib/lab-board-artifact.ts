import "server-only";
import { emptyBoard, isDailyBoard } from "@/components/fair-odds-lab/daily-board-data";
// PREVIEW BRANCH ONLY, never released: the board is the bundled file priced by the new goalscorer model.
import previewBoard from "./preview-board-v3.json";

const publicBase = "https://jsuu8rjgs8aaukun.public.blob.vercel-storage.com/fair-odds-lab/";

export function labArtifactUrl(filename: string) {
  try { return new URL(filename, process.env.FAIR_ODDS_LAB_ARTIFACT_URL?.trim() || publicBase).toString(); }
  catch { return new URL(filename, publicBase).toString(); }
}

export const labBoardUrl = () => process.env.FAIR_ODDS_LAB_BOARD_URL?.trim() || labArtifactUrl("daily-board.json");

export async function readLabArtifact(url: string): Promise<unknown> {
  if (url === labBoardUrl()) return previewBoard;
  try {
    const response = await fetch(url, { next: { revalidate: 300 }, signal: AbortSignal.timeout(6000) });
    return response.ok ? await response.json() : null;
  } catch { return null; }
}

export async function readLabBoard() {
  const board = await readLabArtifact(labBoardUrl());
  return isDailyBoard(board) ? board : emptyBoard;
}
