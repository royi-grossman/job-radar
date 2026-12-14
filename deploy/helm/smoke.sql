-- Synthetic data for the end-to-end check on a throwaway cluster: one company, one board
-- (switched off, so nothing could ever poll it), one posting and its posting.discovered event,
-- written in one transaction like the application does. Prints the posting id.
--   psql -v ON_ERROR_STOP=1 -v label=one -qtA -f smoke.sql
WITH company AS (
    INSERT INTO core.company (name) VALUES ('Smoke Test Company ' || :'label') RETURNING id
), board AS (
    INSERT INTO core.ats_board (company_id, ats, token, found_by, status)
    SELECT id, 'greenhouse', 'smoke-test-' || :'label', 'smoke', 'off' FROM company
), posting AS (
    INSERT INTO core.posting (company_id, title, url, body_text)
    SELECT id,
           'Senior Backend Engineer',
           'https://smoke.invalid/jobs/' || :'label',
           'We need a senior backend engineer with at least 5 years of experience in Python.'
    FROM company
    RETURNING id, company_id
), event AS (
    INSERT INTO ops.outbox (topic, key, payload)
    SELECT 'posting.discovered',
           id::text,
           jsonb_build_object('v', 1, 'replay', false, 'posting_id', id, 'company_id', company_id)
    FROM posting
)
SELECT id FROM posting;
