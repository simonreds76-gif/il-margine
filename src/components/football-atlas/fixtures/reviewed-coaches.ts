import review from '../../../data/matchday-manager-review.json' with { type: 'json' };
import portraits from '../../../../public/manager-atlas/portraits.json' with { type: 'json' };
import type { Club, EvidenceRow, FixtureBoard, Manager, RecordSummary } from './types';

type Appointment = {
  name: string | null; id: string | null; source: string | null; secondarySource?: string;
  appointedOn?: string; effectiveOn?: string; interim?: boolean; portraitId?: string; previous?: Appointment;
};
type Review = { checkedAt: string; clubs: Record<string, Appointment> };

const approvedPortraits: Record<string, { file: string }> = portraits;
const evidenceHost = (value?: string | null) => {
  if (!value) return null;
  try {
    const source = new URL(value);
    return source.protocol === 'https:' ? source.hostname.replace(/^www[.]/, '') : null;
  } catch {
    return null;
  }
};
const archivedPriceBases = new Set(['closing', 'last-pre-match', 'bet365-last-pre-match',
  'bet365-closing', 'bet365-pre-match', 'pinnacle-pre-match']);

const pendingRecord: RecordSummary = {
  count: 0, meetings: 0, results: [0, 0, 0], firstDate: null, lastDate: null,
  outcomes: Array.from({ length: 3 }, () => ({
    roi: null, profit: 0, wins: 0, expectedWins: 0, withoutBest: null, positive: false,
  })),
};

export function managerRowsForMode(rows: EvidenceRow[], mode: 'returns' | 'results'): EvidenceRow[] {
  if (mode === 'results') return rows;
  return rows.filter(row => row.basis && archivedPriceBases.has(row.basis) &&
    row.odds?.length === 3 && row.odds.every(price => Number.isFinite(price) && price > 1 && price <= 1000));
}

function reviewClub(club: Club, appointment: Appointment | undefined, checkedAt: string, kickoff: string): Club {
  const starts = appointment?.effectiveOn ?? appointment?.appointedOn;
  if (appointment?.previous && starts && starts > kickoff.slice(0, 10)) {
    return reviewClub(club, appointment.previous, checkedAt, kickoff);
  }
  const clubHost = evidenceHost(appointment?.source);
  const independentHost = evidenceHost(appointment?.secondarySource);
  const effectiveOn = appointment?.effectiveOn ?? appointment?.appointedOn;
  if (!appointment?.name || !clubHost || !independentHost || clubHost === independentHost ||
      !effectiveOn || !/^\d{4}-\d{2}-\d{2}$/.test(effectiveOn) || effectiveOn > kickoff.slice(0, 10)) {
    return { ...club, manager: null, managerReview: 'source-unconfirmed' };
  }
  const archived = club.manager;
  const matchesArchive = Boolean(archived?.status === 'verified' && appointment.id && appointment.id === archived.id);
  const managerReview = !archived?.name ? 'missing-source-data' :
    !matchesArchive ? 'archive-mismatch' : archived.name === appointment.name ? 'confirmed' : 'alias';
  const portraitId = appointment.portraitId ?? appointment.id;
  const manager: Manager = {
    id: appointment.id,
    name: appointment.name,
    portrait: portraitId ? approvedPortraits[portraitId]?.file ?? null : null,
    status: appointment.interim ? 'reviewed-interim' : matchesArchive ? 'verified' : 'reviewed-display',
    checkedAt,
  };
  return { ...club, manager, managerReview };
}

export function applyReviewedFixtureCoaches(board: FixtureBoard, data: Review = review): FixtureBoard {
  return {
    ...board,
    fixtures: board.fixtures.map(fixture => {
      const home = reviewClub(fixture.home, data.clubs[fixture.home.providerId], data.checkedAt, fixture.kickoff);
      const away = reviewClub(fixture.away, data.clubs[fixture.away.providerId], data.checkedAt, fixture.kickoff);
      const confirmed = [home, away].every(club => club.managerReview === 'confirmed' || club.managerReview === 'alias');
      if (confirmed && home.manager?.id !== away.manager?.id) {
        return { ...fixture, home, away, managerHistory: 'matched' };
      }
      const managerHistory = !home.manager || !away.manager ? 'source-unconfirmed' : 'archive-mismatch';
      return { ...fixture, home, away, managerHistory, managers: pendingRecord,
        additionalManagerMeetings: 0, shared: 0, alignment: [] };
    }),
  };
}
