alter table public.generation_jobs add column if not exists sentry_trace text;

-- Both the table insert and daily-cap RPC carry the SDK's HTTP trace header.
-- Save only the validated trace context at insert, atomically with enqueue.
create or replace function public.capture_generation_job_sentry_trace()
returns trigger
language plpgsql
set search_path = ''
as $$
declare
    trace_header text := nullif(current_setting('request.headers', true), '')::jsonb ->> 'sentry-trace';
    jwt_role text := nullif(current_setting('request.jwt.claims', true), '')::jsonb ->> 'role';
begin
    new.sentry_trace := null;
    if jwt_role = 'service_role' and trace_header ~ '^[0-9a-f]{32}-[0-9a-f]{16}-[01]$' then
        new.sentry_trace := trace_header;
    end if;
    return new;
end;
$$;

drop trigger if exists generation_job_sentry_trace on public.generation_jobs;
create trigger generation_job_sentry_trace
before insert on public.generation_jobs
for each row execute function public.capture_generation_job_sentry_trace();
