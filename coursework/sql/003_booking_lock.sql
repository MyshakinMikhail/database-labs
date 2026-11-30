-- Serialize writes for the same table before the GiST constraint examines overlapping slots.
-- Different dining tables can still be booked concurrently.
CREATE OR REPLACE FUNCTION check_party_size() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE capacity integer;
BEGIN
    SELECT seats INTO capacity FROM dining_tables WHERE id = NEW.table_id FOR NO KEY UPDATE;
    IF NEW.party_size > capacity THEN
        RAISE EXCEPTION 'Гостей больше, чем мест за столиком' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END $$;
