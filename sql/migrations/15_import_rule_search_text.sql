-- ============================================================
-- Migration : one searchable text per bank transaction for wildcard import rules
-- ============================================================
-- Purpose   : bank.match_import_rules now matches every wildcard rule against bank.transaction.search_text only: the
--             details, particulars, code, reference, OFX name and OFX memo joined by spaces, in lower case, with bank
--             account numbers and runs of six or more digits taken out. It is a stored generated column, so it is
--             filled for every transaction whatever file it came from, and a trigram index (pg_trgm) lets each rule
--             find its transactions without every transaction testing every rule. Running the rules over 50,000
--             transactions and 2,000 wildcard rules took minutes before.
--
-- Run it ONCE against each existing database BEFORE the next deploy.ps1 run, e.g.
--   psql --host=<host> --port=<port> --username=<user> --dbname=<database> -f sql\migrations\15_import_rule_search_text.sql
-- It is not run by deploy.ps1, because deploy never changes an existing table. The deployed function needs the
-- column, so a deploy without the migration makes running the rules fail.
-- Re-running is safe. Adding the column rewrites bank.transaction once (seconds for 50,000 rows).
--
-- If the pg_trgm extension cannot be created (it ships with PostgreSQL and the database owner may create it), the
-- index is skipped with a notice: the rules still match, only slower.
--
-- A wildcard rule is now tested against the combined text, so it needs its own % at either end to match part of it
-- (every shipped rule has), and it can no longer match a number of six or more digits. A rule matches by wildcard or
-- by fields, not both (see the last statement). Not migratable: a wildcard that relied on matching exactly one
-- field's whole value (no % at either end) now has to match the whole combined text.
-- ============================================================

ALTER TABLE bank.transaction
    ADD COLUMN IF NOT EXISTS search_text text GENERATED ALWAYS AS (lower(btrim(regexp_replace(regexp_replace(
        coalesce(details, '') || ' ' || coalesce(particulars, '') || ' ' || coalesce(code, '') || ' ' ||
        coalesce(reference, '') || ' ' || coalesce(ofx_name, '') || ' ' || coalesce(ofx_memo, ''),
        '[0-9]{2}-[0-9]{4}-[0-9]{7}-[0-9]{2,3}|[0-9]{6,}', ' ', 'g'), '\s+', ' ', 'g')))) STORED;

DO $$
BEGIN
    CREATE EXTENSION IF NOT EXISTS pg_trgm;
    CREATE INDEX IF NOT EXISTS ix_bank_transaction_search_text ON bank.transaction USING gin (search_text gin_trgm_ops) WITH (fastupdate = off);
EXCEPTION WHEN OTHERS THEN
    RAISE NOTICE 'pg_trgm is not available (%): import rules will match without the trigram index', SQLERRM;
END
$$;

ANALYZE bank.transaction;

-- A rule now matches by wildcard or by fields, not both. Before, a rule with a wildcard ignored its other matching
-- fields, so clear them to keep every rule matching exactly what it matched (the bank account and type of a wildcard
-- rule are now used, so they are cleared too; set them again on the rule's Edit page if you meant them).
UPDATE bank.import_rule_fields_to_match
SET details = NULL, particulars = NULL, code = NULL, reference = NULL, ofx_name = NULL, ofx_memo = NULL,
    bank_account_id = NULL, type = NULL
WHERE wildcard_field IS NOT NULL
    AND (details IS NOT NULL OR particulars IS NOT NULL OR code IS NOT NULL OR reference IS NOT NULL
        OR ofx_name IS NOT NULL OR ofx_memo IS NOT NULL OR bank_account_id IS NOT NULL OR type IS NOT NULL);
