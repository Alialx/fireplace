-- A specification read from a file was identified by its full path, so the same one looked new on
-- another computer and could lead to a second pull request. Keep the provider and file name only.

update api_specs
    set url = 'file:' || provider || '/' || regexp_replace(url, '^.*/', '')
    where url like 'file:///%';
