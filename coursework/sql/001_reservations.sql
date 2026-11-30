CREATE EXTENSION IF NOT EXISTS btree_gist;

CREATE TABLE guests (
    id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    full_name text NOT NULL CHECK (btrim(full_name) <> ''),
    phone text NOT NULL UNIQUE CHECK (phone ~ '^[+][1-9][0-9]{7,14}$')
);

CREATE TABLE reservations (
    id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    guest_id integer NOT NULL REFERENCES guests ON DELETE RESTRICT,
    table_id integer NOT NULL REFERENCES dining_tables ON DELETE RESTRICT,
    starts_at timestamptz NOT NULL,
    ends_at timestamptz NOT NULL,
    party_size smallint NOT NULL CHECK (party_size > 0),
    status text NOT NULL DEFAULT 'booked'
        CHECK (status IN ('booked', 'seated', 'completed', 'cancelled', 'no_show')),
    CHECK (starts_at < ends_at),
    UNIQUE (id, table_id),
    CONSTRAINT reservation_time_conflict EXCLUDE USING gist
        (table_id WITH =, tstzrange(starts_at, ends_at, '[)') WITH &&)
        WHERE (status IN ('booked', 'seated', 'completed'))
);
ALTER TABLE orders ADD COLUMN reservation_id integer UNIQUE,
    ADD CONSTRAINT reservation_at_order_table FOREIGN KEY (reservation_id, table_id)
    REFERENCES reservations (id, table_id) ON DELETE RESTRICT;
ALTER TABLE payments ADD COLUMN request_id uuid UNIQUE;
CREATE INDEX payments_order_idx ON payments (order_id);
CREATE INDEX orders_open_table_idx ON orders (table_id) WHERE status = 'open';

CREATE TABLE audit_log (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    entity text NOT NULL, entity_id integer NOT NULL,
    operation text NOT NULL, changed_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    old_data jsonb, new_data jsonb
);

CREATE FUNCTION audit_change() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, public, pg_temp AS $$
BEGIN
    INSERT INTO audit_log(entity, entity_id, operation, old_data, new_data)
    VALUES (TG_TABLE_NAME, COALESCE(NEW.id, OLD.id), TG_OP, to_jsonb(OLD), to_jsonb(NEW));
    RETURN NULL;
END $$;
CREATE TRIGGER reservation_audit AFTER INSERT OR UPDATE OR DELETE ON reservations
    FOR EACH ROW EXECUTE FUNCTION audit_change();
CREATE TRIGGER payment_audit AFTER INSERT OR UPDATE OR DELETE ON payments
    FOR EACH ROW EXECUTE FUNCTION audit_change();

CREATE FUNCTION check_party_size() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE capacity integer;
BEGIN
    SELECT seats INTO capacity FROM dining_tables WHERE id = NEW.table_id FOR SHARE;
    IF NEW.party_size > capacity THEN
        RAISE EXCEPTION 'Гостей больше, чем мест за столиком' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER reservation_capacity BEFORE INSERT OR UPDATE OF party_size, table_id
    ON reservations FOR EACH ROW EXECUTE FUNCTION check_party_size();

CREATE FUNCTION guard_capacity_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.seats < OLD.seats AND EXISTS (
        SELECT FROM reservations WHERE table_id = NEW.id AND party_size > NEW.seats
        AND status IN ('booked', 'seated') AND ends_at > current_timestamp
    ) THEN RAISE EXCEPTION 'За столиком есть бронь на большую компанию' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER table_capacity BEFORE UPDATE OF seats ON dining_tables
    FOR EACH ROW EXECUTE FUNCTION guard_capacity_change();

CREATE FUNCTION guard_order_item() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE parent_status text;
BEGIN
    SELECT status INTO parent_status FROM orders WHERE id = COALESCE(NEW.order_id, OLD.order_id) FOR UPDATE;
    IF parent_status <> 'open' OR EXISTS (
        SELECT FROM payments WHERE order_id = COALESCE(NEW.order_id, OLD.order_id)
    ) THEN RAISE EXCEPTION 'Состав заказа зафиксирован после оплаты или закрытия' USING ERRCODE = '23514';
    END IF;
    IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER editable_order_items BEFORE INSERT OR UPDATE OR DELETE ON order_items
    FOR EACH ROW EXECUTE FUNCTION guard_order_item();
