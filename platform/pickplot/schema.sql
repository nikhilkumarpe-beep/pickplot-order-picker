CREATE TABLE IF NOT EXISTS tenants (
    id uuid PRIMARY KEY,
    name text NOT NULL,
    key_digest bytea UNIQUE NOT NULL
);
CREATE TABLE IF NOT EXISTS warehouses (
    tenant_id uuid NOT NULL REFERENCES tenants(id),
    id uuid NOT NULL,
    revision integer NOT NULL CHECK (revision > 0),
    config jsonb NOT NULL,
    PRIMARY KEY (tenant_id, id)
);
