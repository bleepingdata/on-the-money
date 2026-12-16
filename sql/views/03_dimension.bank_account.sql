DROP VIEW IF EXISTS dimension.bank_account;

CREATE OR REPLACE VIEW dimension.bank_account
AS
SELECT a.bank_account_id,
    a.description,
    a.open_date,
    a.close_date,
    t.bank_account_type
FROM bank.account AS a
    INNER JOIN bank.account_type AS t ON a.bank_account_type_id = t.bank_account_type_id;