-- Доступ к изменениям заказов и оплат выдаётся только через эти функции.
CREATE FUNCTION open_order(p_staff integer, p_table integer, p_reservation integer)
RETURNS integer LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE booking reservations%ROWTYPE; result integer;
BEGIN
    PERFORM FROM dining_tables WHERE id = p_table FOR UPDATE;
    IF NOT FOUND THEN RAISE EXCEPTION 'Столик не найден' USING ERRCODE = 'P0002'; END IF;
    IF EXISTS (SELECT FROM orders WHERE table_id = p_table AND status = 'open') THEN
        RAISE EXCEPTION 'За столиком уже есть открытый заказ' USING ERRCODE = '23514';
    END IF;
    IF p_reservation IS NOT NULL THEN
        SELECT * INTO booking FROM reservations WHERE id = p_reservation FOR UPDATE;
        IF NOT FOUND THEN RAISE EXCEPTION 'Бронь не найдена' USING ERRCODE = 'P0002'; END IF;
        IF booking.table_id <> p_table OR booking.status <> 'booked'
            OR NOT (current_timestamp >= booking.starts_at AND current_timestamp < booking.ends_at) THEN
            RAISE EXCEPTION 'Проверьте столик, время и статус брони' USING ERRCODE = '23514';
        END IF;
        UPDATE reservations SET status = 'seated' WHERE id = p_reservation;
    ELSIF EXISTS (SELECT FROM reservations WHERE table_id = p_table AND status = 'booked'
                  AND tstzrange(starts_at, ends_at, '[)') @> current_timestamp) THEN
        RAISE EXCEPTION 'Столик забронирован' USING ERRCODE = '23514';
    END IF;
    INSERT INTO orders (order_number, table_id, staff_id, reservation_id)
    VALUES ('C-' || gen_random_uuid()::text, p_table, p_staff, p_reservation) RETURNING id INTO result;
    RETURN result;
END $$;

CREATE FUNCTION set_order_item(p_order integer, p_item integer, p_quantity integer)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE dish menu_items%ROWTYPE; current_status text;
BEGIN
    SELECT status INTO current_status FROM orders WHERE id = p_order FOR UPDATE;
    IF NOT FOUND THEN RAISE EXCEPTION 'Заказ не найден' USING ERRCODE = 'P0002'; END IF;
    IF current_status <> 'open' THEN RAISE EXCEPTION 'Заказ завершён' USING ERRCODE = '23514'; END IF;
    IF p_quantity = 0 THEN
        DELETE FROM order_items WHERE order_id = p_order AND menu_item_id = p_item;
        RETURN;
    END IF;
    SELECT * INTO dish FROM menu_items WHERE id = p_item FOR SHARE;
    IF NOT FOUND THEN RAISE EXCEPTION 'Блюдо не найдено' USING ERRCODE = 'P0002'; END IF;
    IF NOT dish.is_available THEN RAISE EXCEPTION 'Блюдо недоступно' USING ERRCODE = '23514'; END IF;
    INSERT INTO order_items(order_id, menu_item_id, quantity, unit_price)
    VALUES (p_order, p_item, p_quantity, dish.price)
    ON CONFLICT (order_id, menu_item_id) DO UPDATE SET quantity = EXCLUDED.quantity;
END $$;

CREATE FUNCTION take_payment(p_order integer, p_amount numeric, p_method text, p_close boolean, p_request uuid)
RETURNS integer LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE ticket orders%ROWTYPE; total numeric; paid numeric; result integer; prior payments%ROWTYPE;
BEGIN
    SELECT * INTO ticket FROM orders WHERE id = p_order FOR UPDATE;
    IF NOT FOUND THEN RAISE EXCEPTION 'Заказ не найден' USING ERRCODE = 'P0002'; END IF;
    SELECT * INTO prior FROM payments WHERE request_id = p_request;
    IF FOUND THEN
        IF (prior.order_id, prior.amount, prior.method) IS DISTINCT FROM (p_order, p_amount, p_method) THEN
            RAISE EXCEPTION 'Ключ платежа уже использован' USING ERRCODE = '23505';
        END IF;
        RETURN prior.id;
    END IF;
    IF ticket.status <> 'open' THEN RAISE EXCEPTION 'Заказ завершён' USING ERRCODE = '23514'; END IF;
    SELECT COALESCE(sum(quantity * unit_price), 0) INTO total FROM order_items WHERE order_id = p_order;
    SELECT COALESCE(sum(amount), 0) INTO paid FROM payments WHERE order_id = p_order;
    IF p_amount <> round(p_amount, 2) OR p_amount + paid > total THEN
        RAISE EXCEPTION 'Некорректная сумма или переплата' USING ERRCODE = '23514';
    END IF;
    INSERT INTO payments(order_id, amount, method, request_id) VALUES (p_order, p_amount, p_method, p_request) RETURNING id INTO result;
    IF p_close AND paid + p_amount <> total THEN
        RAISE EXCEPTION 'Для закрытия требуется полная оплата' USING ERRCODE = '23514';
    END IF;
    IF paid + p_amount = total THEN
        UPDATE orders SET status = 'closed' WHERE id = p_order;
        UPDATE reservations SET status = 'completed' WHERE id = ticket.reservation_id;
    END IF;
    RETURN result;
END $$;

CREATE FUNCTION cancel_order(p_order integer) RETURNS void LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE ticket orders%ROWTYPE;
BEGIN
    SELECT * INTO ticket FROM orders WHERE id = p_order FOR UPDATE;
    IF NOT FOUND THEN RAISE EXCEPTION 'Заказ не найден' USING ERRCODE = 'P0002'; END IF;
    IF ticket.status <> 'open' OR EXISTS (SELECT FROM payments WHERE order_id = p_order) THEN
        RAISE EXCEPTION 'Отменить можно только открытый заказ без оплат' USING ERRCODE = '23514';
    END IF;
    UPDATE orders SET status = 'cancelled' WHERE id = p_order;
    UPDATE reservations SET status = 'completed' WHERE id = ticket.reservation_id;
END $$;

CREATE FUNCTION revise_booking(p_id integer, p_guest integer, p_table integer, p_start timestamptz,
    p_end timestamptz, p_size smallint, p_status text) RETURNS reservations
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE booking reservations%ROWTYPE;
BEGIN
    SELECT * INTO booking FROM reservations WHERE id = p_id FOR UPDATE;
    IF NOT FOUND THEN RAISE EXCEPTION 'Бронь не найдена' USING ERRCODE = 'P0002'; END IF;
    IF booking.status <> 'booked' THEN RAISE EXCEPTION 'Бронь уже обработана' USING ERRCODE = '23514'; END IF;
    IF p_status IN ('cancelled','no_show') THEN
        IF p_status = 'no_show' AND current_timestamp < booking.starts_at THEN
            RAISE EXCEPTION 'Время брони ещё не наступило' USING ERRCODE = '23514';
        END IF;
        UPDATE reservations SET status = p_status WHERE id = p_id RETURNING * INTO booking;
    ELSIF p_status = 'booked' THEN
        UPDATE reservations SET guest_id=p_guest, table_id=p_table, starts_at=p_start, ends_at=p_end,
            party_size=p_size WHERE id=p_id RETURNING * INTO booking;
    ELSE RAISE EXCEPTION 'Недопустимый статус' USING ERRCODE = '23514';
    END IF;
    RETURN booking;
END $$;
