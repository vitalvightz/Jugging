# Competitor analysis: CoachLogik

Status: public pass done (2026-12-08). The authenticated pass is waiting on a
trial-account HAR recording (see "Next: authenticated pass").

CoachLogik (coachlogik.com, app at app.coachlogik.com) is a coaching platform
for strength and weightlifting coaches. Plans are $49.98 / $99.98 / $159.98 a
month (10 / 25 / 50–200+ clients), each with a 7-day trial. It advertises an
AI "Co-Pilot" for programming, video annotation with voice-over, messaging,
yearly planning, volume/load/intensity analytics, team management and client
billing.

## Method and guardrails

- Tool: REA 7.0.0 (`npx rea-agents`), command `analyze-web-bundle` over CDP
  against a headless Chromium on the public `/login` page. It captured and
  statically analysed 29 scripts; analysis was partial, with 6 limitations
  REA reported. Nothing was executed beyond what a browser loads for an
  anonymous visitor.
- We only look at what any visitor, or our own trial account, can see. No auth
  bypass, no probing of other tenants, no high-volume requests.
- Their terms (Nov 2024, s.4) forbid reproducing content or creating derivative
  works. This document describes behaviour. Anything we build is designed and
  written independently. No code, copy, images or exercise content are reused.
- Public client keys found in the bundle (payments, analytics, error
  reporting) are deliberately not reproduced here.

## Findings from the public pass

Each item cites its evidence: the REA evidence record and the chunk that
contains it.

### Stack

| Layer | Finding | Evidence |
|---|---|---|
| Frontend | Next.js (App Router chunks) + React, MUI and AWS Amplify UI theme tokens | REA `vendor_fingerprint` Next.js (high), React (medium); `/_next/static/chunks/*` |
| Auth | AWS Cognito via Amplify, OAuth code flow with Google and Apple sign-in; scopes `openid email phone profile` | Amplify config in chunks; `/images/signup-login/{GoogleIcon,Apple-Icon}` |
| API | One GraphQL endpoint `https://api.coachlogik.com/v1/graphql` plus a `wss://` endpoint for the same path, so they use GraphQL subscriptions for realtime | `ClientEnv.NEXT_PUBLIC_GRAPHQL_ENDPOINT` / `_WSS_ENDPOINT` |
| GraphQL server | Hasura-style schema: `where: {_eq/_neq/_in}`, `update_users_by_pk(pk_columns, _set)`, `*_aggregate`, `users_set_input`, `bigint` IDs, `/v1/graphql` path | REA `graphql:query` / `graphql:mutation` endpoints (9) |
| Media | Separate media domain `media.coachlogik.com` | `NEXT_PUBLIC_MEDIA_DOMAIN` |
| Payments | Stripe (live publishable key, Stripe Elements theming per team) | `NEXT_PUBLIC_STRIPE_PUBLISHABLE_KEY`, `stripeTheme` |
| Analytics / errors | Mixpanel, GA4, Sentry, Meta Pixel per team | ClientEnv; team `tracking.metaPixelId` |
| Environments | `staging.coachlogik.com` alongside prod; dev team IDs offset by 100000000 | OAuth redirect list; `teamId: {prod, dev}` |
| Native apps | Athlete mobile app (`coachlogikathlete://`) plus white-label app schemes per team (`teamaita://`, `threxus://`) | OAuth `redirectSignIn` list |

### Data model visible from the login page

GraphQL operations in the login bundle: `FetchUserData`,
`FetchUserDataByEmail`, `FetchUserDataByCognitoID`, `FetchUserProfiles`,
`GetAllProgramsForUser`, `UpdateProfile`, `MarkCoachOnboardingComplete`,
`MarkAthleteOnboardingComplete`, `UpdateUserPlatformBillingCustomerID`.

- **users**: one table for coaches and athletes. Identity is keyed by
  `cognitoID` and `emailID`. Profile fields cover sex, DOB, weight, height and
  units. There are two onboarding flags (`hasCompletedCoachOnboarding`,
  `hasCompletedAthleteOnboarding`), so the same account can be coach and
  athlete. `platformBillingCustomerID` is a Stripe customer ID stored on the
  user.
- **user_public_profiles**: a separate, restricted view (name and avatar only)
  for showing other users, such as roster and chat participants.
- **programs** (per user, soft-deleted / archived): `name`, `color`,
  `startDate`/`endDate`, `description`, `creatorTeamID`, plus per-program
  overrides: `releaseScheduleOverride` (drip-release workouts to the athlete),
  `defaultUnitOverride`, `lockProgramEditsOverride` (stop athletes editing),
  `showLoadPredictionsOverride` (predicted loads shown to the athlete).
- **programPhases** (ordered blocks within a program: name, dates, colour,
  `sortOrder`) and **workouts** (dated, with `max(date)` aggregated to show the
  program's last scheduled day). Program → Phase → Workout is their
  periodisation backbone, and it is what the "yearly planning" view sits on.

### Teams, white-label and billing

The bundle has a hard-coded team registry (two teams today). Each entry has:

- `teamId`, a custom `appScheme` (its own branded mobile app), branding (logo,
  CSS theme class, Stripe checkout theme colours)
- `billing.selfServePlans`: monthly and yearly Stripe prices, with
  upgrade/downgrade links and time-boxed coupon offers (percent off, start/end
  dates, new-subscriptions-only)
- `tracking.metaPixelId` and `signup: {joinTrialDays: 7, joinGroupId}`. A public
  sign-up drops new athletes into a team group with a free trial.

So "client billing" is coaches selling subscriptions to their own athletes
through Stripe. The largest coaches get a white-label app. This is a B2B2C
model that UNLXCK does not have.

### Routes visible before login

`/login`, `/signup`, `/forgot-password`, `/reset-password`, `/verify-success`,
`/app-signin` (hand-off into the native app), `/profile`, `/admin`,
`/first-time-events`, `/monitoring` (Sentry tunnel). Feature routes (programming,
video, chat, analytics) load only after login. Getting those is the job of the
authenticated pass.

## Gap matrix against UNLXCK

| CoachLogik feature | UNLXCK today | Status | Notes / effort |
|---|---|---|---|
| Programming + AI Co-Pilot | Deterministic planner + LLM Stage 2 for athletes (`fightcamp/`, `api/generation/`); coach builder is manual (`docs/coach-plan-assignment.md`) | Partial | AI assist inside the coach builder reusing Stage 1. Medium. How their Co-Pilot is invoked is still unknown, pending HAR |
| Program → phase → workout periodisation, yearly view | Per-camp phases (GPP/SPP/taper) and calendar; no multi-camp season view | Partial | Season / annual view across camps. Medium |
| Release schedule, lock edits, load predictions per program | Not present as coach-controlled toggles | Missing | Small–medium each; load predictions could build on the workload model |
| Video annotation + voice-over | Private exercise video and training attachments (`docs/private-exercise-video.md`); no drawing or voice-over | Missing | Large (canvas overlay + audio track + media worker). Pending HAR on their storage and processing pipeline |
| Messaging | Full coach chat (`docs/coach-chat.md`): receipts, reactions, photos, voice notes, session cards, nudges | Have | They use GraphQL subscriptions over WSS; we're at parity or ahead |
| Analytics (volume / load / intensity) | Athlete history and progress trends (`docs/history-training-progress.md`); no coach-facing load or intensity charts | Partial | Coach analytics tab over `session_logs` / `exercise_logs`. Medium |
| Team management / white-label | Coach roster and consent connections (`docs/coach-workspace.md`); `/gym-owner` placeholder; no org table | Missing | Org/team schema + roles. Large. White-label apps are a later step |
| Client billing (coach sells to athletes) | No payments ("Billing arrives with subscriptions") | Missing | Stripe Connect for coach-to-athlete billing. Large; needs legal/tax review |
| Dual coach/athlete accounts | Single `profiles.role`; admins coach through connections | Partial | Low priority |

## Recommended priorities

1. **Coach analytics** (load / volume / intensity per athlete). We already hold the data, so this is the fastest visible gap to close.
2. **Coach controls on assigned plans** (release schedule, lock edits). These are small and make the existing plan-assignment flow coach-grade.
3. **AI assist in the coach builder.** This is our differentiator, because our planner is combat-specific and injury-aware.
4. **Team / gym accounts**, then **coach-to-athlete billing**, which depends on 4.
5. **Video annotation**: high effort, and worth doing after the HAR shows how they built it.

## Next: authenticated pass

1. Start a CoachLogik trial and open DevTools → Network ("Preserve log" on).
2. Walk through each feature once: create a program with phases, use the
   Co-Pilot, annotate a video with voice-over, send a message, open the yearly
   plan, open analytics, invite a team member or athlete, open billing.
3. Save as HAR and upload it to the session. It contains your session tokens,
   so it stays in the scratchpad and is never committed.
4. Run `rea inspect-web-network-capture` and
   `rea compare-static-and-observed-endpoints` on it. Fill in each feature's
   flow, GraphQL operations, media pipeline and how the Co-Pilot is called,
   then update the matrix above.
