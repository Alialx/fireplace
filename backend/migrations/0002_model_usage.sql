-- What each model request cost, by our own estimate, so spending limits hold across runs.

create table model_usage (
    id uuid primary key default gen_random_uuid(),
    investigation_id uuid references investigations (id) on delete set null,
    purpose text not null,
    model text not null,
    input_tokens integer not null,
    output_tokens integer not null,
    cost_usd numeric(10, 6) not null,
    created_at timestamptz not null default now()
);

alter table model_usage enable row level security;
