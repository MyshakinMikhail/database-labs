-- PUBLIC has TEMPORARY by default. Keep the change local to this database.
DO $$
BEGIN
    EXECUTE format('REVOKE TEMPORARY ON DATABASE %I FROM PUBLIC, restaurant_app', current_database());
END $$;

REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO restaurant_app;
GRANT SELECT ON staff, dining_tables, menu_categories, menu_items, guests, reservations, orders,
    order_items, payments, v_order_overview, v_available_menu_items, v_payment_contributions,
    mv_monthly_category_sales TO restaurant_app;
GRANT INSERT, UPDATE, DELETE ON guests, staff, dining_tables, menu_items, menu_categories TO restaurant_app;
GRANT INSERT(guest_id, table_id, starts_at, ends_at, party_size) ON reservations TO restaurant_app;
GRANT USAGE ON SEQUENCE guests_id_seq, staff_id_seq, dining_tables_id_seq, menu_items_id_seq,
    menu_categories_id_seq, reservations_id_seq TO restaurant_app;
REVOKE ALL ON FUNCTION open_order(integer,integer,integer), set_order_item(integer,integer,integer),
    take_payment(integer,numeric,text,boolean,uuid), cancel_order(integer),
    revise_booking(integer,integer,integer,timestamptz,timestamptz,smallint,text),
    audit_change(), check_party_size(), guard_capacity_change(), guard_order_item() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION open_order(integer,integer,integer), set_order_item(integer,integer,integer),
    take_payment(integer,numeric,text,boolean,uuid), cancel_order(integer),
    revise_booking(integer,integer,integer,timestamptz,timestamptz,smallint,text) TO restaurant_app;
