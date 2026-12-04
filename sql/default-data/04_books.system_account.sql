-- Initial value of the cash_in_transit system account: the account named 'Cash in Transit' in the chart of accounts
-- (the default data's own chart has it). Adds the row only when it is missing and never changes an existing one;
-- change it later in Setup > System accounts. Does nothing when the chart has no account with that name.
insert into books.system_account (system_account_role, account_id)
select 'cash_in_transit', a.account_id
from books.account as a
where a.description = 'Cash in Transit'
on conflict (system_account_role) do nothing;
