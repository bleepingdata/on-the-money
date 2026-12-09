-- ============================================================
-- Migration : bank.import_file voided_at and void_reason
-- ============================================================
-- Purpose   : Upgrades an existing database that already has bank.import_file so an import made by mistake can be
--             voided (bank.void_bank_import), keeping the record and the file but not the transactions.
--
-- Run it ONCE against each existing database BEFORE the next deploy.ps1 run, e.g.
--   psql --host=<host> --port=<port> --username=<user> --dbname=<database> -f sql\migrations\07_import_file_void.sql
-- It is not run by deploy.ps1, because deploy never changes an existing table.
-- Re-running is safe, and a database without bank.import_file is left alone (the deploy creates the table).
-- ============================================================

DO $$
BEGIN
    IF to_regclass('bank.import_file') IS NOT NULL THEN
        ALTER TABLE bank.import_file
            ADD COLUMN IF NOT EXISTS voided_at timestamp NULL,
            ADD COLUMN IF NOT EXISTS void_reason varchar(500) NULL;

        IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'ck_import_file_void') THEN
            ALTER TABLE bank.import_file
                ADD CONSTRAINT ck_import_file_void CHECK ((voided_at IS NULL) = (void_reason IS NULL));
        END IF;
    END IF;
END
$$;
