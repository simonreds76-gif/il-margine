-- Adds the six reviewed Champions League and club-alias links to the existing nullable columns.
-- Run with the schema check in a single transaction.
CREATE TEMP TABLE reviewed_tip_identities (
  id bigint PRIMARY KEY,
  category text NOT NULL,
  event text NOT NULL,
  match_date date NOT NULL CHECK (match_date >= DATE '2026-11-21'),
  player text NOT NULL,
  player_identity_id text NOT NULL CHECK (player_identity_id ~ '^IMP-[0-9]{6}$'),
  home_club_identity_id text NOT NULL CHECK (home_club_identity_id ~ '^IMC-[0-9]{5}$'),
  away_club_identity_id text NOT NULL CHECK (away_club_identity_id ~ '^IMC-[0-9]{5}$'),
  identity_rule text NOT NULL CHECK (identity_rule IN ('fixture-exact-name-or-spelling', 'fixture-name-suffix')),
  CHECK (home_club_identity_id <> away_club_identity_id)
) ON COMMIT DROP;

INSERT INTO reviewed_tip_identities VALUES
  (1388, 'bundesliga', 'Freiburg vs Leipzig', '2026-11-29', 'Vandevoordt', 'IMP-002684', 'IMC-00089', 'IMC-00080', 'fixture-name-suffix'),
  (1419, 'bundesliga', 'Leipzig vs Mainz', '2026-12-05', 'Nyland', 'IMP-001451', 'IMC-00080', 'IMC-00093', 'fixture-name-suffix'),
  (1420, 'ligue1', 'Strasbourg vs Lorient', '2026-12-05', 'Mvogo', 'IMP-001365', 'IMC-00112', 'IMC-00110', 'fixture-name-suffix'),
  (1436, 'ucl', 'Manchester United vs Leipzig', '2026-12-08', 'Gruda', 'IMP-000447', 'IMC-00017', 'IMC-00080', 'fixture-name-suffix'),
  (1444, 'ucl', 'Real Betis vs Como', '2026-12-09', 'Kempf', 'IMP-002618', 'IMC-00056', 'IMC-00069', 'fixture-name-suffix'),
  (1445, 'ucl', 'Arsenal vs Real Madrid', '2026-12-09', 'Guler', 'IMP-000549', 'IMC-00018', 'IMC-00057', 'fixture-name-suffix');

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
  IF (SELECT count(*) FROM reviewed_tip_identities) <> 6 OR EXISTS (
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
