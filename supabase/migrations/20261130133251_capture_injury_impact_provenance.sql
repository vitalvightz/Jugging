-- Preserve who set the effective severity in new check-in events.
create or replace function public.capture_injury_episode_change()
returns trigger language plpgsql security definer set search_path = public, pg_temp as $$
begin
  if coalesce(tg_argv[0], '') <> 'explicit_report' and tg_op = 'UPDATE'
     and new.status is not distinct from old.status
     and new.latest_reported_status is not distinct from old.latest_reported_status
     and new.severity is not distinct from old.severity
     and new.severity_source is not distinct from old.severity_source
     and new.episode_id = old.episode_id then
    return new;
  end if;
  insert into public.injury_episode_events (id, athlete_id, injury_id, injury_episode_id, event_type, payload)
    -- Both row triggers describe one statement, so merge their report marker
    -- before commit rather than recording the same check-in twice.
    values (md5('injury-checkin:' || txid_current()::text || ':' || statement_timestamp()::text
                || ':' || new.id::text || ':' || new.episode_id::text)::uuid,
      new.athlete_id, new.id, new.episode_id, 'injury_checkin',
      jsonb_build_object('status', new.status, 'latest_reported_status', new.latest_reported_status,
                         'severity', new.severity, 'source', new.source,
                         'severity_source', new.severity_source,
                         'explicit_report', coalesce(tg_argv[0], '') = 'explicit_report'))
    on conflict (id) do update set payload = excluded.payload || jsonb_build_object(
      'explicit_report', coalesce((injury_episode_events.payload->>'explicit_report')::boolean, false)
                         or (excluded.payload->>'explicit_report')::boolean);
  return new;
end;
$$;
