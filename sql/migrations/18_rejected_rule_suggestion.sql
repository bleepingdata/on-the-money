-- ============================================================
-- Migration : suggested import rules
-- ============================================================
-- Purpose   : The Banking > Rules > Suggested rules page (bank.suggest_import_rules) remembers the suggestions the
--             user rejected in bank.rejected_rule_suggestion, so they are not suggested again. Creates that table
--             in an existing database. It needs the search_text column and its trigram index from
--             sql\migrations\15_import_rule_search_text.sql.
--
-- Run it ONCE against each existing database BEFORE the next deploy.ps1 run, e.g.
--   psql --host=<host> --port=<port> --username=<user> --dbname=<database> -f sql\migrations\18_rejected_rule_suggestion.sql
-- It is not run by deploy.ps1 for an existing database, because deploy never changes existing tables, but a new
-- table is created by the deploy scripts too, so re-running is safe.
-- ============================================================

CREATE TABLE IF NOT EXISTS bank.rejected_rule_suggestion
(
    wildcard_pattern varchar(50) NOT NULL,
    account_id int4 NOT NULL REFERENCES books.account (account_id),
    row_creation_date timestamp NOT NULL CONSTRAINT df_bank_rejected_rule_suggestion_dt DEFAULT (current_timestamp),
    CONSTRAINT pk_bank_rejected_rule_suggestion PRIMARY KEY (wildcard_pattern, account_id)
);
