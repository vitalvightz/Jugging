# Velocity Live chat

**Inactive:** The account link was removed with no messages saved. The web app now exposes only the unsent admin draft. The applied database migration remains in history.

One separate in-app conversation between a designated administrator and one designated recipient. It uses existing UNLXCK authentication but no coach connection, coach inbox, email, or push notification. The recipient opens `/velocity/chat` after signing in. The administrator opens **Admin → Velocity Live**.

## Provisioning

1. Apply `20261212182400_velocity_chat.sql` through the usual migration workflow. It does not configure any participant.
2. Resolve and verify the two application profile IDs privately. Confirm the sender has the `admin` role. With database operator access only, insert one row into `public.velocity_chat_pair` with `admin_id` and `recipient_id`. Do not commit the IDs, logins, or environment credentials. Participant IDs cannot be replaced in an existing thread.
3. Deploy the web routes and verify both sign-ins. Before sending a test message, agree on its text and intended in-app recipient. No message is sent merely by provisioning.

The administrator can change the displayed contact name, own display name and contact photo in their browser. This does not change an account profile, receiver, or stored message. Messages receive a server timestamp upon insertion and cannot be edited or backdated from the app. A read receipt advances only when the authenticated other account acknowledges a rendered incoming message. “Read” means the other account's inbox marked it seen, not that a person confirmed reading every word.

Do not delete the pair to troubleshoot delivery: removal cascades to its message history. To roll back the interface without deleting records, revert the web change; remove API access only through a separate reviewed migration.

## Offline verification

- `PGLITE_ROOT=<isolated install of @electric-sql/pglite> node tests/sql/velocity_chat.test.mjs`
- `cd web && npm run typecheck`
- `cd web && npm run test:e2e -- chat-preview.spec.ts` with the usual test-safe Supabase placeholders.
