import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { createRequire } from "node:module";
import { resolve } from "node:path";

const require = createRequire(resolve(process.env.PGLITE_ROOT ?? "web", "package.json"));
const { PGlite } = require("@electric-sql/pglite");
const db = new PGlite();
const admin = "00000000-0000-4000-8000-000000000001";
const recipient = "00000000-0000-4000-8000-000000000002";
const otherAdmin = "00000000-0000-4000-8000-000000000003";
const other = "00000000-0000-4000-8000-000000000004";
const uuid = (n) => `10000000-0000-4000-8000-${String(n).padStart(12, "0")}`;

await db.exec(`
  create role anon; create role authenticated;
  create schema auth;
  create function auth.uid() returns uuid language sql stable as $$
    select nullif(current_setting('request.jwt.claim.sub', true), '')::uuid
  $$;
  create table public.profiles (id uuid primary key, role text not null, full_name text, avatar_url text);
  insert into public.profiles values ('${admin}', 'admin', 'Dispatcher', null),
    ('${recipient}', 'athlete', 'Recipient', null), ('${otherAdmin}', 'admin', 'Other Admin', null),
    ('${other}', 'athlete', 'Other Account', null);
`);
await db.exec(await readFile(new URL("../../supabase/migrations/20261212182400_velocity_chat.sql", import.meta.url), "utf8"));

async function as(user, query, params = []) {
  await db.query("select set_config('request.jwt.claim.sub', $1, false)", [user ?? ""]);
  await db.exec(user ? "set role authenticated" : "set role anon");
  try { return (await db.query(query, params)).rows[0]?.result; }
  finally { await db.exec("reset role"); }
}

const list = (who) => as(who, "select public.velocity_chat_thread() as result");
const post = (who, n, body) => as(who, "select public.velocity_chat_post($1, $2) as result", [uuid(n), body]);
const seen = (who, id) => as(who, "select public.velocity_chat_seen($1) as result", [id]);
assert.equal(await list(admin), null, "unconfigured environment has no access");
await db.query("insert into public.velocity_chat_pair(admin_id, recipient_id) values ($1,$2)", [admin, recipient]);
assert.equal((await list(admin)).contact_name, "Recipient");
assert.equal((await list(admin)).can_customize, true);
assert.equal((await list(recipient)).can_customize, false);
for (const stranger of [other, otherAdmin]) {
  assert.equal(await list(stranger), null);
  await assert.rejects(post(stranger, 1, "not allowed"), /Velocity chat access required/);
  await assert.rejects(seen(stranger, 1), /Velocity chat access required/);
}
await assert.rejects(list(null), /permission denied/);
await assert.rejects(as(admin, "select * from public.velocity_chat_messages"), /permission denied/);
await assert.rejects(post(admin, 1, "   "), /Invalid message/);
await assert.rejects(post(admin, 1, "x".repeat(2001)), /Invalid message/);

assert.equal(await post(admin, 1, " hello "), true);
assert.equal(await post(admin, 1, "retry payload must not overwrite"), true);
const incoming = (await list(recipient)).messages;
assert.equal(incoming.length, 1);
assert.equal(incoming[0].body, "hello");
assert.equal(incoming[0].mine, false);
assert.ok(Date.parse(incoming[0].sent_at) > 0);
assert.equal((await list(admin)).other_read_through, 0, "fetching is not a read receipt");
assert.equal(await seen(admin, incoming[0].id), false, "sender cannot mark their own message as read");
assert.equal(await seen(recipient, 1000), false);
assert.equal(await seen(recipient, incoming[0].id), true);
assert.equal((await list(admin)).other_read_through, incoming[0].id);

assert.equal(await post(recipient, 2, "reply"), true);
assert.equal((await list(admin)).messages[1].mine, false);
await assert.rejects(as(admin, "update public.velocity_chat_messages set sent_at = '2020-01-01'"), /permission denied/);
await assert.rejects(db.query("update public.velocity_chat_pair set recipient_id = $1", [other]), /participants cannot be replaced/);

for (let n = 3; n < 14; n++) assert.equal(await post(admin, n, "more"), true);
await assert.rejects(post(admin, 14, "rate limited"), /Too many messages/);
await db.query("update public.profiles set role = 'athlete' where id = $1", [admin]);
assert.equal(await list(admin), null, "role revocation denies reads");
assert.equal(await list(recipient), null, "both accounts fail closed after admin revocation");
await db.close();
console.log("Velocity chat SQL: access, delivery, immutable records, idempotency, receipts and rate limit passed");
