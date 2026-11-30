CREATE INDEX booking_guest_time_idx ON reservations (guest_id, starts_at DESC);
CREATE INDEX booking_schedule_idx ON reservations (table_id, starts_at);
CREATE INDEX orders_staff_time_idx ON orders (staff_id, opened_at DESC);
