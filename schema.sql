CREATE TABLE IF NOT EXISTS visits (
    visit_id TEXT PRIMARY KEY NOT NULL,
    occurred_at TEXT NOT NULL
);
-- VK's ID is unique within one account, not across all accounts.
CREATE TABLE IF NOT EXISTS leads (
    source TEXT NOT NULL,
    account_id TEXT NOT NULL,
    lead_id TEXT NOT NULL,
    visit_id TEXT,
    occurred_at TEXT NOT NULL,
    PRIMARY KEY (source, account_id, lead_id)
);
CREATE TABLE IF NOT EXISTS bookings (
    booking_id TEXT PRIMARY KEY NOT NULL,
    lead_source TEXT NOT NULL,
    lead_account_id TEXT NOT NULL,
    lead_id TEXT NOT NULL,
    house_nights INTEGER NOT NULL CHECK (house_nights > 0),
    occurred_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS cancellations (
    booking_id TEXT PRIMARY KEY NOT NULL,
    occurred_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS payments (
    payment_id TEXT PRIMARY KEY NOT NULL,
    booking_id TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('prepayment', 'additional')),
    occurred_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS lead_date ON leads(occurred_at);
CREATE INDEX IF NOT EXISTS payment_booking ON payments(booking_id, kind, occurred_at);

-- A form can arrive before the corresponding visit. Until then visit_at is NULL.
CREATE VIEW IF NOT EXISTS lead_visits AS
SELECT l.*, v.occurred_at AS visit_at
FROM leads l LEFT JOIN visits v ON v.visit_id = l.visit_id;
