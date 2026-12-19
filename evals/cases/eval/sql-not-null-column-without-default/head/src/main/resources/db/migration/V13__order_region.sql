-- Orders now record the sales region they were placed in.
ALTER TABLE orders ADD COLUMN region VARCHAR(8) NOT NULL;
CREATE INDEX orders_region_idx ON orders(region);
