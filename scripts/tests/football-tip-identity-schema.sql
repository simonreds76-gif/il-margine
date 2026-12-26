DO $$
BEGIN
  IF (
    SELECT count(*) FROM information_schema.columns
    WHERE table_schema = 'public' AND table_name = 'bets' AND is_nullable = 'YES'
      AND ((column_name IN ('player_identity_id', 'home_club_identity_id', 'away_club_identity_id', 'identity_rule')
            AND data_type = 'text')
        OR (column_name = 'identity_linked_at' AND data_type = 'timestamp with time zone'))
  ) <> 5 THEN
    RAISE EXCEPTION 'Tip identity schema is incomplete';
  END IF;
END
$$;
