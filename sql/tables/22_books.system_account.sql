-- The ledger accounts the app itself relies on, chosen in Setup > System accounts. One row per role, so a
-- role names the account to use without depending on its description. Roles: cash_in_transit (holds money that
-- has left one of your bank accounts and not yet arrived in another; transfer rules post to it and a transfer
-- link needs one of its two transactions posted to it).
-- Deploy seeds cash_in_transit from system-accounts.json in the private default-data folder (the account named
-- 'Cash in Transit' in the template); after that it only changes through books.set_system_account.
create table if not exists books.system_account
(
    system_account_role varchar(50) not null primary key
        constraint ck_system_account_role check (system_account_role in ('cash_in_transit')),
    account_id int4 not null references books.account(account_id),
    row_modification_date timestamp not null constraint df_system_account_dt default(current_timestamp)
);
