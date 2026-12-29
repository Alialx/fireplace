-- Scheduled monitoring, and the job that investigates one API change from start to finish.

-- Off until someone allows it. Until then a breaking change is only reported.
alter table repositories add column auto_repair boolean not null default false;

-- The version a new one is compared with. "The newest" would be wrong after a provider goes back
-- to an earlier version, because each distinct version is stored once.
alter table api_specs add column current_version_id uuid references api_spec_versions (id);
alter table api_specs add column last_error text;

alter table jobs drop constraint jobs_role_check;
alter table jobs add constraint jobs_role_check check (role in (
    'cartographer', 'sentinel', 'simulator', 'researcher', 'repair', 'verifier', 'investigate'
));
