CREATE TABLE bookings(room_id INTEGER NOT NULL, slot TEXT NOT NULL, user_id INTEGER NOT NULL, UNIQUE(room_id, slot));
