import type { FixtureBoard, FixtureCard, Manager, RecordSummary } from './types';

const malagaBarcelona = {
  id: 'm-2aa6b75ed01e83318ad92bc0',
  kickoff: '2026-12-12T17:30:00+00:00',
  home: 'c-3be4b132ecc457a161f044fb',
  away: 'c-01877a556a29e30eea106d9b',
};
const checkedAt = '2026-12-12T00:59:00Z';
// Club appointments, not archive identities or historical fixture attributions.
// https://www.malagacf.com/en/news/el-malaga-cf-y-funes-acuerdan-su-salida-del-banquillo-blanquiazul
const bravo: Manager = { id: null, name: 'Francis Bravo (interim)', portrait: null, status: 'reviewed-interim', checkedAt };
// https://www.fcbarcelona.com/en/club/news/4617812/week-packed-with-live-football-on-barca-play
const flick: Manager = { id: 'mgr-0254', name: 'Hansi Flick', portrait: '/manager-atlas/portraits/mgr-0254.webp', status: 'verified', checkedAt };

// https://en.eintracht.de/news/were-going-to-need-a-top-performance-180924/
const hutter: Manager = { id: 'mgr-0008', name: 'Adi Hütter', portrait: '/manager-atlas/portraits/mgr-0008.webp', status: 'reviewed-display', checkedAt };
const frankfurtFixtures = new Map([
  ['m-a6cf67bd12b4079d89864757', { kickoff: '2026-12-12T17:30:00Z', home: 'c-74f98c8b420e0bd53d93c4ba' }],
  ['m-0f6305eda2574860b7b5c381', { kickoff: '2026-12-19T14:30:00Z', home: 'c-5d26ee70320860e92ef51742' }],
]);

const noManagerRecord: RecordSummary = {
  count: 0, meetings: 0, results: [0, 0, 0], firstDate: null, lastDate: null,
  outcomes: Array.from({ length: 3 }, () => ({ roi: null, profit: 0, wins: 0, expectedWins: 0, withoutBest: null, positive: false })),
};

export function applyReviewedFixtureCoaches(board: FixtureBoard): FixtureBoard {
  const reviewed = board.fixtures.map((fixture): FixtureCard => {
    const frankfurt = frankfurtFixtures.get(fixture.id);
    if (frankfurt && fixture.league === 'bundesliga' &&
        Date.parse(fixture.kickoff) === Date.parse(frankfurt.kickoff) &&
        fixture.home.providerId === frankfurt.home && fixture.away.providerId === 'c-8c203f860a9b40687a89b646' &&
        (!fixture.away.manager || (!fixture.away.manager.id && /^(?:adi|adolf) h(?:ü|ue|u)tter$/i.test(fixture.away.manager.name)))) {
      return {
        ...fixture, away: { ...fixture.away, manager: hutter },
        // Current coach is confirmed; a new H2H comparison still needs archive evidence.
        managers: noManagerRecord, additionalManagerMeetings: 0, shared: 0, alignment: [],
      };
    }
    if (fixture.id !== malagaBarcelona.id || fixture.league !== 'la-liga' ||
        Date.parse(fixture.kickoff) !== Date.parse(malagaBarcelona.kickoff) ||
        fixture.home.providerId !== malagaBarcelona.home || fixture.away.providerId !== malagaBarcelona.away) return fixture;
    if (/^Francis Bravo(?: \(interim\))?$/.test(fixture.home.manager?.name ?? '') && fixture.away.manager?.id === flick.id) return fixture;
    return {
      ...fixture, home: { ...fixture.home, manager: bravo }, away: { ...fixture.away, manager: flick },
      // Don't attach the replaced coach's H2H to the corrected coach.
      managers: noManagerRecord, additionalManagerMeetings: 0, shared: 0, alignment: [],
    };
  });
  return reviewed.some((f, index) => f !== board.fixtures[index]) ? { ...board, fixtures: reviewed } : board;
}
