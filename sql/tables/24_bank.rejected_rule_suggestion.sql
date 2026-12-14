/* suggested import rules the user rejected; they are not suggested again */
create table if not exists bank.rejected_rule_suggestion
(
    wildcard_pattern varchar(50) not null,
    account_id int4 not null references books.account(account_id),
    row_creation_date timestamp not null constraint df_bank_rejected_rule_suggestion_dt default(current_timestamp),
    constraint pk_bank_rejected_rule_suggestion primary key (wildcard_pattern, account_id)
);
