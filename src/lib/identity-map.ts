import type { ImageMeta } from "./identity-image-params";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { gunzipSync } from "node:zlib";
import { foldNameText } from "./player-name-matching";

type Kind = "players" | "clubs" | "leagues";
type Status = "confirmed" | "probable" | "review";
type Mode = "confirmed-only" | "live";
type Spell = {club: string; from: string; to: string | null; status: Status};
type Entity = {
  image?: ImageMeta;
  name?: string | null; short_name?: string | null; status: Status; merged_into?: string;
  country?: string | null; current_league?: string | null; leagues_seen?: string[]; clubs?: Spell[];
  ids?: Record<string,{value: string; status: Status}>;
  spellings?: {text: string; source?: string; status: Status; club?: string}[];
};
type Pack = Record<Kind,Record<string,Entity>> & {version: number; atlas_portraits?: Record<string,string|null>; atlas_images?: Record<string,ImageMeta>};
type Query = {kind: Kind; id?: string; name?: string; source_id?: string; source?: string;
  club?: string; date?: string; country?: string; league?: string; leagues?: readonly string[]; mode?: Mode};
type Candidate = {id: string; status: Status; club?: string; display?: boolean; exact?: boolean};
type ScopedHit = {id: string; name: string | null; status: Status; confirmedDisplay: boolean;
  clubs: Set<string>; exact: boolean};
type ArtworkMatch = {id: string; name: string | null; clubs: string[]; exact: boolean};
type Result = {id: string; status: Status; mode: Mode};

const kinds: Kind[] = ["players","clubs","leagues"];
// Both thumbnail sizes were checksum-verified in storage. The published saved version takes precedence.
const verifiedSavedPortraitVersions = new Map([
  ["IMP-020699", "694a9487ccc0"],
  ["IMP-037760", "a1fc513e6dd1"],
]);
const fold = (s?: string | null) => foldNameText(s).toLowerCase().trim().replace(/\s+/gu," ");
const clubKey = (s: string) => (fold(s).replace(/^1\.\s*/,"").match(/[\p{L}\p{N}]+/gu) ?? [])
  .filter(t=>t!=="fc" && t!=="de").join(" ");
function combine(...s: Status[]): Status {
  if (s.some(v => v!=="confirmed" && v!=="probable")) return "review";
  return s.includes("probable") ? "probable" : "confirmed";
}
function dateOK(s?: string): boolean {
  if (!s || !/^\d{4}-\d{2}-\d{2}$/.test(s)) return false;
  const d = new Date(s+"T00:00:00Z");
  return Number.isFinite(d.getTime()) && d.toISOString().slice(0,10)===s;
}

export class IdentityMap {
  private readonly data: Pack;
  private readonly index = new Map<string,Candidate[]>();
  private readonly playerArtworkNames = new Map<string,Candidate[]>();
  constructor(data: Pack) {
    if (data.version!==1) throw new Error("Unsupported identity export");
    this.data=data;
    const add = (key: string, entry: Candidate, index = this.index) => {
      const bucket = index.get(key);
      if (bucket) bucket.push(entry);
      else index.set(key, [entry]);
    };
    const addArtworkName = (name: string, entry: Candidate) => {
      const words = fold(name).split(" ");
      for (let i = 0; i < words.length; i++) {
        add(words.slice(i).join(" "), i === 0 ? {...entry, exact: true} : entry, this.playerArtworkNames);
      }
    };
    for (const kind of kinds) for (const [id,r] of Object.entries(data[kind])) {
      for (const name of [r.name, r.short_name]) {
        if (!name) continue;
        const entry: Candidate = { id, status: "confirmed", display: true };
        add(JSON.stringify([kind, "name", "", fold(name)]), entry);
        if (kind === "players") addArtworkName(name, entry);
      }
      for (const s of r.spellings ?? []) {
        if (s.source) add(JSON.stringify([kind,"name",s.source,fold(s.text)]),{id,status:s.status,club:s.club});
        const entry = { id, status: s.status, club: s.club };
        add(JSON.stringify([kind, "name", "", fold(s.text)]), entry);
        if (kind === "players") addArtworkName(s.text, entry);
      }
      for (const [source,s] of Object.entries(r.ids ?? {}))
        add(JSON.stringify([kind,"source_id",source,s.value]),{id,status:s.status});
    }
    for (const [key,bucket] of this.index) {
      const [kind,field,source,text]=JSON.parse(key);
      if (kind!=="clubs" || field!=="name" || !clubKey(text)) continue;
      for (const c of bucket) add(JSON.stringify([kind,"club_key",source,clubKey(text)]),
        {id:c.id,status:combine("probable",c.status),club:c.club});
    }
  }

  /** Server-side picker only. Never return the underlying records to the browser. */
  pickNames(kind: "clubs" | "players", prefix: string, clubs: string[], date: string) {
    const hits: { id: string; name: string; rank: number }[] = [];
    const key = (s: string) => fold(s).replace(/['’]/gu, "").replace(/[^\p{L}\p{N}]+/gu, " ").trim();
    const q = key(prefix);
    if (q.length < 2 || q.length > 80 || (kind === "players" && (!dateOK(date) || clubs.length !== 2))) return hits;
    for (const [id, row] of Object.entries(this.data[kind])) {
      if (!row.name || row.merged_into || row.status !== "confirmed") continue;
      const sides = kind === "players" ? (row.clubs ?? []).filter(s => clubs.includes(s.club) &&
        s.from <= date && (!s.to || date <= s.to) && s.status !== "review") : [];
      if (kind === "players" && !sides.length) continue;
      const names = [row.name, row.short_name, ...(row.spellings ?? [])
        .filter(s => s.status !== "review" && (!s.club || sides.some(c => c.club === s.club))).map(s => s.text)];
      let rank = 3;
      for (const text of names) {
        if (!text) continue;
        const name = key(text);
        if (name === q) { rank = 0; break; }
        if (name.startsWith(q)) rank = 1;
        else if (name.includes(" " + q)) rank = Math.min(rank, 2);
      }
      if (rank < 3) hits.push({ id, name: row.name, rank });
    }
    return hits.sort((a,b) => a.rank - b.rank || a.name.localeCompare(b.name));
  }

  static load(path = join(process.cwd(),"data","identity","map.json.gz")): IdentityMap {
    return new IdentityMap(JSON.parse(gunzipSync(readFileSync(path)).toString("utf8")));
  }

  atlasChoice(scope: string) {
    const choices = this.data.atlas_portraits;
    return choices && Object.hasOwn(choices,scope) ? choices[scope] : undefined;
  }

  image(kind:Kind,id:string):ImageMeta|null {
    const extra = this.data.atlas_images;
    if (kind === "players" && extra && Object.hasOwn(extra,id) && !Object.hasOwn(this.data.players,id)) {
      return extra[id];
    }
    const records=this.data[kind];
    const row=Object.hasOwn(records,id) ? records[id] : null;
    if (!row || row.merged_into || !row.image || (row.status !== "confirmed" && !row.image.blocked)) return null;
    if (kind === "players" && row.image.on_demand && !row.image.saved && !row.image.blocked) {
      const version = verifiedSavedPortraitVersions.get(id);
      if (version) return { ...row.image, saved: true, version };
    }
    return kind==="clubs" ? {...row.image,label:row.name??""} : row.image;
  }

  lookupPublic(query: Query): Result | null {
    return this.lookup({...query,mode:"confirmed-only"});
  }

  lookup(q: Query): Result | null {
    return this.lookupScoped(q,q.club ? [q.club] : []);
  }

  lookupExactClubName(name: string, leagues: readonly string[], alias?: { id: string; name: string; league: string }): Result | null {
    if (!leagues.length) return null;
    const query = { kind: "clubs", name, leagues, mode: "confirmed-only" } as const;
    const hits = this.scopedHits(query, []);
    if (!alias) return this.resultForHits(hits, query.mode);
    if (!hits || !leagues.includes(alias.league) || [...hits.keys()].some(id => id !== alias.id)) return null;
    const canonical = this.lookupScoped({ ...query, name: alias.name, leagues: [alias.league] }, []);
    return canonical?.id === alias.id ? canonical : null;
  }

  lookupFixturePlayer(name:string,date:string,clubs:readonly string[]):Result|null {
    return this.lookupScoped({kind:"players",name,date,mode:"confirmed-only"},clubs);
  }

  /** Portraits may use any spelling evidence after both dated fixture sides agree on one identity. */
  lookupFixturePlayerArtwork(name: string, date: string, clubs: readonly string[]): string | null {
    const matches = this.fixturePlayerArtworkMatches(name, date, clubs);
    return matches.length === 1 ? matches[0].id : null;
  }

  fixturePlayerArtworkMatches(name: string, date: string, clubs: readonly string[]): ArtworkMatch[] {
    if (clubs.length !== 2 || clubs[0] === clubs[1]) return [];
    const candidates = this.playerArtworkNames.get(fold(name)) ?? [];
    const hits = this.scopedHits({ kind: "players", name, date }, clubs, candidates);
    return [...(hits?.values() ?? [])].map(hit => ({
      id: hit.id, name: hit.name, clubs: [...hit.clubs], exact: hit.exact,
    }));
  }

  displayName(kind: Kind, id: string): string | null {
    const records = this.data[kind];
    return Object.hasOwn(records, id) ? records[id].name ?? null : null;
  }

  private lookupScoped(q: Query, clubs: readonly string[]): Result | null {
    return this.resultForHits(this.scopedHits(q, clubs), q.mode ?? "confirmed-only");
  }

  private resultForHits(hits: Map<string, ScopedHit> | null, mode: Mode): Result | null {
    if (hits?.size !== 1) return null;
    const [hit] = hits.values();
    const status = hit.confirmedDisplay ? "confirmed" : hit.status;
    if (status === "review" || (status === "probable" && mode === "confirmed-only")) return null;
    return { id: hit.id, status, mode };
  }

  private scopedHits(q: Query, clubs: readonly string[], artworkCandidates?: Candidate[]): Map<string, ScopedHit> | null {
    const {kind,date} = q;
    const mode=q.mode ?? "confirmed-only";
    if (!kinds.includes(kind) || !["confirmed-only","live"].includes(mode)) return null;
    const fields=(["id","source_id","name"] as const).filter(k=>q[k]);
    if (fields.length!==1) return null;
    const field=fields[0], source=q.source ?? "", value=q[field]!;
    if ((field==="id" && source) || (field==="source_id" && !source)) return null;
    const dated=kind==="players" && field==="name";
    if (dated && (!clubs.length || !dateOK(date))) return null;
    let candidates: Candidate[]=artworkCandidates ?? (field==="id" ? [{id:value,status:"confirmed"}] :
      this.index.get(JSON.stringify([kind,field,source,field==="name" ? fold(value) : String(value)])) ?? []);
    if (!candidates.length && kind==="clubs" && field==="name" && (q.league || q.country))
      candidates=this.index.get(JSON.stringify([kind,"club_key",source,clubKey(value)])) ?? [];
    const hits = new Map<string, ScopedHit>();
    for (const candidate of candidates) {
      if (candidate.club && !clubs.includes(candidate.club)) continue;
      let {id,status}=candidate;
      let r: Entity|undefined = Object.hasOwn(this.data[kind],id) ? this.data[kind][id] : undefined;
      const seen=new Set<string>();
      while (r) {
        if (seen.has(id)) return null;
        seen.add(id);
        status=combine(status,r.status);
        if (!r.merged_into) break;
        id=r.merged_into;
        r=Object.hasOwn(this.data[kind],id) ? this.data[kind][id] : undefined;
      }
      if (!r) continue;
      let spells: Spell[] = [];
      if (dated) {
        spells=(r.clubs ?? []).filter(s=>clubs.includes(s.club) && (!candidate.club || candidate.club===s.club) && s.from<=date! && (!s.to || date!<=s.to));
        if (!spells.length) continue;
        status=combine(status,...spells.map(s=>s.status));
      }
      const leagues=[...(r.leagues_seen ?? []),r.current_league].filter((s):s is string=>Boolean(s));
      const countries=r.country ? [fold(r.country)] : leagues.map(l=>fold(this.data.leagues[l]?.country));
      if (q.country && !countries.includes(fold(q.country))) continue;
      if (q.league && !leagues.includes(q.league)) continue;
      const allowedLeagues = q.leagues;
      if (allowedLeagues && !leagues.some(league => allowedLeagues.includes(league))) continue;
      const previous = hits.get(id);
      const matchedClubs = previous?.clubs ?? new Set<string>();
      if (artworkCandidates) for (const spell of spells) matchedClubs.add(spell.club);
      hits.set(id, {
        id, name: r.name ?? null, status: combine(previous?.status ?? "confirmed", status),
        confirmedDisplay: Boolean(previous?.confirmedDisplay || (candidate.display && status === "confirmed")),
        clubs: matchedClubs, exact: Boolean(previous?.exact || candidate.exact),
      });
    }
    return hits;
  }
}
