-- ============================================================
-- Migration : repost deposits matched by rules made for a liability account
-- ============================================================
-- Purpose   : A deposit on a liability account (a credit card payment or refund, a revolving credit or loan
--             advance) that matched an income rule was always left on Uncategorised money in, even when the rule was
--             made by hand for that text. books.insert_gl_entry_from_bank_transaction now keeps that guard only for
--             default rules (those that match on the bank account, type and direction alone), so a rule with a
--             wildcard or text fields posts to its income account.
--
--             Running the rules reposts an entry only when its rule changed after the entry was written, so this
--             marks every income rule with a wildcard or text fields as changed. The next Banking > Rules > Run rules
--             reposts the transactions they matched once; after that only changes are reposted.
--
-- Run it ONCE against each existing database AFTER deploy.ps1, e.g.
--   psql --host=<host> --port=<port> --username=<user> --dbname=<database> -f sql\migrations\19_repost_income_rules_on_liabilities.sql
-- and then use Run rules. It is not run by deploy.ps1, because deploy never changes existing rules. Re-running is safe.
-- ============================================================

UPDATE bank.import_rule AS r
SET row_update_date = current_timestamp
FROM bank.import_rule_type AS rt, bank.import_rule_fields_to_match AS f
WHERE rt.import_rule_type_id = r.import_rule_type_id
    AND f.import_rule_id = r.import_rule_id
    AND rt.import_rule_type = 'income'
    AND (f.wildcard_field IS NOT NULL OR f.details IS NOT NULL OR f.particulars IS NOT NULL OR f.code IS NOT NULL
        OR f.reference IS NOT NULL OR f.ofx_name IS NOT NULL OR f.ofx_memo IS NOT NULL);
