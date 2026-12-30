-- One finished repair run, in the format of `fireplace.export`, for the dashboard.
-- It holds source code, so the API only shows repositories that were listed as public.

create table runs (
    id uuid primary key default gen_random_uuid(),
    repository_id uuid not null references repositories (id) on delete cascade,
    data jsonb not null,
    created_at timestamptz not null default now()
);

create index runs_latest on runs (repository_id, created_at desc);

alter table runs enable row level security;
