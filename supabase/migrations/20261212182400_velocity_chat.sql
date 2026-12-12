-- Separate, opt-in Velocity thread. No participants are provisioned by this migration.
create table public.velocity_chat_pair (
  singleton boolean primary key default true check (singleton),
  admin_id uuid not null references public.profiles(id) on delete cascade,
  recipient_id uuid not null references public.profiles(id) on delete cascade,
  admin_read_through bigint not null default 0,
  recipient_read_through bigint not null default 0,
  check (admin_id <> recipient_id)
);

create table public.velocity_chat_messages (
  id bigint generated always as identity primary key,
  singleton boolean not null default true references public.velocity_chat_pair(singleton) on delete cascade,
  sender_id uuid not null references public.profiles(id) on delete cascade,
  client_id uuid not null,
  body text not null check (char_length(btrim(body)) between 1 and 2000),
  sent_at timestamptz not null default clock_timestamp(),
  unique (sender_id, client_id)
);
create index velocity_chat_messages_sender_time on public.velocity_chat_messages(sender_id, sent_at desc);

alter table public.velocity_chat_pair enable row level security;
alter table public.velocity_chat_messages enable row level security;
revoke all on public.velocity_chat_pair, public.velocity_chat_messages from public, anon, authenticated;

create function public.velocity_chat_keep_pair() returns trigger
language plpgsql set search_path = '' as $$
begin
  if new.admin_id is distinct from old.admin_id or new.recipient_id is distinct from old.recipient_id then
    raise exception 'Velocity participants cannot be replaced in an existing thread' using errcode = '22023';
  end if;
  return new;
end;
$$;
revoke all on function public.velocity_chat_keep_pair() from public, anon, authenticated;
create trigger velocity_chat_immutable_members before update on public.velocity_chat_pair
  for each row execute function public.velocity_chat_keep_pair();

-- Every operation below uses the logged-in user, never a client-supplied recipient or sender.
create function public.velocity_chat_thread() returns jsonb
language plpgsql stable security definer set search_path = '' as $$
declare
  actor uuid := auth.uid();
  thread public.velocity_chat_pair;
  counterpart public.profiles;
begin
  select t.* into thread
  from public.velocity_chat_pair t
  join public.profiles a on a.id = t.admin_id and a.role = 'admin'
  where actor in (t.admin_id, t.recipient_id);
  if not found then return null; end if;
  select p.* into counterpart from public.profiles p
    where p.id = case when actor = thread.admin_id then thread.recipient_id else thread.admin_id end;
  return jsonb_build_object(
    'can_customize', actor = thread.admin_id,
    'contact_name', coalesce(nullif(btrim(counterpart.full_name), ''), 'Velocity'),
    'contact_avatar', counterpart.avatar_url,
    'other_read_through', case when actor = thread.admin_id then thread.recipient_read_through else thread.admin_read_through end,
    'messages', (select coalesce(jsonb_agg(jsonb_build_object(
      'id', m.id, 'body', m.body, 'mine', m.sender_id = actor, 'sent_at', m.sent_at
    ) order by m.id), '[]'::jsonb) from (
      select id, body, sender_id, sent_at from public.velocity_chat_messages order by id desc limit 200
    ) m)
  );
end;
$$;

create function public.velocity_chat_post(p_client_id uuid, p_body text) returns boolean
language plpgsql security definer set search_path = '' as $$
declare
  actor uuid := auth.uid();
  thread public.velocity_chat_pair;
  body text := btrim(p_body);
begin
  select t.* into thread
  from public.velocity_chat_pair t
  join public.profiles a on a.id = t.admin_id and a.role = 'admin'
  where actor in (t.admin_id, t.recipient_id) for update of t;
  if not found then raise exception 'Velocity chat access required' using errcode = '42501'; end if;
  if p_client_id is null or body is null or char_length(body) not between 1 and 2000 then
    raise exception 'Invalid message' using errcode = '22023';
  end if;
  if exists (select 1 from public.velocity_chat_messages m where m.sender_id = actor and m.client_id = p_client_id) then
    return true;
  end if;
  if (select count(*) from public.velocity_chat_messages m
      where m.sender_id = actor and m.sent_at >= clock_timestamp() - interval '1 minute') >= 12 then
    raise exception 'Too many messages' using errcode = 'PT429';
  end if;
  insert into public.velocity_chat_messages (sender_id, client_id, body) values (actor, p_client_id, body);
  return true;
end;
$$;

create function public.velocity_chat_seen(p_message_id bigint) returns boolean
language plpgsql security definer set search_path = '' as $$
declare
  actor uuid := auth.uid();
  thread public.velocity_chat_pair;
  other_id uuid;
begin
  select t.* into thread
  from public.velocity_chat_pair t
  join public.profiles a on a.id = t.admin_id and a.role = 'admin'
  where actor in (t.admin_id, t.recipient_id);
  if not found then raise exception 'Velocity chat access required' using errcode = '42501'; end if;
  other_id := case when actor = thread.admin_id then thread.recipient_id else thread.admin_id end;
  if not exists (select 1 from public.velocity_chat_messages m where m.id = p_message_id and m.sender_id = other_id) then
    return false;
  end if;
  -- A user can only acknowledge incoming messages for their own account.
  if actor = thread.admin_id then
    update public.velocity_chat_pair set admin_read_through = greatest(admin_read_through, p_message_id)
      where singleton and admin_id = actor and recipient_id = other_id and admin_read_through < p_message_id;
  else
    update public.velocity_chat_pair set recipient_read_through = greatest(recipient_read_through, p_message_id)
      where singleton and recipient_id = actor and admin_id = other_id and recipient_read_through < p_message_id;
  end if;
  return true;
end;
$$;

revoke all on function public.velocity_chat_thread(), public.velocity_chat_post(uuid, text),
  public.velocity_chat_seen(bigint) from public, anon, authenticated;
grant execute on function public.velocity_chat_thread(), public.velocity_chat_post(uuid, text),
  public.velocity_chat_seen(bigint) to authenticated;
