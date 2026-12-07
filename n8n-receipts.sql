-- Apply only to the n8n database, with a role allowed to create this schema.
BEGIN;

DO $$
BEGIN
    IF current_database() <> 'n8n_db' THEN
        RAISE EXCEPTION 'Apply this schema only to n8n_db';
    END IF;
END;
$$;

CREATE SCHEMA IF NOT EXISTS helpdesk_events;

CREATE TABLE IF NOT EXISTS helpdesk_events.receipt (
    event_id text PRIMARY KEY,
    event_type text NOT NULL,
    ticket_id bigint NOT NULL CHECK (ticket_id > 0),
    status text NOT NULL,
    version bigint NOT NULL CHECK (version > 0),
    received_at timestamptz NOT NULL DEFAULT now()
);

COMMIT;
