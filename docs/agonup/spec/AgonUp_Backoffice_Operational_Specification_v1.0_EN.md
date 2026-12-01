<!-- Converted from AgonUp_Backoffice_Operational_Specification_v1.0_EN.docx (client, received 2026-11-04). Text only; the original is in ../local/. -->

# AgonUp — Backoffice Functional Specification v1.0

Screens, actions and operating rules

For Roberto, Michele and the development team | 12 October 2026

## 1 What to build

Build two backoffice experiences on the same platform data. AgonUp Admin controls the whole platform. The Client Backoffice lets each client create and manage its own monthly Arenas and challenges, moderate submissions and read its results. The sections below define the first-release behavior. Later features are listed separately in section 14.

### Core structure

Client organization → Arena → Monthly cycle → Challenge → Submissions.

A challenge can also exist independently of an Arena. Each challenge contains one original video, the parent, and the participants’ submissions, the children. Each submission belongs to one challenge and one user.

An organization is the commercial owner of its Arenas. Personal and brand accounts continue to use the same current account functionality. A user gains client-backoffice access through membership of an organization.

### Core operating rules

- All users can create public challenges. Inside an Arena, only the client’s authorized team can create challenges.

- A client can own multiple Arenas. Each Arena has its own dashboard; the client also has an aggregate dashboard across its Arenas.

- Arenas run in monthly cycles. Clients prepare the next cycle in advance, replace the Arena or retain its identity and refresh its challenges.

- Arena challenges also appear in the general AgonUp feed. Feed visibility does not override participation restrictions.

- There is no commercial limit on challenge count. The monthly commercial allowance counts submissions, not unique participants.

- Each user can publish one submission per challenge. Submissions are published immediately and moderated afterwards.

- Challenge rankings use community votes. AI analysis is separate from ranking.

- Clients can hide submissions from their Arena. Global suspension and removal belong to AgonUp.

## 2 Navigation and common interface behavior

### AgonUp Admin navigation

Overview; Global Search; Users; Content, with Challenges and Submissions; Clients; Arenas; Analytics; Moderation; Commercial Management; Administration.

### Client Backoffice navigation

Overview; Arenas; Challenges; Submissions; Analytics; AI Intelligence; Plan and Usage; Team and Settings.

### Shared screen rules

Lists: provide search, relevant filters, sorting and pagination. Each row opens a detail screen. Keep the selected filters when the operator returns to the list.

Context: display the selected organization, Arena and cycle. A client user sees only their organization’s data. In the AgonUp view, selecting a client opens that client’s workspace with additional administrative actions.

Relationships: make the author, challenge, Arena and client clickable wherever they appear. A submission must be reachable directly by ID and through its parent challenge.

Feedback: after an action, show the outcome and update the affected state or counter. For a blocked action, explain the reason and the next available action. Separate loading, no results, no activity and service-error states.

Dates: display the Arena cycle’s time zone beside its dates. Apply the same start and end timestamps to access checks, usage and analytics. The end timestamp is exclusive: new participation is not accepted at or after that instant.

History: separate current activity from previous cycles. Keep previous cycles available in backoffice filters without adding their challenges to the current public Arena.

## 3 AgonUp Admin screens

### Overview

Shows: registered users, new users, active users, published challenges, submissions and votes; active and expired Arenas; enabled clients; expiring cycles and exhausted submission allowances.

Filters: period, client, Arena and challenge. Include country where an account country is available. Each count opens the corresponding filtered list.

Actions: open an item requiring attention, enter a client workspace, search the platform or open detailed analytics.

### Global Search

Search across users, clients, Arenas, challenges and submissions from one field. Support exact ID lookup and text search by username, organization name and content title. Authorized staff can also search users by account email.

Results: group by item type. Show ID, name or title, owner or author, state and parent context. Filter by type, state, dates, client and Arena.

Detail path: submission → parent challenge → Arena → client, with a parallel link to the author and that user’s other platform activity. Independent challenges have no Arena or client link.

### Users

List: user ID, username, registration date, account state, last activity, challenge count and submission count.

Detail: account information, public profile, created challenges, submitted videos, Arena participation and moderation history. Private account fields are available only to staff with user-management permission.

Actions: open profile or content, suspend account and restore account. Record the operator, reason and time. A suspended account cannot create challenges, submit or vote; restoration does not reverse separate content suspensions.

### Challenges and submissions

Challenge list: ID, title, creator, Arena, client, publication and end dates, state, submissions and votes. Filter independent challenges separately from Arena challenges.

Challenge detail: information and rules, parent video, submissions, ranking, analytics and moderation history. Open any child submission without leaving the challenge context.

Submission list: ID, video thumbnail, author, parent challenge, Arena, publication date, votes and moderation state. The detail screen shows the video, author, relationships and actions taken on the content.

Actions: edit permitted challenge fields, suspend or restore a challenge, and hide, restore or remove content globally. Global removal makes content unavailable across public views while retaining its administrative record.

### Clients and Arenas

Client list: organization, main contact, commercial access state, active Arenas, current usage and expiry dates. The client detail contains Team, Arenas, Usage, Analytics and Commercial tabs.

Arena list: ID, name, client, current cycle dates, state, challenge count, submissions and quota. Filter active, draft, expired and suspended Arenas.

Actions: enable or suspend client access, manage memberships, configure commercial terms and AI modules, open the client dashboard, and suspend or restore an Arena. Suspending client-backoffice access and suspending public Arena access are separate actions.

## 4 Client onboarding and workspace

### Commercial activation

AgonUp approves the client, creates its organization record and assigns the main contact. Set commercial access dates, the submission allowance for each Arena cycle and the enabled AI modules. Send the contact an access invitation linked to their user account.

The contact signs in, accepts the invitation and enters the organization workspace. Existing users retain their account; accepting an invitation does not create a duplicate social identity. An expired invitation can be resent by AgonUp.

### Client Overview

Shows: active Arenas, Arenas in preparation, current-cycle deadlines, submission usage, unique participants, votes and recent activity. If no Arena exists, show Create Arena as the primary action.

Actions: Create Arena, open an Arena, prepare the next cycle, create a challenge within an active Arena, view results and request extra capacity.

Clicking an Arena opens its workspace with Overview, Challenges, Submissions, Analytics and Settings. The cycle selector defaults to the current cycle; past cycles are read-only for competition settings.

### Team and Settings

Show organization name, main contact and members. Client team members have the same operational permissions in the first release. They can manage the organization’s Arenas, challenges and local moderation and view its analytics and usage.

AgonUp manages invitations and membership removal in the first release. Removing membership revokes backoffice access without deleting the person’s social account or public content. The client cannot change its commercial quota or grant access to another organization.

## 5 Arena creation and monthly lifecycle

### Create Arena screen

The client selects Create Arena. Save progress as a draft so the next Arena can be prepared while another remains active.

| Field | Behavior |
|---|---|
| Organization | Assigned from the current workspace; not editable by the client |
| Arena name and description | Required before activation |
| Logo and cover image | Upload, preview and replace while preparing the Arena |
| Brand color | Select the Arena accent color within the supported layout |
| Sponsor and external link | Optional; separate from sponsors assigned to individual challenges |
| Categories | Create and order internal challenge categories; no sub-Arenas |
| Cycle dates and time zone | Show the monthly period that will apply on activation |
| Submission allowance | Read-only capacity assigned by AgonUp |

Preview: show the Arena identity, categories and public appearance before activation. Identify missing required fields next to the field and block activation until they are complete.

### Arena states

Draft: editable and not publicly accessible. Active: the monthly cycle is open. Expired: the public Arena listing remains visible, but entering the Arena and participating in its challenges is blocked until renewal. Suspension is a separate administrative block applied by AgonUp.

An Arena is accessible only when its cycle is active and no Arena suspension applies. Restoring a suspended Arena does not extend its dates or reset its quota.

### Monthly cycle rules

Use an explicit cycle record with start, end and time zone. Calculate one calendar month from the start timestamp; if the corresponding day does not exist in the following month, use that month’s last day. Save the resulting end timestamp when the cycle is activated.

Assign each Arena challenge and each quota charge to a cycle. A new cycle starts with its own allowance and zero usage. Renaming, editing or restoring an Arena does not start a new cycle.

At expiry, block new submissions and voting for that cycle. Keep results and usage in the backoffice. Public feed links to expired-cycle challenges show the closed state and cannot bypass the Arena’s access restriction.

### Prepare the next Arena or retain the current identity

Prepare next: from the current Arena, create a linked draft replacement. The client edits its theme, identity and categories in advance. The current Arena continues operating until its end timestamp.

At expiry: the client selects Activate replacement. Check commercial coverage and required fields, activate the new monthly cycle and make the replacement the current Arena. AgonUp does not need to create or publish it on the client’s behalf.

Retain identity: the client selects Renew Arena after commercial renewal. Create a new cycle under the same Arena identity. Previous challenges move to the history view; the client publishes new challenges in the new cycle. Do not reactivate old competitions or carry their votes into the new cycle.

Draft challenge configuration can be saved with a draft Arena. It remains unpublished. After the Arena is active, the client publishes each prepared challenge immediately. There is no separate challenge publication scheduler in the first release.

If renewal is missing or the replacement is incomplete, keep the previous Arena expired and show the client the action needed to proceed. Other active Arenas belonging to the same client continue operating normally.

## 6 Challenge creation and management

### Create Challenge screen

Within the Client Backoffice, require an active Arena and current cycle before publication. Fill the organization, Arena, cycle and creator from the current context.

| Field | Behavior |
|---|---|
| Title and description | Required; describe the challenge and expected performance |
| Parent video | Required; upload and preview before publishing |
| Rules | Required; specify what a valid submission must contain |
| End date and time | Required; after publication time and no later than cycle end |
| Category | Choose from the Arena categories |
| Prize information | Optional description of the reward |
| Sponsor | Optional name, visual and link; may differ from the Arena owner |
| Participation | Public or restricted to an authorized participant list |
| Evaluation | Community voting; fixed for the first release |
| Attempts per user | One; fixed for the first release |

Restricted participation: manage the allowed users using existing AgonUp accounts. Users outside the list can see the challenge in the feed but cannot submit. Check eligibility at submission time, not only when opening the screen. Country and age-based restrictions belong to the later release scope.

### Publish

Provide a review screen with video, rules, end date, sponsor and participation settings. Publish makes the challenge available immediately in its Arena and the general feed under the same ID.

Validate required fields, usable video, creator permission and active Arena cycle. A repeated publish request must return the same challenge instead of creating duplicates. Arena challenge count never triggers a commercial limit.

### Edit after publication

Allow title and description corrections that do not change competition rules. Lock the parent video, rules, prize conditions, end date, evaluation method and participation settings after publication. Record permitted changes with operator and timestamp.

If the competition itself must change, create a new challenge. AgonUp can suspend the original challenge. Do not silently change the conditions under which existing participants entered.

### Challenge detail screen

Show the parent video and settings at the top, then tabs for Submissions, Ranking and Analytics. Client actions are Edit permitted fields, view submissions, hide or restore a submission locally, and open analytics. AgonUp additionally has Suspend, Restore and global moderation actions.

The ranking uses the platform’s community-vote logic. Display rank, participant, submission and valid vote total. Preserve the vote count when navigating between the Arena and the feed; do not create separate copies of the same competition.

## 7 Submission acceptance and capacity

### Submission flow

- Check account status, challenge access, participation eligibility, challenge deadline, Arena cycle and suspension state.

- Check whether the user has already published a submission in this challenge. An upload failure does not consume the attempt; an accepted submission does.

- Accept the video only when it is usable and capacity remains. Confirm submission creation and the quota charge together.

- Publish the accepted submission immediately. Update usage, participant statistics and the challenge submission list. Queue enabled AI analysis separately.

- If any check fails, show the specific reason. Do not display the submission as published and do not charge quota for a failed acceptance.

### Capacity rules

Maintain a separate quota for each Arena cycle. Capacity equals the base allowance plus recorded increases. Usage counts accepted submissions; remaining capacity equals capacity minus usage, with a minimum of zero. Client-wide usage is an aggregate view, not a shared pool between Arenas.

Count each submission once, even when it is visible in both Arena and feed. The parent video is not a submission and does not consume submission capacity. A user entering several challenges consumes one slot for each accepted submission. Independent public challenges do not consume a client’s Arena quota.

Check capacity again when accepting the completed upload. If two uploads compete for the last slot, accept only one. Repeated requests for an accepted submission must not create another submission or another charge.

### When the allowance is exhausted

Block new submissions in the affected Arena cycle. Keep the Arena, existing submissions, voting and analytics available until the cycle expires or is suspended. Challenge creation remains available because the plan does not limit challenge count.

Show Quota reached in the client workspace and Plan and Usage. Create one client notification when the cycle first reaches its current capacity. Provide Request additional capacity, linked to the Arena and cycle.

AgonUp records the agreed capacity increase in Commercial Management. The same updated allowance appears in both backoffices. Resume submission acceptance when capacity remains and the cycle is still active; an increase does not renew an expired Arena.

### Removal and cycle reset

Hiding or removing an already accepted submission does not automatically refund capacity or reopen the user’s attempt. Keep accepted-submission usage separate from the number of currently visible videos.

Extra capacity applies to the selected cycle. New cycles receive a new allowance; unused capacity does not carry forward automatically. Any administrative correction to usage requires a reason and a recorded adjustment.

## 8 Moderation

### Client moderation screen

List the client’s submissions with thumbnail, author, challenge, date, votes and local visibility state. Filter by Arena, cycle, challenge and visible or hidden state. Open the video before taking an action.

Hide from Arena removes the submission from the Arena’s public submission lists and challenge ranking. It does not delete the original platform content or grant the client global account controls. The hidden item remains visible in the client’s moderation history with its reason.

Restore to Arena reverses the local hiding unless a global AgonUp block applies. An expired cycle remains closed after restoration. Provide Report to AgonUp to escalate a content issue with a reason and a link to the item.

### AgonUp moderation screen

Provide a queue of escalated items with target, reporter, client, date, reason and case state. Open the target directly from the queue. Use Open and Resolved states, with the decision recorded on resolution.

Actions: hide content globally, restore content, suspend or restore challenge, suspend or restore Arena, and suspend or restore user. A global content block applies in Arena, feed, profile and direct links. A client cannot reverse it.

Suspending an Arena blocks its public entry points, new submissions and voting across its challenges, including access through the feed. Suspending a single challenge leaves other Arena challenges available. Neither action resets usage or extends deadlines.

For every moderation action, record operator, timestamp, target, reason, scope and previous and new state. Keep global visibility and local Arena visibility as separate properties so restoration applies the correct remaining restrictions.

## 9 Analytics and reporting

### AgonUp analytics

Provide an overall view and dedicated Users, Content, Arenas and Clients views. Show trends, totals and comparison with the previous period. Allow filters by period, client, Arena, cycle, challenge, content state and available account country.

User analytics shows registrations, active users, creators and participants. Content analytics shows published challenges, accepted submissions and valid votes. Arena analytics compares participation and usage across cycles. Client analytics aggregates only the selected client’s Arenas.

### Client analytics

Provide three levels: all the client’s Arenas, one Arena and cycle, and one challenge. Allow selection of multiple challenges for a side-by-side comparison of submissions, unique participants, votes and participation over time.

Show cycle dates and challenge duration in comparisons. Compare equal-length reporting periods and label incomplete current periods. Users must be deduplicated at every aggregate level; adding Arena participant totals is not the same as counting unique client participants.

### Metric definitions

| Metric | Calculation |
|---|---|
| New users | Accounts registered in the selected period |
| Active users | Distinct users with a sign-in, challenge publication, submission or valid vote in the period |
| Creators | Distinct users who published a challenge in the period |
| Published challenges | Challenge publication events in the selected scope and period |
| Accepted submissions | Accepted submission records in the selected scope and period |
| Visible submissions | Accepted submissions currently eligible for public display in the selected scope |
| Unique participants | Distinct submission authors in the selected scope and period |
| Valid votes | Community votes counted by the platform in the selected scope and period |
| Submission participation rate | Unique submission authors divided by unique challenge viewers, when viewer tracking is available |
| Quota usage | Accepted submissions charged to the cycle divided by that cycle’s current capacity |

Use the existing platform view event for views; show Not available if no reliable view event is supplied. Do not substitute votes or submissions for views. Present engagement through its component metrics rather than an unexplained combined score.

### Data behavior and exports

Update core statistics in near real time and show Last updated. Keep the commercial quota check authoritative even if analytics refresh is delayed. Represent missing data as Not available, not zero. If the previous comparison value is zero, show the absolute change without an artificial percentage.

Provide Export CSV for the current analytics table, retaining selected scope, filters and dates. Include extraction time and metric labels. Client exports cannot contain private participant information or other clients’ records.

Clients can open public participant profiles and their submissions within the client’s Arenas. Do not expose participant emails, phone numbers or unrelated activity through the dashboard or export.

## 10 AI Intelligence

### Automatic processing

Analyze accepted Arena submission videos automatically using the modules enabled for that client. Analyze parent videos separately and exclude them from participant-video aggregates. AI processing is asynchronous and never blocks submission publication or changes community rankings.

Store processing state, analysis date, module and model version, extracted attributes and confidence. Use Queued, Processing, Completed, Failed and Not analyzable states. Retrying a job replaces its current analytical result rather than counting the same video twice.

### First-release visual analysis

Extract environment, visible products and brands, people present and the activity being performed. Examples include indoor or outdoor setting, court or gym context, visible brand presence and solo or multiple-person participation. Return Unknown when the attribute cannot be determined.

Use only enabled modules with usable outputs. A disabled module does not produce zero values. Keep inferred location separate from account country; indoor or outdoor detection must not become a claim about city or nationality.

### Client AI Intelligence screen

Filters: Arena, cycle, challenge and period. Show analyzed video count, eligible video count, processing status and coverage. Present aggregate distributions for environments, products or brands, participation setting and activities.

Each chart states its denominator and includes unknown or unclassifiable results. When comparing cycles or challenges, show sample sizes and analysis coverage. Do not present a correlation between a format and participation as proof of causation.

Keep client intelligence aggregated. Do not create individual AI profiles of participants or infer demographic traits from faces. Public social profiles remain accessible through the participation screens, separately from AI analytics.

### AgonUp AI operations

AgonUp selects the enabled modules per client, views processing failures and retries failed analyses. Provide internal per-video results to review extraction quality. The client sees aggregate outputs and processing coverage, not operational prompts or model configuration.

Sport-performance scoring, rule-compliance analysis, manipulation detection, recommendations and a conversational assistant belong to the later release scope.

## 11 Commercial management and administration

### Commercial Management screen

Show each organization’s access state, contract reference, validity dates, covered Arenas, cycle allowances, usage and enabled modules. Open the same cycle usage shown in the client backoffice.

Actions: enable client access, record renewal coverage, set an upcoming cycle’s allowance, add capacity to the current cycle and enable or disable AI modules. Record the operator, reason and effective date of each change.

Handle the sale and approval of extras outside an automated checkout in the first release. The client requests capacity; AgonUp records the agreed increase. Do not allow automatic overage charges or duplicate capacity increases from repeated requests.

### Plan and Usage screen for clients

For each Arena, show cycle dates, base allowance, added capacity, accepted submissions, remaining capacity and usage percentage. Show expiry and quota-reached notices with Renew or Request additional capacity actions. The client can view conditions but cannot edit the allowance.

### Administration screen

Manage staff accounts, permissions, client memberships and the activity log. Filter the log by operator, object, organization, date and action. Include membership changes, quota adjustments, moderation and configuration changes.

Show operational status for uploads, analytics refresh and AI processing. Errors link to the affected record and provide a retry only when repeating the action cannot duplicate publication or capacity.

### Access permissions

| Role | Access and actions |
|---|---|
| AgonUp administrator | Platform-wide management, commercial settings, permissions, moderation and analytics |
| AgonUp moderator | Assigned content and moderation actions; no contract or permission editing |
| AgonUp commercial operator | Client activation, coverage, allowances and requests; no global content deletion |
| Client team member | Own organization’s Arena and challenge operations, local moderation, analytics and usage |

Assign external collaborators the relevant limited role and scope. Enforce permissions on every data request, action, search result and export, including direct links. Client membership alone never grants access to another organization. Revoke access immediately when membership or staff permission is removed.

## 12 Data relationships the backoffice needs

Give every object a stable identifier. Use the same records in AgonUp Admin, Client Backoffice, feed and analytics; the backoffices apply different permissions to those records.

| Object | Required relationship and operating data |
|---|---|
| User | Public profile, account state; author of challenges and submissions |
| Organization | Commercial client; owns Arenas and has authorized user memberships |
| Membership | Connects user to organization or staff scope and permissions |
| Arena | Owned by one organization; identity, categories and administrative suspension |
| Arena cycle | Belongs to one Arena; start, end, time zone, allowance and usage |
| Challenge | One author and parent video; optional Arena and cycle; rules, deadline and participation settings |
| Submission | Exactly one user and challenge; video, acceptance time, cycle charge and local/global visibility |
| Vote | Voter, submission, timestamp and validity under community-vote logic |
| Capacity adjustment | Cycle, quantity, reason, operator and timestamp |
| Moderation case and action | Target, reporter, decision, scope and state history |
| AI result | Video, module, version, state, attributes and confidence |
| Analytics event | Type, timestamp, object and actor needed for aggregate metrics |
| Activity log | Operator, target, action, timestamp and relevant changes |

Enforce one accepted submission per user–challenge pair. A challenge belongs to at most one Arena and one cycle. Do not move published Arena challenges between clients or cycles. Preserve historical relationships when content is hidden or removed from public display.

## 13 Later release scope

Keep these features outside the first-release flows: differentiated client roles; country and age-based participation filters; scheduled challenge publication; automatic monthly replacement; online purchasing and invoicing; preventive quota thresholds; formatted advanced reports; AI recommendations and conversational queries; sports-performance scoring; AI rule-compliance and manipulation checks; selectable AI ranking methods; differentiated personal and brand account features.

The first release uses manual client activation of a prepared replacement, immediate challenge publication, equal client-team permissions, community rankings and visual AI intelligence. Keep the data model and module settings extensible without exposing later features as working controls.
