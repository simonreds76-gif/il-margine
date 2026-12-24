import "server-only";
import { cache } from "react";
import { emptyBoard, isDailyBoard } from "@/components/fair-odds-lab/daily-board-data";

const publicBase = "https://jsuu8rjgs8aaukun.public.blob.vercel-storage.com/fair-odds-lab/";

export function labArtifactUrl(filename: string) {
  try { return new URL(filename, process.env.FAIR_ODDS_LAB_ARTIFACT_URL?.trim() || publicBase).toString(); }
  catch { return new URL(filename, publicBase).toString(); }
}

export const labBoardUrl = () => process.env.FAIR_ODDS_LAB_BOARD_URL?.trim() || labArtifactUrl("daily-board.json");

// Next rebuilds a page as often as its fastest read. A page that can wait slows its own reads before the first one.
const pace = cache(() => ({ revalidate: 600 }));
export function slowLabReads(seconds: number) { pace().revalidate = Math.max(600, seconds); }

export async function readLabArtifact(url: string): Promise<unknown> {
  try {
    const response = await fetch(url, { next: { revalidate: pace().revalidate }, signal: AbortSignal.timeout(6000) });
    return response.ok ? await response.json() : null;
  } catch { return null; }
}

export async function readLabBoard() {
  const board = await readLabArtifact(labBoardUrl());
  return isDailyBoard(board) ? board : emptyBoard;
}
