-- Enable useful extensions
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";
CREATE EXTENSION IF NOT EXISTS pg_trgm;         -- (optional) fuzzy search
CREATE EXTENSION IF NOT EXISTS unaccent;        -- (optional) better text search
CREATE EXTENSION IF NOT EXISTS citext;          -- case-insensitive emails/usernames
CREATE EXTENSION IF NOT EXISTS pgcrypto;        -- for gen_random_uuid on older PG

-- Users
CREATE TABLE IF NOT EXISTS app_user (
  user_id        UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  username       CITEXT UNIQUE NOT NULL,
  email          CITEXT UNIQUE,
  password_hash  TEXT NOT NULL,                 -- bcrypt hash, NOT plain password
  created_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Live listings for sale
CREATE TABLE IF NOT EXISTS listing (
  listing_id     UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  seller_id      UUID NOT NULL REFERENCES app_user(user_id) ON DELETE CASCADE,
  title          TEXT NOT NULL,
  description    TEXT NOT NULL,
  price_cents    INTEGER NOT NULL CHECK (price_cents >= 0),
  pickup_location TEXT NOT NULL,
  contact_phone  TEXT,
  contact_email  CITEXT,
  note           TEXT,
  created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),

  -- Search vector over title + description (materialized at insert/update)
  search_tsv     tsvector
);

-- Images for a listing (store path/URL, not bytes)
CREATE TABLE IF NOT EXISTS listing_image (
  image_id       UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  listing_id     UUID NOT NULL REFERENCES listing(listing_id) ON DELETE CASCADE,
  url            TEXT NOT NULL,                 -- local file path or CDN/HTTP URL
  created_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Archive of sold/removed items (so “live” table stays clean)
CREATE TABLE IF NOT EXISTS sold_listing (
  listing_id     UUID PRIMARY KEY,              -- same id as original
  seller_id      UUID NOT NULL,
  title          TEXT NOT NULL,
  description    TEXT NOT NULL,
  price_cents    INTEGER NOT NULL,
  pickup_location TEXT NOT NULL,
  contact_phone  TEXT,
  contact_email  CITEXT,
  note           TEXT,
  created_at     TIMESTAMPTZ NOT NULL,
  sold_at        TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Platform stats (single-row)
CREATE TABLE IF NOT EXISTS platform_stats (
  id             BOOLEAN PRIMARY KEY DEFAULT TRUE,  -- always one row
  total_sold     BIGINT NOT NULL DEFAULT 0
);
INSERT INTO platform_stats(id) VALUES(TRUE) ON CONFLICT DO NOTHING;

-- Keep search_tsv up-to-date
CREATE OR REPLACE FUNCTION listing_tsv_trigger() RETURNS trigger AS $$
BEGIN
  NEW.search_tsv :=
    setweight(to_tsvector('simple', unaccent(coalesce(NEW.title, ''))), 'A') ||
    setweight(to_tsvector('simple', unaccent(coalesce(NEW.description, ''))), 'B');
  RETURN NEW;
END $$ LANGUAGE plpgsql;

CREATE TRIGGER listing_tsv_insupd
BEFORE INSERT OR UPDATE OF title, description ON listing
FOR EACH ROW EXECUTE FUNCTION listing_tsv_trigger();

-- Indexes for speed
CREATE INDEX IF NOT EXISTS idx_listing_created_at ON listing(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_listing_search ON listing USING GIN (search_tsv);
CREATE INDEX IF NOT EXISTS idx_listing_price ON listing(price_cents);

-- “Buy” action: move row to archive and bump counter
CREATE OR REPLACE FUNCTION mark_listing_sold(p_listing_id UUID) RETURNS VOID AS $$
DECLARE
  rec listing;
BEGIN
  SELECT * INTO rec FROM listing WHERE listing_id = p_listing_id FOR UPDATE;
  IF NOT FOUND THEN
    RAISE EXCEPTION 'Listing % not found', p_listing_id;
  END IF;

  INSERT INTO sold_listing(
    listing_id, seller_id, title, description, price_cents, pickup_location,
    contact_phone, contact_email, note, created_at, sold_at
  ) VALUES (
    rec.listing_id, rec.seller_id, rec.title, rec.description, rec.price_cents,
    rec.pickup_location, rec.contact_phone, rec.contact_email, rec.note,
    rec.created_at, now()
  );

  DELETE FROM listing WHERE listing_id = p_listing_id;

  UPDATE platform_stats SET total_sold = total_sold + 1 WHERE id = TRUE;
END; $$ LANGUAGE plpgsql;
