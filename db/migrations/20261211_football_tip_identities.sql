-- Nullable on unlinked rows. Apply this file and its verification in one transaction.
ALTER TABLE public.bets
  ADD COLUMN IF NOT EXISTS player_identity_id text,
  ADD COLUMN IF NOT EXISTS home_club_identity_id text,
  ADD COLUMN IF NOT EXISTS away_club_identity_id text,
  ADD COLUMN IF NOT EXISTS identity_linked_at timestamptz,
  ADD COLUMN IF NOT EXISTS identity_rule text;

CREATE TEMP TABLE reviewed_tip_identities (
  id bigint PRIMARY KEY,
  category text NOT NULL,
  event text NOT NULL,
  match_date date NOT NULL,
  player text NOT NULL,
  player_identity_id text NOT NULL CHECK (player_identity_id ~ '^IMP-[0-9]{6}$'),
  home_club_identity_id text NOT NULL CHECK (home_club_identity_id ~ '^IMC-[0-9]{5}$'),
  away_club_identity_id text NOT NULL CHECK (away_club_identity_id ~ '^IMC-[0-9]{5}$'),
  identity_rule text NOT NULL CHECK (identity_rule IN ('fixture-exact-name-or-spelling', 'fixture-name-suffix')),
  CHECK (home_club_identity_id <> away_club_identity_id)
) ON COMMIT DROP;

INSERT INTO reviewed_tip_identities VALUES
  (1353, 'pl', 'Manchester City vs Fulham', '2026-11-21', 'Tete', 'IMP-000767', 'IMC-00012', 'IMC-00006', 'fixture-name-suffix'),
  (1355, 'pl', 'Tottenham vs Ipswich', '2026-11-21', 'Senesi', 'IMP-002200', 'IMC-00009', 'IMC-00199', 'fixture-name-suffix'),
  (1356, 'pl', 'Chelsea vs Leeds', '2026-11-21', 'Rogers', 'IMP-000467', 'IMC-00013', 'IMC-00019', 'fixture-name-suffix'),
  (1357, 'pl', 'Coventry vs Crystal Palace', '2026-11-21', 'Mfuni', 'IMP-004250', 'IMC-00202', 'IMC-00014', 'fixture-name-suffix'),
  (1358, 'pl', 'Aston Villa vs Sunderland', '2026-11-21', 'Mandava', 'IMP-000307', 'IMC-00003', 'IMC-00007', 'fixture-name-suffix'),
  (1359, 'pl', 'Chelsea vs Leeds', '2026-11-21', 'Estevao', 'IMP-000349', 'IMC-00013', 'IMC-00019', 'fixture-exact-name-or-spelling'),
  (1360, 'pl', 'Tottenham vs Ipswich', '2026-11-21', 'Maddison', 'IMP-018341', 'IMC-00009', 'IMC-00199', 'fixture-name-suffix'),
  (1361, 'pl', 'Tottenham vs Ipswich', '2026-11-21', 'Williams-Barnett', 'IMP-003199', 'IMC-00009', 'IMC-00199', 'fixture-name-suffix'),
  (1384, 'bundesliga', 'Hamburg vs Bayern Munich', '2026-11-28', 'Laimer', 'IMP-002283', 'IMC-00096', 'IMC-00079', 'fixture-name-suffix'),
  (1385, 'seriea', 'Torino vs Lazio', '2026-11-28', 'Mandas', 'IMP-001872', 'IMC-00078', 'IMC-00070', 'fixture-name-suffix'),
  (1386, 'pl', 'Nottingham Forest vs Chelsea', '2026-11-27', 'Caicedo', 'IMP-001257', 'IMC-00015', 'IMC-00013', 'fixture-name-suffix'),
  (1389, 'pl', 'Manchester United vs Brentford', '2026-11-28', 'Dorgu', 'IMP-001676', 'IMC-00017', 'IMC-00016', 'fixture-name-suffix'),
  (1390, 'pl', 'Leeds vs Coventry', '2026-11-28', 'Hamer', 'IMP-005360', 'IMC-00019', 'IMC-00202', 'fixture-name-suffix'),
  (1391, 'seriea', 'Torino vs Lazio', '2026-11-28', 'Provstgaard', 'IMP-001873', 'IMC-00078', 'IMC-00070', 'fixture-name-suffix'),
  (1392, 'seriea', 'Torino vs Lazio', '2026-11-28', 'Patterson', 'IMP-000761', 'IMC-00078', 'IMC-00070', 'fixture-name-suffix'),
  (1393, 'bundesliga', 'Stuttgart vs Eintracht Frankfurt', '2026-11-28', 'Chaibi', 'IMP-001263', 'IMC-00084', 'IMC-00087', 'fixture-name-suffix'),
  (1394, 'seriea', 'Inter vs Genoa', '2026-11-28', 'Ellertsson', 'IMP-002409', 'IMC-00077', 'IMC-00059', 'fixture-name-suffix'),
  (1396, 'pl', 'Sunderland vs Tottenham', '2026-11-29', 'Van Hecke', 'IMP-000441', 'IMC-00007', 'IMC-00009', 'fixture-name-suffix'),
  (1397, 'pl', 'Crystal Palace vs Hull', '2026-11-29', 'Stroud', 'IMP-010680', 'IMC-00014', 'IMC-00203', 'fixture-name-suffix'),
  (1398, 'seriea', 'Udinese vs Fiorentina', '2026-11-29', 'Alaba', 'IMP-003685', 'IMC-00075', 'IMC-00068', 'fixture-name-suffix'),
  (1399, 'seriea', 'Udinese vs Fiorentina', '2026-11-29', 'Solet', 'IMP-002383', 'IMC-00075', 'IMC-00068', 'fixture-name-suffix'),
  (1400, 'pl', 'Everton vs Liverpool', '2026-11-29', 'Frimpong', 'IMP-004028', 'IMC-00020', 'IMC-00001', 'fixture-name-suffix'),
  (1401, 'pl', 'Arsenal vs Manchester City', '2026-11-29', 'Enzo Fernandez', 'IMP-000347', 'IMC-00018', 'IMC-00012', 'fixture-exact-name-or-spelling'),
  (1402, 'seriea', 'Lecce vs Atalanta', '2026-11-30', 'Ngom', 'IMP-001155', 'IMC-00060', 'IMC-00071', 'fixture-name-suffix'),
  (1404, 'seriea', 'Cagliari vs Milan', '2026-11-30', 'Gonçalo Ramos', 'IMP-002092', 'IMC-00067', 'IMC-00063', 'fixture-exact-name-or-spelling'),
  (1405, 'pl', 'Coventry vs Ipswich', '2026-12-01', 'Gboho', 'IMP-003534', 'IMC-00202', 'IMC-00199', 'fixture-name-suffix'),
  (1407, 'pl', 'Aston Villa vs Everton', '2026-12-02', 'Joao Gomes', 'IMP-000482', 'IMC-00003', 'IMC-00020', 'fixture-exact-name-or-spelling'),
  (1408, 'pl', 'Aston Villa vs Everton', '2026-12-02', 'Kamara', 'IMP-000463', 'IMC-00003', 'IMC-00020', 'fixture-name-suffix'),
  (1409, 'pl', 'Chelsea vs Crystal Palace', '2026-12-02', 'Neto', 'IMP-000354', 'IMC-00013', 'IMC-00014', 'fixture-name-suffix'),
  (1410, 'laliga', 'Real Sociedad vs Real Madrid', '2026-12-02', 'Martin', 'IMP-001622', 'IMC-00048', 'IMC-00057', 'fixture-name-suffix'),
  (1411, 'laliga', 'Real Sociedad vs Real Madrid', '2026-12-02', 'Vinicius Junior', 'IMP-000547', 'IMC-00048', 'IMC-00057', 'fixture-exact-name-or-spelling'),
  (1412, 'pl', 'Hull vs Nottingham Forest', '2026-12-02', 'Williams', 'IMP-000500', 'IMC-00203', 'IMC-00015', 'fixture-name-suffix'),
  (1413, 'pl', 'Liverpool vs Sunderland', '2026-12-02', 'Jacquet', 'IMP-002587', 'IMC-00001', 'IMC-00007', 'fixture-name-suffix'),
  (1414, 'pl', 'Manchester City vs Leeds', '2026-12-02', 'Bard', 'IMP-001386', 'IMC-00012', 'IMC-00019', 'fixture-name-suffix'),
  (1415, 'pl', 'Tottenham vs Fulham', '2026-12-03', 'Kudus', 'IMP-000672', 'IMC-00009', 'IMC-00006', 'fixture-name-suffix'),
  (1416, 'laliga', 'Alaves vs Espanyol', '2026-12-04', 'Hinojo', 'IMP-004389', 'IMC-00045', 'IMC-00053', 'fixture-name-suffix'),
  (1417, 'pl', 'Nottingham Forest vs Brighton', '2026-12-05', 'De Cuyper', 'IMP-000448', 'IMC-00015', 'IMC-00005', 'fixture-name-suffix'),
  (1418, 'bundesliga', 'Bayer Leverkusen vs Borussia Mönchengladbach', '2026-12-05', 'Batz', 'IMP-001128', 'IMC-00085', 'IMC-00095', 'fixture-name-suffix'),
  (1421, 'ligue1', 'Troyes vs Lyon', '2026-12-06', 'Greif', 'IMP-001037', 'IMC-00705', 'IMC-00100', 'fixture-name-suffix'),
  (1422, 'seriea', 'Milan vs Parma', '2026-12-06', 'Daffara', 'IMP-022552', 'IMC-00063', 'IMC-00074', 'fixture-name-suffix'),
  (1423, 'pl', 'Chelsea vs Liverpool', '2026-12-05', 'Araujo', 'IMP-003370', 'IMC-00013', 'IMC-00001', 'fixture-name-suffix'),
  (1424, 'seriea', 'Monza vs Como', '2026-12-05', 'Caqueret', 'IMP-002609', 'IMC-00688', 'IMC-00069', 'fixture-name-suffix'),
  (1425, 'pl', 'Leeds vs Ipswich', '2026-12-05', 'Ampadu', 'IMP-000329', 'IMC-00019', 'IMC-00199', 'fixture-name-suffix'),
  (1426, 'seriea', 'Frosinone vs Inter', '2026-12-05', 'Calò', 'IMP-016214', 'IMC-00679', 'IMC-00077', 'fixture-name-suffix'),
  (1427, 'seriea', 'Napoli vs Lecce', '2026-12-05', 'Favasuli', 'IMP-022496', 'IMC-00062', 'IMC-00060', 'fixture-name-suffix'),
  (1428, 'seriea', 'Genoa vs Torino', '2026-12-06', 'Traore', 'IMP-004285', 'IMC-00059', 'IMC-00078', 'fixture-name-suffix'),
  (1429, 'ligue1', 'Marseille vs Nice', '2026-12-06', 'Seidu', 'IMP-002599', 'IMC-00098', 'IMC-00103', 'fixture-name-suffix'),
  (1430, 'pl', 'Tottenham vs Arsenal', '2026-12-06', 'Calafiori', 'IMP-000404', 'IMC-00009', 'IMC-00018', 'fixture-name-suffix'),
  (1431, 'laliga', 'Sevilla vs Malaga', '2026-12-07', 'Aznou', 'IMP-000762', 'IMC-00052', 'IMC-00661', 'fixture-name-suffix'),
  (1432, 'seriea', 'Venezia vs Sassuolo', '2026-12-07', 'Bowie', 'IMP-005204', 'IMC-00687', 'IMC-00061', 'fixture-name-suffix'),
  (1448, 'seriea', 'Udinese vs Frosinone', '2026-12-11', 'Bobcek', 'IMP-010225', 'IMC-00075', 'IMC-00679', 'fixture-name-suffix');

UPDATE public.bets AS bet
SET player_identity_id = reviewed.player_identity_id,
    home_club_identity_id = reviewed.home_club_identity_id,
    away_club_identity_id = reviewed.away_club_identity_id,
    identity_linked_at = transaction_timestamp(),
    identity_rule = reviewed.identity_rule
FROM reviewed_tip_identities AS reviewed
WHERE bet.id = reviewed.id
  AND bet.market = 'props'
  AND (bet.category, bet.event, bet.match_date, bet.player) =
      (reviewed.category, reviewed.event, reviewed.match_date, reviewed.player)
  AND bet.player_identity_id IS NULL
  AND bet.home_club_identity_id IS NULL
  AND bet.away_club_identity_id IS NULL
  AND bet.identity_linked_at IS NULL
  AND bet.identity_rule IS NULL;

DO $$
BEGIN
  IF (SELECT count(*) FROM reviewed_tip_identities) <> 51 OR EXISTS (
    SELECT 1 FROM reviewed_tip_identities AS reviewed
    LEFT JOIN public.bets AS bet
      ON bet.id = reviewed.id
      AND bet.market = 'props'
      AND (bet.category, bet.event, bet.match_date, bet.player) =
          (reviewed.category, reviewed.event, reviewed.match_date, reviewed.player)
      AND (bet.player_identity_id, bet.home_club_identity_id, bet.away_club_identity_id, bet.identity_rule) =
          (reviewed.player_identity_id, reviewed.home_club_identity_id, reviewed.away_club_identity_id, reviewed.identity_rule)
      AND bet.identity_linked_at IS NOT NULL
    WHERE bet.id IS NULL
  ) THEN
    RAISE EXCEPTION 'Reviewed tip evidence or existing identity changed; backfill stopped';
  END IF;
END
$$;
