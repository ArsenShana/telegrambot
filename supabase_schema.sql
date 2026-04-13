-- Run this in Supabase SQL Editor before syncing data
CREATE TABLE IF NOT EXISTS orders (
  id              SERIAL PRIMARY KEY,
  retailcrm_id    INTEGER UNIQUE,
  first_name      TEXT,
  last_name       TEXT,
  phone           TEXT,
  email           TEXT,
  status          TEXT,
  city            TEXT,
  utm_source      TEXT,
  total_amount    NUMERIC,
  created_at      TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);

-- Allow anonymous read access for the dashboard
ALTER TABLE orders ENABLE ROW LEVEL SECURITY;

CREATE POLICY "Public read" ON orders
  FOR SELECT USING (true);
