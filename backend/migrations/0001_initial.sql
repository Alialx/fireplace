-- Integration Graph, execution history and job queue.

create table repositories (
    id uuid primary key default gen_random_uuid(),
    github_installation_id bigint not null,
    full_name text not null unique,
    default_branch text not null,
    share_lessons boolean not null default true,
    created_at timestamptz not null default now()
);

create table graph_nodes (
    id uuid primary key default gen_random_uuid(),
    repository_id uuid not null references repositories (id) on delete cascade,
    kind text not null check (kind in (
        'repository', 'provider', 'endpoint', 'field', 'package', 'module',
        'function', 'change', 'repair', 'test', 'incident'
    )),
    key text not null,
    properties jsonb not null default '{}',
    created_at timestamptz not null default now(),
    unique (repository_id, kind, key),
    unique (repository_id, id)
);

-- An edge is current while valid_to is null. Closing an edge instead of deleting
-- it preserves how the graph changed over time.
create table graph_edges (
    id uuid primary key default gen_random_uuid(),
    repository_id uuid not null,
    source_id uuid not null,
    target_id uuid not null,
    kind text not null check (kind in (
        'uses', 'contains', 'calls', 'depends_on', 'affects', 'resolves', 'validates'
    )),
    confidence real not null default 1 check (confidence between 0 and 1),
    commit_sha text,
    source_path text,
    source_line integer check (source_line > 0),
    valid_from timestamptz not null default now(),
    valid_to timestamptz check (valid_to >= valid_from),
    foreign key (repository_id, source_id)
        references graph_nodes (repository_id, id) on delete cascade,
    foreign key (repository_id, target_id)
        references graph_nodes (repository_id, id) on delete cascade
);

create index graph_edges_current_source on graph_edges (source_id, kind) where valid_to is null;
create index graph_edges_current_target on graph_edges (target_id, kind) where valid_to is null;

create table api_specs (
    id uuid primary key default gen_random_uuid(),
    repository_id uuid not null references repositories (id) on delete cascade,
    provider text not null,
    url text not null,
    check_interval interval not null default '1 day',
    last_checked_at timestamptz,
    unique (repository_id, url)
);

create table api_spec_versions (
    id uuid primary key default gen_random_uuid(),
    spec_id uuid not null references api_specs (id) on delete cascade,
    content_sha256 text not null,
    document jsonb not null,
    fetched_at timestamptz not null default now()
);

create index api_spec_versions_latest on api_spec_versions (spec_id, fetched_at desc);

create table api_changes (
    id uuid primary key default gen_random_uuid(),
    old_version_id uuid not null references api_spec_versions (id) on delete cascade,
    new_version_id uuid not null references api_spec_versions (id) on delete cascade,
    operation text not null,
    rule_id text not null,
    breaking boolean not null,
    description text not null,
    detected_at timestamptz not null default now()
);

create table investigations (
    id uuid primary key default gen_random_uuid(),
    repository_id uuid not null references repositories (id) on delete cascade,
    base_commit_sha text not null,
    status text not null default 'open'
        check (status in ('open', 'no_impact', 'repaired', 'unresolved', 'failed')),
    branch_name text unique,
    pull_request_number integer,
    created_at timestamptz not null default now(),
    finished_at timestamptz
);

create table investigation_changes (
    investigation_id uuid not null references investigations (id) on delete cascade,
    change_id uuid not null references api_changes (id) on delete cascade,
    primary key (investigation_id, change_id)
);

create table repair_candidates (
    id uuid primary key default gen_random_uuid(),
    investigation_id uuid not null references investigations (id) on delete cascade,
    strategy text not null,
    patch text not null,
    explanation text not null,
    passed boolean,
    checks jsonb not null default '[]',
    selected boolean not null default false,
    created_at timestamptz not null default now(),
    check (not selected or passed is true)
);

create unique index repair_candidates_one_selected
    on repair_candidates (investigation_id) where selected;

-- Source text for semantic memory, so the search index can always be rebuilt.
create table memory_records (
    id uuid primary key default gen_random_uuid(),
    repository_id uuid references repositories (id) on delete cascade,
    namespace text not null,
    kind text not null,
    content text not null,
    metadata jsonb not null default '{}',
    created_at timestamptz not null default now()
);

create table jobs (
    id uuid primary key default gen_random_uuid(),
    investigation_id uuid references investigations (id) on delete cascade,
    repository_id uuid not null references repositories (id) on delete cascade,
    role text not null check (role in (
        'cartographer', 'sentinel', 'simulator', 'researcher', 'repair', 'verifier'
    )),
    payload jsonb not null default '{}',
    result jsonb,
    status text not null default 'queued'
        check (status in ('queued', 'running', 'succeeded', 'failed')),
    attempts integer not null default 0,
    idempotency_key text not null unique,
    run_after timestamptz not null default now(),
    lease_expires_at timestamptz,
    created_at timestamptz not null default now()
);

create index jobs_ready on jobs (run_after) where status = 'queued';

-- Hosts such as Supabase can expose the public schema through a web API. With row-level
-- security on and no policies, only the tables' owner can read or write rows.
alter table repositories enable row level security;
alter table graph_nodes enable row level security;
alter table graph_edges enable row level security;
alter table api_specs enable row level security;
alter table api_spec_versions enable row level security;
alter table api_changes enable row level security;
alter table investigations enable row level security;
alter table investigation_changes enable row level security;
alter table repair_candidates enable row level security;
alter table memory_records enable row level security;
alter table jobs enable row level security;
