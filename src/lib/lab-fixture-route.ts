import type { BoardFixture } from "@/components/fair-odds-lab/daily-board-data";

function slug(text: string) {
  return text.normalize("NFKD").replace(/[\u0300-\u036f]/g, "").toLowerCase()
    .replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");
}

export function labFixtureSlug(fixture: BoardFixture) {
  return [fixture.date, slug(fixture.league), ...fixture.teams.map(team => slug(team.name))].join("-");
}

export function labFixtureHref(fixture: BoardFixture, side?: number, name?: string) {
  const path = `/fair-odds-lab/match/${labFixtureSlug(fixture)}`;
  return side === undefined || !name ? path : `${path}?${new URLSearchParams({ side: String(side), player: name })}`;
}
