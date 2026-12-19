-- A slot can be booked once; book() checks this before inserting.
CREATE TABLE bookings(room_id INTEGER NOT NULL, slot TEXT NOT NULL, user_id INTEGER NOT NULL);
