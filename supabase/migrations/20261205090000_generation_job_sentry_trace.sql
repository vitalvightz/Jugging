alter table public.generation_jobs
    add column if not exists sentry_trace text,
    add column if not exists sentry_baggage text;

-- Both the table insert and daily-cap RPC carry the SDK's HTTP trace headers.
-- Save only the validated trace context at insert, atomically with enqueue.
create or replace function private.capture_generation_job_sentry_trace()
returns trigger
language plpgsql
set search_path = ''
as $$
declare
    headers jsonb := nullif(current_setting('request.headers', true), '')::jsonb;
    trace_header text := headers ->> 'sentry-trace';
    jwt_role text := nullif(current_setting('request.jwt.claims', true), '')::jsonb ->> 'role';
    sampling_context text;
begin
    new.sentry_trace := null;
    new.sentry_baggage := null;
    if jwt_role = 'service_role' and trace_header ~ '^[0-9a-f]{32}-[0-9a-f]{16}-[01]$' then
        new.sentry_trace := trace_header;
        -- Keep only SDK sampling fields with bounded, non-user values. The
        -- transaction name, third-party baggage and URL data stay out.
        if length(headers ->> 'baggage') <= 8192 then
            select string_agg(member, ',' order by member)
            into sampling_context
            from (
                select distinct btrim(value) as member
                from unnest(string_to_array(headers ->> 'baggage', ',')) as value
                where btrim(value) ~ '^sentry-(public_key=[0-9a-f]{32}|org_id=[0-9]{1,20}|sample_(rate|rand)=(0(\.[0-9]{1,20})?|1(\.0{1,20})?))$'
            ) as allowed;
        end if;
        new.sentry_baggage := concat_ws(
            ',', 'sentry-trace_id=' || left(trace_header, 32),
            'sentry-sampled=' || (right(trace_header, 1) = '1')::text,
            sampling_context
        );
    end if;
    return new;
end;
$$;

revoke all on function private.capture_generation_job_sentry_trace() from public, anon, authenticated;

drop trigger if exists generation_job_sentry_trace on public.generation_jobs;
create trigger generation_job_sentry_trace
before insert on public.generation_jobs
for each row execute function private.capture_generation_job_sentry_trace();
