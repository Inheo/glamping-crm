-- :day — календарная дата по Москве (ГГГГ-ММ-ДД).
WITH ranked_prepayments AS (
    SELECT p.*, ROW_NUMBER() OVER (
        PARTITION BY p.booking_id
        ORDER BY p.occurred_at, p.payment_id
    ) AS rn
    FROM payments p
    WHERE p.kind = 'prepayment'
),
sales AS (
    SELECT p.payment_id, p.occurred_at, b.house_nights
    FROM ranked_prepayments p
    JOIN bookings b ON b.booking_id = p.booking_id
    JOIN leads l ON l.source = b.lead_source
                AND l.account_id = b.lead_account_id
                AND l.lead_id = b.lead_id
    LEFT JOIN cancellations c ON c.booking_id = b.booking_id
    WHERE p.rn = 1
      AND (c.booking_id IS NULL OR c.occurred_at > p.occurred_at)
      AND substr(p.occurred_at, 1, 10) = :day
)
SELECT
    (SELECT COUNT(*) FROM leads WHERE substr(occurred_at, 1, 10) = :day)
        AS unique_leads,
    (SELECT COUNT(*) FROM sales) AS first_prepayments,
    (SELECT COALESCE(SUM(house_nights), 0) FROM sales) AS sold_house_nights;
