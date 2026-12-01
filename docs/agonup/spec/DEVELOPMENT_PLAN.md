# AgonUp Backoffice — Development Plan

Stack: **Laravel 13 · Livewire 4 · MySQL 8.4 (Amazon RDS)**
Sources: `agonup_mysql_schema.sql` (first-release schema) and *AgonUp Backoffice Operational Specification v1.0* (12 Oct 2026).
Date: 28 Oct 2026

---

## 1. What we are building

One Laravel application serving two experiences on the same MySQL data:

| Area | Who | URL prefix | Purpose |
|---|---|---|---|
| **AgonUp Admin** | Staff (`staff_assignments`: administrator, moderator, commercial) | `/admin` | Platform-wide users, content, clients, Arenas, moderation, commercial, analytics, administration |
| **Client Backoffice** | Members of an organization (`organization_memberships`) | `/o/{organization}` | Arenas, monthly cycles, challenges, local moderation, analytics, AI intelligence, plan & usage |

The **mobile API** (`api.agonup.com`) is also re-implemented in this codebase, wire-compatible with the current .NET API, on the new schema. Both entry points share the same models and Domain Actions. See **[MOBILE_API_PLAN.md](MOBILE_API_PLAN.md)** for the endpoint mapping, data migration and phases.

---

## 2. Technical stack and conventions

| Concern | Choice | Notes |
|---|---|---|
| Framework | Laravel 13, PHP 8.4+ | App timezone **UTC**; display in cycle `time_zone` |
| UI | Livewire 4 (single-file components), Alpine, Tailwind CSS 4 | **Flux UI** for tables, modals, forms (Pro license recommended for date pickers/charts), or plain Blade components if no license. Visual design (dark + gold, wordmark, components): **[DESIGN_SYSTEM.md](DESIGN_SYSTEM.md)** |
| Charts | ApexCharts (or Chart.js) through an Alpine wrapper | Each chart states its denominator (spec §9, §10) |
| Auth | Laravel Fortify (login, password reset, **2FA mandatory for staff**) | Custom guard over `users.password_hash` |
| Authorization | Gates + Policies over `staff_assignments` / `organization_memberships` | No Spatie: roles already exist in the schema |
| Queues | Redis + Horizon (or SQS on AWS) | Exports, AI retries, notifications, invitation emails |
| Scheduler | `schedule:run` every minute | Cycle expiry, invitation expiry |
| Storage | **S3 in production, local disk in development** | One `media` disk name chosen by env (`MEDIA_DISK=s3` or `local`); code only calls `Storage::disk('media')`. DB stores `media_assets.storage_key` only |
| Mail | SES | Invitations, password reset |
| Tests | Pest 4 against **real MySQL 8.4** (Docker) | CHECK constraints and generated columns are not supported by SQLite |
| Quality | Larastan level 6+, Pint, Rector | CI on every push |
| Monitoring | Sentry/Flare, Laravel Pulse | Feeds the "operational status" panel (§11) |

### 2.1 Fitting Laravel onto the existing schema

The schema is authoritative and does not follow Laravel defaults, so we adapt the models instead of the tables:

- **Baseline migration:** put the SQL file in `database/schema/mysql-schema.sql` so `php artisan migrate` loads it, then add only incremental migrations. Laravel's own tables (`sessions`, `cache`, `jobs`, `failed_jobs`, `job_batches`) go in a separate migration.
- **Base model** `App\Models\Model`: `$dateFormat = 'Y-m-d H:i:s.u'`, `$timestamps` per model (most tables have only `created_at`, some have neither), `const UPDATED_AT = null` where needed.
- **User model:** `getAuthPassword()` returns `password_hash`; no `remember_token` column (add one via migration, or disable "remember me").
- **Enum-like VARCHAR columns** map to PHP backed enums (`AccountState`, `ArenaLifecycle`, `CycleState`, `Visibility`, `ModerationScope`, `AnalysisState`…), cast on the model.
- **Composite FKs** (`challenges(arena_cycle_id, arena_id)`, `(category_id, arena_id)`) mean both columns are always set together; services enforce this.
- **`target_kind` / `target_id` / `scope_key`** are generated columns: never written by Eloquent (`$guarded`).
- **Read replica:** analytics queries use a `mysql_read` connection so they don't load the primary.

### 2.2 File storage

| | Development | Production |
|---|---|---|
| Disk | `local` driver, root `storage/app/media`, `serve => true` | `s3` driver, existing AgonUp bucket (keys like `{userId}/video/…`, `arena/cover/…`) |
| Viewing files | `Storage::disk('media')->temporaryUrl()` (Laravel signs a local URL) | Same call, which returns an S3 presigned URL (CloudFront signed URLs later if needed) |
| Livewire uploads | Temporary uploads on the local disk | `livewire.temporary_file_upload.disk = s3`, so large videos go straight to S3 and don't pass through PHP |
| API uploads | Plain multipart to the app | Presigned PUT + completion call (or the current mechanism once confirmed) |
| Credentials | none | IAM role on the instance/task, **not** long-lived access keys (the current presigned URLs show an IAM user key) |

Storage keys keep the same format in both environments, so data seeded or imported locally behaves the same in production. Keys are never built from user-supplied names; uploads are validated for MIME type and size. Tests use `Storage::fake('media')`.

---

## 3. Architecture

```
app/
  Domain/
    Arenas/        Actions: CreateArenaDraft, ActivateArena, PrepareReplacement, ActivateReplacement, RenewArena
    Cycles/        CycleCalculator (end = +1 calendar month, clamp to last day, in cycle TZ), ExpireCycles
    Challenges/    PublishChallenge (idempotent via publish_request_key), EditPublishedChallenge, AccessCodes, AllowedUsers
    Moderation/    HideLocally, RestoreLocally, GlobalAction (hide/restore/remove/suspend), ReportToAgonUp, ResolveCase
    Commercial/    RecordCoverage, SetCycleAllowance, AddCapacity, CorrectUsage, DecideCapacityRequest
    Organizations/ CreateOrganization, InviteMember, AcceptInvitation, RevokeMembership, ToggleAiModule
    Users/         SuspendUser, RestoreUser
    Analytics/     MetricQuery objects (one class per metric in spec §9), CsvExporter
    Ai/            RetryAnalysis, CoverageQuery, DistributionQuery
    Audit/         ActivityLogger (activity_log), ModerationLogger (moderation_actions)
  Livewire/        Admin/*, Client/*, Shared/*
  Policies/        One per model + scope checks
```

Rules applied everywhere:

1. **All state changes go through Action classes**, never directly from Livewire components. Each action runs in `DB::transaction`, writes its audit row, and returns a result object (success or a blocked reason with the next available action — spec §2 "Feedback").
2. **Shared counters lock first.** `AddCapacity` and `CorrectUsage` do `SELECT … FOR UPDATE` on `arena_cycles`, the same as the API's submission transaction.
3. **Idempotency:** capacity changes use `capacity_adjustments.request_key`; challenge publish uses `publish_request_key`. Livewire generates the key when the form opens, so a double click returns the same result.
4. **Tenant scoping:** middleware resolves `{organization}`, checks active membership (or staff access), and binds `CurrentOrganization`. Every client query goes through an `OrganizationScope`. Admins "entering a client workspace" use the same client components with extra admin actions enabled.
5. **Public eligibility** lives in one query scope (`Submission::publiclyVisible()`, `Challenge::publiclyAccessible()`), combining global visibility, local visibility, challenge suspension, Arena suspension and cycle state. Analytics "Visible submissions" and rankings reuse it.

---

## 4. Roles and permissions matrix

| Ability | Administrator | Moderator | Commercial | Client member |
|---|:-:|:-:|:-:|:-:|
| Admin overview / global search | ✓ | ✓ | ✓ | – |
| View private user fields (email) | ✓ | – | – | – |
| Suspend / restore user | ✓ | ✓ | – | – |
| Global content hide/restore/remove | ✓ | ✓ | – | – |
| Suspend / restore challenge or Arena | ✓ | ✓ | – | – |
| Create orgs, invitations, memberships | ✓ | – | ✓ | – |
| Coverage, allowances, capacity, AI modules | ✓ | – | ✓ | – |
| Staff accounts & permissions | ✓ | – | – | – |
| Activity log | ✓ | own | own | – |
| Own org Arenas/challenges/local moderation/analytics/usage | (via workspace) | – | read | ✓ |

- Organization-scoped staff assignments (`staff_assignments.organization_id`) restrict a moderator or commercial operator to one client.
- Permissions are checked on **every** request, action, search result and export, including direct URLs (Livewire `mount()` + every action method call `authorize`).
- Revocation is immediate: membership/staff state is re-checked per request, never cached in the session.

---

## 5. Screen inventory

### AgonUp Admin (`/admin`)
1. **Overview**: KPI tiles (users, new, active, challenges, submissions, votes, active/expired Arenas, enabled clients), attention lists (expiring cycles, exhausted quotas, open cases). Filters: period, client, Arena, challenge, country. Each tile links to its filtered list.
2. **Global search**: one field; exact-ID lookup by prefix (`u:123`, `c:45`, or numeric across types), text search on username, org name, challenge title; email for authorized staff. Grouped results.
3. **Users**: list + detail (profile, challenges, submissions, Arena participation, moderation history). Suspend/restore with reason.
4. **Challenges**: list (independent vs Arena filter) + detail (rules, parent video, submissions, ranking, analytics, moderation history). Edit permitted fields, suspend/restore, global visibility.
5. **Submissions**: list with thumbnails + detail (video player, author, relationships, action history).
6. **Clients**: list + detail tabs Team / Arenas / Usage / Analytics / Commercial. Enable/suspend access, enter workspace.
7. **Arenas**: list (active/draft/expired/suspended) + detail; suspend/restore.
8. **Analytics**: Overall, Users, Content, Arenas, Clients views, with comparison to the previous period and CSV export.
9. **Moderation**: case queue (Open/Resolved), target preview, actions, resolution.
10. **Commercial management**: per org coverage, contract ref, dates, cycle allowances, usage, modules; capacity requests inbox.
11. **Administration**: staff, permissions, memberships, invitations, activity log with filters, operational status (uploads, analytics refresh, AI failures + safe retries), app config (`app_config`), reaction/report types.

### Client Backoffice (`/o/{org}`)
1. **Overview**: active/preparing Arenas, deadlines, usage, unique participants, votes, recent activity; empty state shows "Create Arena".
2. **Arenas**: list → Arena workspace (Overview, Challenges, Submissions, Analytics, Settings) with a **cycle selector** (past cycles read-only).
3. **Create/Edit Arena**: draft save, logo/cover upload, brand color, sponsor, ordered categories, cycle preview with TZ, read-only allowance, **preview + activation checklist**.
4. **Challenges**: create (from Arena context), review screen, publish, edit permitted fields; detail with Submissions / Ranking / Analytics tabs; allowed-users management.
5. **Submissions / Moderation**: filter by Arena, cycle, challenge, visibility; hide/restore locally with reason; Report to AgonUp.
6. **Analytics**: three levels (all Arenas, Arena+cycle, challenge) plus multi-challenge comparison; CSV export without private data.
7. **AI Intelligence**: coverage, processing status, distributions with denominators and "Unknown".
8. **Plan & Usage**: per Arena/cycle: base, added, used, remaining, %, notices, Request capacity, Renew.
9. **Team & Settings**: org info, members (read-only; AgonUp manages invitations in v1), notifications.

Shared UI rules (spec §2) are implemented once in reusable components:
`<x-data-table>` (search, filters, sort, pagination, **filters kept in URL** via Livewire `#[Url]`), `<x-context-bar>` (org → Arena → cycle with TZ), `<x-entity-link>` (clickable user/challenge/Arena/client), `<x-state>` (loading / no results / no activity / error), `<x-cycle-date>` (date + TZ label), `<x-action-result>` (outcome or blocked reason + next action).

---

## 6. Key business logic to get right

| Rule (spec §) | Implementation |
|---|---|
| Cycle end = start + 1 calendar month, clamp to month end (§5) | `CycleCalculator` using `CarbonImmutable::addMonthNoOverflow()` in the cycle's TZ, converted to UTC and stored at activation. Unit tests for Jan 31, Feb 29, DST changes |
| End timestamp exclusive (§2) | All checks use `now() < ends_at` |
| Activation requires coverage + required fields (§5) | `ActivateArena` checks an active `commercial_coverages` row spanning the cycle, name/description present, planned cycle exists; otherwise returns the list of missing items |
| Expiry (§5) | Scheduled `ExpireCycles` job every minute: `cycle_state=expired`, Arena `lifecycle_state=expired` if no newer active cycle; idempotent |
| Prepare next / Activate replacement (§5) | New draft Arena with `replaces_arena_id`; activation creates its cycle and marks it current. The old Arena stays active until its own `ends_at` |
| Renew (§5) | New `arena_cycles` row (`cycle_number+1`, zero usage, new allowance); old challenges remain linked to the old cycle (history) |
| Publish challenge (§6) | Validate fields, `media_assets.upload_state='usable'`, creator membership, active cycle, `ends_at > now` and `<= cycle.ends_at`; reuse `publish_request_key`; record `analytics_events(challenge_published)` |
| Locked after publish (§6) | `EditPublishedChallenge` whitelists title/description only; logs previous/new values in `activity_log` |
| Capacity (§7) | `capacity = base_allowance + added_capacity`; `remaining = max(0, capacity − used)`; increase locks the cycle, inserts the adjustment with `request_key`, links the `capacity_request`, logs it |
| Hide ≠ refund (§7) | Moderation never touches `used_submissions` or quota charges |
| Local vs global visibility (§8) | Separate columns; local restore is blocked when global is not `visible`; every change writes `moderation_actions` with previous/new state |
| Unique users in aggregates (§9) | Metrics use `COUNT(DISTINCT …)` at each level, never sums of child totals |
| Missing data shows "Not available" (§9) | Metric objects return `null` vs `0` explicitly; views render `null` as "Not available"; % change hidden when the previous value is 0 |
| No private data in client exports (§9) | Export column whitelist per audience; tested |
| AI never affects ranking (§10) | Ranking query uses only `votes.vote_state='valid'` and the public-eligibility scope |

---

## 7. Schema gaps and questions to resolve before/while building

These came up while mapping the spec onto the schema. Each needs a decision (suggested answer in *italics*).

1. ~~Who owns migrations?~~ *Resolved: the API now lives in this codebase, so this repo owns the schema.*
2. **Backoffice login for social-only users.** Members invited by email may have no `password_hash` (TikTok/X users may have no email at all). *Proposal: invitation acceptance sets a password and verifies the email; staff require 2FA.* Alternative: magic-link login.
3. **Default cycle allowance per organization/Arena.** The spec says AgonUp sets "the submission allowance for each Arena cycle", but there is no column for the allowance of a future cycle before it exists. *Proposal: add `organizations.default_cycle_allowance` or `commercial_coverages.cycle_allowance`.*
4. **Coverage ↔ Arenas.** Commercial screen shows "covered Arenas", but `commercial_coverages` is per organization only. *Confirm: coverage applies to all of the org's Arenas.*
5. **Which Arena is current.** After "Activate replacement", is the old Arena just `expired`? *Proposal: yes; `replaces_arena_id` chain gives history.*
6. **Suspended users' existing content.** The spec blocks creating/submitting/voting; does it also hide their content? *Proposal: no, content stays unless moderated separately.*
7. ~~Staff 2FA columns~~ *Done: added `two_factor_secret`, `two_factor_recovery_codes`, `two_factor_confirmed_at` to `users` (migration `…000002`).*
8. ~~`remember_token`~~ *Done: added to `users`.*
16. **Schema bug fixed.** `media_assets.storage_key VARCHAR(1024)` with a UNIQUE index exceeds InnoDB's 3072-byte key limit (utf8mb4) and fails on MySQL 8.0 and 8.4. In our copy of the schema, uniqueness is enforced on a generated `storage_key_hash` (SHA-256) column instead. *The original file in `docs/` is unchanged; tell whoever owns it.*
9. **Media pipeline.** Who transcodes uploaded videos and generates thumbnails / flips `upload_state` to `usable`? *Proposal: a queued Laravel job (FFmpeg) that works on both disks; switch to MediaConvert later if volume requires.*
10. **AI workers.** Does the backoffice run the AI analysis or only display it and enqueue retries? *Assume a separate worker; the backoffice resets `analysis_state='queued'` and pushes a message.*
11. **Analytics freshness.** Direct queries on `analytics_events` will get slow. *Start with indexed live queries on the read replica; add `daily_metrics` rollup tables + a scheduled job when volumes demand. "Last updated" shows rollup time.*
12. **Quota-reached notification** is created by the API's submission transaction. After an increase and a second exhaustion, the unique key `(arena_cycle_id, notification_code)` blocks a second notice. *Confirm "first time only" is intended.*
13. **Admin "edit permitted challenge fields"**: same whitelist as clients, or can admins edit more? *Proposal: same whitelist; anything else = suspend + new challenge.*
14. **Hosting.** RDS is fixed; app hosting is not (Laravel Cloud, Forge on EC2, or ECS). *Decide in Phase 0.*
15. **Design scope.** The partner dashboard design has a "Sponsor report" and no Submissions, Plan & Usage or Team screens. *Proposal: the spec's navigation with the design's visuals; Sponsor report deferred (spec §13). Ask for the official SVG logo.*

---

## 8. Delivery phases

Rough estimates for 1 senior Laravel developer + part-time designer/QA. Each phase ends with a demo on staging.

### Phase 0: Foundations (1.5 weeks)

**Status (28 Oct 2026): phases 0–7 built and tested (143 tests, Pint and PHPStan clean).** Phase 0: project, schema, models, auth, 2FA enrolment and enforcement, password recovery, audit log, CI. Phase 1: users, challenges, submissions, global search, global moderation. Phase 2: clients, invitations, commercial (coverage, capacity, AI modules), staff, activity log. Phase 3: Arenas and monthly cycles (draft, activate, prepare replacement, renew, expiry), plan and usage. Phase 4: challenge creation and publication, local moderation, escalation, moderation queue. Phase 5: analytics and CSV exports. Phase 6: AI intelligence and operations. Phase 7: authorization matrix, security headers, throttles, runbook. **Not done:** see 'Known gaps' at the end of this file.

- Create the Laravel 13 project, Livewire 4, Tailwind 4, Flux, Pest, Larastan, Pint, CI (GitHub Actions with a MySQL 8.4 service).
- Docker/Sail local env: MySQL 8.4, Redis, Mailpit. Files go on the local `media` disk (no S3 locally).
- Load the schema dump; Laravel system tables; seeders + factories for every table (realistic fixture: 3 orgs, 6 Arenas, cycles, 200 challenges, 5k submissions, votes, events).
- Base model, enums, all Eloquent models with relations and casts.
- Auth (Fortify): login, password reset, staff 2FA; `CurrentOrganization` middleware; policies skeleton.
- Layouts: admin shell, client shell, shared components from §5, built on the tokens and components in [DESIGN_SYSTEM.md](DESIGN_SYSTEM.md).
- Audit: `ActivityLogger`, `ModerationLogger`.
- Resolve open questions 1, 2, 3, 7, 8, 14.

### Phase 1: Admin core: users, content, search (2 weeks)
- Admin overview (counts only, no charts yet).
- Global search.
- Users list/detail + suspend/restore.
- Challenges list/detail, submissions list/detail, video playback via signed S3/CloudFront URLs.
- Global moderation actions on content, challenge suspension.

### Phase 2: Clients, onboarding, commercial (2 weeks)
- Clients list/detail tabs; create organization, main contact.
- Invitations (token hash, expiry, resend), acceptance flow, membership revoke.
- Commercial management: coverage, allowances, add capacity (idempotent, locked), usage correction, capacity requests inbox.
- AI module toggles per org.
- Staff management + activity log screen.

### Phase 3: Client Arenas and cycles (2.5 weeks)
- Client overview, Arena list, Arena workspace with cycle selector.
- Create/edit Arena draft, direct S3 uploads (logo, cover), categories with drag-sort, preview, activation checklist.
- `CycleCalculator`, `ActivateArena`, `PrepareReplacement`, `ActivateReplacement`, `RenewArena`, scheduled `ExpireCycles`.
- Admin Arena list/detail + suspend/restore.
- Plan & Usage screen, notices, Request capacity.

### Phase 4: Client challenges and moderation (2 weeks)
- Create challenge (parent video upload + usable-state wait), review, idempotent publish.
- Restricted participation: allowed-users picker (search existing accounts); access codes management if needed for `code` participation.
- Edit permitted fields with logging.
- Challenge detail tabs: submissions, ranking (valid votes, public-eligibility scope).
- Client moderation list, hide/restore locally, Report to AgonUp → admin moderation queue, case resolution.

### Phase 5: Analytics and exports (2.5 weeks)
- Metric query classes for every §9 definition, with tests on the fixture data set.
- Admin analytics views (Overall/Users/Content/Arenas/Clients), comparison with the previous period, incomplete-period labels.
- Client analytics: three levels + multi-challenge comparison, equal-length periods.
- Charts; "Not available" handling; Last updated.
- Queued CSV export (`LazyCollection` streaming, download link via notification), audience-based column whitelist.
- Performance pass: EXPLAIN on every metric, add indexes/rollups if needed (incremental migrations).

### Phase 6: AI intelligence and operations (1.5 weeks)
- Client AI screen: coverage, status, distributions (environment, brands, participation setting, activity) with denominators and Unknown.
- Admin AI operations: failures list, per-video results review, safe retry.
- Administration → operational status panel (uploads stuck in pending, failed jobs, AI failures, analytics refresh age).

### Phase 7: Hardening and launch (1.5 weeks)
- Authorization test suite: every route/component × every role × foreign organization (expect 403/404).
- Concurrency tests: two capacity increases with the same `request_key`; publish double-submit; cycle expiry while editing.
- Accessibility and responsive pass, Spanish/English (`lang/` files) if needed.
- Security review (CSRF, signed URLs, rate limits on login, upload MIME/size validation), backups, RDS parameter check (`time_zone = '+00:00'`).
- Staging UAT with Roberto/Michele, production deploy, runbook.

**Backoffice total: ~15–16 weeks** for one developer.

**With the mobile API** (phases A0–A6 in [MOBILE_API_PLAN.md](MOBILE_API_PLAN.md), ~11–12 weeks, rebuilt black-box because the .NET source is not available): ~27 weeks for one developer, or **~14–15 weeks with two** (one on the backoffice, one on the API, both after the shared Phase 0). Because the mobile apps write submissions, the API's join/quota transaction (A2) and the data ETL (A5) should be done before backoffice Phase 5, so analytics runs on real data.

---

## 9. Testing strategy

- **Unit:** `CycleCalculator` (month-end clamping, leap years, DST), capacity math, metric definitions, eligibility scope.
- **Feature (Pest + Livewire testing):** every Action's happy path, each blocked reason, the audit rows written.
- **Authorization matrix:** data-provider tests generated from the §4 matrix, including direct-URL access to other organizations' IDs.
- **Concurrency:** parallel processes against MySQL to prove the `FOR UPDATE` locks and unique keys stop duplicates.
- **Browser (Pest 4 browser testing):** onboarding → create Arena → activate → publish challenge → moderate → export.
- **Data:** factory states that model each spec scenario (expired cycle, exhausted quota, globally removed submission, suspended Arena).

---

## 10. Out of scope (spec §13): keep extensible, don't expose

Differentiated client roles, country/age participation filters, scheduled publication, automatic monthly replacement, online purchasing/invoicing, preventive quota thresholds, advanced formatted reports, AI recommendations/chat, performance scoring, rule-compliance/manipulation detection, selectable AI ranking, personal vs brand account differences.

Design hooks that keep these cheap later: role code on memberships (add a column later), `participation_type` enum already extensible, Action classes ready to be called from a scheduler, metric classes independent of the UI.

---

## 11. Immediate next steps

1. Answer the questions in §7 (at least 1, 2, 3, 7, 14).
2. Decide on Flux UI Pro license and hosting.
3. The .NET source is not available. Instead, get two production test accounts, a test phone with the current app, a database dump and S3/AWS access (see [MOBILE_API_PLAN.md §3b, §4.1](MOBILE_API_PLAN.md)).
4. Start Phase 0.


---

## 12. Status after the second build (28 Oct 2026)

Closed since the first build: admin analytics content-state filter, Sponsor report (client, printable), Content-Security-Policy, media pipeline (probe, thumbnail, usable/failed), AI worker (Claude vision on the thumbnail frame, retries, safe with several workers), multi-process concurrency tests, the mobile API decisions (see MOBILE_API_PLAN.md), legacy import with ASP.NET password hash support, and contract tests against recorded live responses.

Still open:
- **Browser (end-to-end) tests** are not set up: they need a Playwright browser download. Pages are covered by feature tests, the authorization matrix and a manual browser pass.
- **Analyzers** other than Claude, and OCR/video-level analysis beyond the thumbnail frame.
- **Legacy relation table names** in `config/legacy.php` are assumptions until checked against the real dump (`legacy:import --check`).
- **Mobile API response bodies** not visible on the live API (login success, most error codes) are best guesses; extend `tests/fixtures/legacy` with recordings from the test accounts and the contract test will flag differences.
- **Social sign-in** endpoints are not built (provider app credentials and the apps' current flow are needed).
