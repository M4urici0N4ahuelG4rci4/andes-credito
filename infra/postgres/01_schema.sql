-- =====================================================================
-- AndesCrédito — sistemas operacionales (Postgres en Neon)
--   core      : core de préstamos (el sistema transaccional de la fintech)
--   cobranzas : sistema de gestiones del call center (lo expone la API)
--   buro      : base del buró de crédito simulado (lo expone la API del buró)
--   sim       : estado interno del simulador (la plataforma de datos NO lo lee)
-- Idempotente: se puede correr varias veces.
-- =====================================================================

CREATE SCHEMA IF NOT EXISTS core;
CREATE SCHEMA IF NOT EXISTS cobranzas;
CREATE SCHEMA IF NOT EXISTS buro;
CREATE SCHEMA IF NOT EXISTS sim;

-- ---------- core ----------
CREATE TABLE IF NOT EXISTS core.clients (
    client_id      BIGINT PRIMARY KEY,
    dni            VARCHAR(10) NOT NULL UNIQUE,
    full_name      TEXT        NOT NULL,
    email          TEXT,
    phone          TEXT,
    birth_date     DATE,
    province       TEXT        NOT NULL,
    segment        TEXT        NOT NULL CHECK (segment IN ('MONOTRIBUTISTA', 'EMPRENDEDOR', 'PYME')),
    activity       TEXT        NOT NULL,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS core.applications (
    application_id   BIGINT PRIMARY KEY,
    client_id        BIGINT        NOT NULL REFERENCES core.clients(client_id),
    requested_amount NUMERIC(18,2) NOT NULL,
    term_months      INT           NOT NULL,
    origin_channel   TEXT          NOT NULL CHECK (origin_channel IN ('APP', 'REFERIDO', 'PARTNER')),
    policy_version   TEXT          NOT NULL,
    bureau_score     INT,
    decision         TEXT          NOT NULL CHECK (decision IN ('APROBADA', 'RECHAZADA')),
    rejection_reason TEXT,
    created_at       TIMESTAMPTZ   NOT NULL,
    updated_at       TIMESTAMPTZ   NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS core.loans (
    loan_id            BIGINT PRIMARY KEY,
    application_id     BIGINT        NOT NULL REFERENCES core.applications(application_id),
    client_id          BIGINT        NOT NULL REFERENCES core.clients(client_id),
    principal          NUMERIC(18,2) NOT NULL,
    annual_rate        NUMERIC(7,4)  NOT NULL,
    term_months        INT           NOT NULL,
    disbursed_at       DATE          NOT NULL,
    status             TEXT          NOT NULL CHECK (status IN ('ACTIVO', 'CANCELADO', 'ANULADO')),
    collection_channel TEXT          NOT NULL CHECK (collection_channel IN ('DEBITO_AUTOMATICO', 'TRANSFERENCIA')),
    bank               TEXT          NOT NULL,
    created_at         TIMESTAMPTZ   NOT NULL,
    updated_at         TIMESTAMPTZ   NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS core.installments (
    installment_id     BIGINT PRIMARY KEY,
    loan_id            BIGINT        NOT NULL REFERENCES core.loans(loan_id) ON DELETE CASCADE,
    installment_number INT           NOT NULL,
    due_date           DATE          NOT NULL,
    principal_amount   NUMERIC(18,2) NOT NULL,
    interest_amount    NUMERIC(18,2) NOT NULL,
    total_amount       NUMERIC(18,2) NOT NULL,
    paid_amount        NUMERIC(18,2) NOT NULL DEFAULT 0,
    status             TEXT          NOT NULL DEFAULT 'PENDIENTE' CHECK (status IN ('PENDIENTE', 'PAGADA')),
    paid_at            TIMESTAMPTZ,
    updated_at         TIMESTAMPTZ   NOT NULL DEFAULT now(),
    UNIQUE (loan_id, installment_number)
);
CREATE INDEX IF NOT EXISTS ix_installments_updated ON core.installments (updated_at);
CREATE INDEX IF NOT EXISTS ix_loans_updated ON core.loans (updated_at);
CREATE INDEX IF NOT EXISTS ix_clients_updated ON core.clients (updated_at);
CREATE INDEX IF NOT EXISTS ix_applications_updated ON core.applications (updated_at);

-- Outbox de borrados físicos: el core anula préstamos con DELETE (incidente #5).
CREATE TABLE IF NOT EXISTS core.deleted_records (
    id          BIGSERIAL PRIMARY KEY,
    table_name  TEXT        NOT NULL,
    record_id   BIGINT      NOT NULL,
    deleted_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE OR REPLACE FUNCTION core.touch_updated_at() RETURNS trigger AS $$
BEGIN
    NEW.updated_at := now();
    RETURN NEW;
END $$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION core.log_delete() RETURNS trigger AS $$
BEGIN
    IF TG_TABLE_NAME = 'loans' THEN
        INSERT INTO core.deleted_records (table_name, record_id) VALUES ('loans', OLD.loan_id);
    ELSIF TG_TABLE_NAME = 'installments' THEN
        INSERT INTO core.deleted_records (table_name, record_id) VALUES ('installments', OLD.installment_id);
    END IF;
    RETURN OLD;
END $$ LANGUAGE plpgsql;

DO $$
DECLARE t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['clients', 'applications', 'loans', 'installments'] LOOP
        EXECUTE format('DROP TRIGGER IF EXISTS trg_touch ON core.%I', t);
        EXECUTE format('CREATE TRIGGER trg_touch BEFORE UPDATE ON core.%I FOR EACH ROW EXECUTE FUNCTION core.touch_updated_at()', t);
    END LOOP;
    FOREACH t IN ARRAY ARRAY['loans', 'installments'] LOOP
        EXECUTE format('DROP TRIGGER IF EXISTS trg_log_delete ON core.%I', t);
        EXECUTE format('CREATE TRIGGER trg_log_delete AFTER DELETE ON core.%I FOR EACH ROW EXECUTE FUNCTION core.log_delete()', t);
    END LOOP;
END $$;

-- ---------- cobranzas ----------
CREATE TABLE IF NOT EXISTS cobranzas.collectors (
    collector_id BIGINT PRIMARY KEY,
    full_name    TEXT NOT NULL,
    team         TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS cobranzas.actions (
    action_id    BIGINT PRIMARY KEY,
    loan_id      BIGINT      NOT NULL,
    client_id    BIGINT      NOT NULL,
    collector_id BIGINT      NOT NULL REFERENCES cobranzas.collectors(collector_id),
    action_ts    TIMESTAMPTZ NOT NULL,
    channel      TEXT        NOT NULL CHECK (channel IN ('LLAMADA', 'WHATSAPP', 'EMAIL')),
    result       TEXT        NOT NULL CHECK (result IN ('PROMESA', 'NO_CONTESTA', 'RECHAZA', 'NUMERO_ERRONEO', 'YA_PAGO')),
    notes        TEXT,
    updated_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_actions_updated ON cobranzas.actions (updated_at, action_id);

-- ---------- buro ----------
CREATE TABLE IF NOT EXISTS buro.query_log (
    id           BIGSERIAL PRIMARY KEY,
    dni          VARCHAR(10)   NOT NULL,
    api_key_hint TEXT          NOT NULL,
    status       INT           NOT NULL,
    cost_ars     NUMERIC(18,2) NOT NULL,
    requested_at TIMESTAMPTZ   NOT NULL DEFAULT now()
);

-- ---------- sim (solo el simulador) ----------
CREATE TABLE IF NOT EXISTS sim.payment_plan (
    installment_id  BIGINT PRIMARY KEY,
    loan_id         BIGINT        NOT NULL,
    client_id       BIGINT        NOT NULL,
    amount          NUMERIC(18,2) NOT NULL,
    due_date        DATE          NOT NULL,
    channel         TEXT          NOT NULL,
    bank            TEXT          NOT NULL,
    attempt_ts      TIMESTAMPTZ,   -- intento de débito automático que se RECHAZA
    attempt_reason  TEXT,
    planned_ts      TIMESTAMPTZ,   -- pago aprobado (NULL = no paga nunca)
    pay_channel     TEXT,
    reverse_ts      TIMESTAMPTZ,   -- reverso del pago (contracargo / débito revertido)
    attempt_done    BOOLEAN NOT NULL DEFAULT false,
    pay_done        BOOLEAN NOT NULL DEFAULT false,
    reverse_done    BOOLEAN NOT NULL DEFAULT false
);
CREATE INDEX IF NOT EXISTS ix_plan_pay ON sim.payment_plan (pay_done, planned_ts);
CREATE INDEX IF NOT EXISTS ix_plan_attempt ON sim.payment_plan (attempt_done, attempt_ts);
CREATE INDEX IF NOT EXISTS ix_plan_reverse ON sim.payment_plan (reverse_done, reverse_ts);
CREATE INDEX IF NOT EXISTS ix_plan_loan ON sim.payment_plan (loan_id);

CREATE TABLE IF NOT EXISTS sim.state (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
