-- AgonUp backoffice, first release. Target: Amazon RDS for MySQL 8.4, InnoDB.
-- All DATETIME(6) values are UTC. arena_cycles.time_zone is an IANA zone used
-- to display dates and to calculate the next monthly end before activation.
-- Media bytes live in object storage; this database stores references only.
--
-- Storage decision: use RDS MySQL as the authoritative database.
-- MySQL advantages: foreign keys and uniqueness for shared platform records;
-- atomic submission/quota transactions; flexible joins and filtered reporting;
-- one consistent source for Admin, Client Backoffice, feed and analytics.
-- MySQL disadvantages: capacity planning, index maintenance, and potentially
-- costly large event tables or reporting queries on the primary instance.
-- DynamoDB mix advantages: scalable keyed reads/writes for a clearly defined
-- high-volume event or materialized-view access pattern; independent scaling.
-- DynamoDB mix disadvantages: duplicate models, synchronization and repair,
-- extra operational cost, and harder cross-entity filtering/reporting. Keep
-- submissions, votes, quota and commercial records together in MySQL. Add
-- DynamoDB only after measuring a workload it can own asynchronously.
-- The mobile API screen inventory also requires social interactions, private
-- access codes, account recovery, and startup configuration, modeled below.
-- API paths alone do not define payload fields or prove that a Like is a Vote;
-- they remain separate records until the existing API behavior is confirmed.
--
-- Scope: schema only. Authorization, immutable published fields, cycle date
-- calculations, and publication eligibility need application transactions.
-- In particular, accept a submission in ONE transaction: lock its arena_cycle
-- row, recheck eligibility/deadlines and remaining capacity, insert submission,
-- insert its unique quota charge, increment used_submissions, then commit.
-- Roll back all steps on any failure. Repeat requests should reuse request_key.

CREATE DATABASE IF NOT EXISTS agonup
  CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;
USE agonup;

CREATE TABLE users (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  username VARCHAR(80) NOT NULL,
  email VARCHAR(320) NOT NULL,
  account_type VARCHAR(20) NOT NULL DEFAULT 'personal',
  display_name VARCHAR(160) NULL,
  bio TEXT NULL,
  avatar_media_id BIGINT UNSIGNED NULL,
  password_hash VARCHAR(255) NULL,
  email_verified_at DATETIME(6) NULL,
  account_country CHAR(2) NULL,
  account_state VARCHAR(20) NOT NULL DEFAULT 'active',
  registered_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  last_activity_at DATETIME(6) NULL,
  deleted_at DATETIME(6) NULL,
  PRIMARY KEY (id),
  UNIQUE KEY uq_users_username (username),
  UNIQUE KEY uq_users_email (email),
  KEY ix_users_registered (registered_at),
  KEY ix_users_country_state (account_country, account_state),
  CONSTRAINT ck_users_state CHECK (account_state IN ('active','suspended','deleted')),
  CONSTRAINT ck_users_type CHECK (account_type IN ('personal','brand'))
) ENGINE=InnoDB COMMENT='Platform accounts and public profiles; authors, participants, voters, and operators.';

CREATE TABLE media_assets (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  storage_key VARCHAR(1024) NOT NULL,
  media_kind VARCHAR(20) NOT NULL,
  mime_type VARCHAR(120) NOT NULL,
  upload_state VARCHAR(20) NOT NULL DEFAULT 'pending',
  byte_size BIGINT UNSIGNED NULL,
  duration_ms BIGINT UNSIGNED NULL,
  width_px INT UNSIGNED NULL,
  height_px INT UNSIGNED NULL,
  thumbnail_media_id BIGINT UNSIGNED NULL,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  PRIMARY KEY (id),
  UNIQUE KEY uq_media_storage_key (storage_key),
  CONSTRAINT fk_media_thumbnail FOREIGN KEY (thumbnail_media_id) REFERENCES media_assets(id),
  CONSTRAINT ck_media_kind CHECK (media_kind IN ('video','image')),
  CONSTRAINT ck_media_state CHECK (upload_state IN ('pending','usable','failed'))
) ENGINE=InnoDB COMMENT='Metadata and storage references for uploaded videos, images, and thumbnails.';

ALTER TABLE users
  ADD CONSTRAINT fk_users_avatar FOREIGN KEY (avatar_media_id) REFERENCES media_assets(id);

CREATE TABLE password_reset_tokens (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  user_id BIGINT UNSIGNED NOT NULL,
  token_hash BINARY(32) NOT NULL,
  expires_at DATETIME(6) NOT NULL,
  used_at DATETIME(6) NULL,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  PRIMARY KEY (id),
  UNIQUE KEY uq_password_reset_token (token_hash),
  KEY ix_password_reset_user (user_id, expires_at),
  CONSTRAINT fk_password_reset_user FOREIGN KEY (user_id) REFERENCES users(id)
) ENGINE=InnoDB COMMENT='Expiring one-use tokens for account password recovery.';

CREATE TABLE user_favourites (
  user_id BIGINT UNSIGNED NOT NULL,
  favourite_user_id BIGINT UNSIGNED NOT NULL,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  PRIMARY KEY (user_id, favourite_user_id),
  KEY ix_favourite_target (favourite_user_id),
  CONSTRAINT fk_favourite_user FOREIGN KEY (user_id) REFERENCES users(id),
  CONSTRAINT fk_favourite_target FOREIGN KEY (favourite_user_id) REFERENCES users(id),
  CONSTRAINT ck_favourite_not_self CHECK (user_id <> favourite_user_id)
) ENGINE=InnoDB COMMENT='User-to-user follows or favourites shown in social discovery and profiles.';

CREATE TABLE user_blocks (
  user_id BIGINT UNSIGNED NOT NULL,
  blocked_user_id BIGINT UNSIGNED NOT NULL,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  PRIMARY KEY (user_id, blocked_user_id),
  KEY ix_block_target (blocked_user_id),
  CONSTRAINT fk_block_user FOREIGN KEY (user_id) REFERENCES users(id),
  CONSTRAINT fk_block_target FOREIGN KEY (blocked_user_id) REFERENCES users(id),
  CONSTRAINT ck_block_not_self CHECK (user_id <> blocked_user_id)
) ENGINE=InnoDB COMMENT='User-to-user blocks applied to social interactions and profile visibility.';

CREATE TABLE organizations (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  name VARCHAR(200) NOT NULL,
  main_contact_user_id BIGINT UNSIGNED NULL,
  access_state VARCHAR(20) NOT NULL DEFAULT 'disabled',
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
  PRIMARY KEY (id),
  KEY ix_organizations_name (name),
  KEY ix_organizations_access (access_state),
  CONSTRAINT fk_org_main_contact FOREIGN KEY (main_contact_user_id) REFERENCES users(id),
  CONSTRAINT ck_org_access CHECK (access_state IN ('disabled','enabled','suspended'))
) ENGINE=InnoDB COMMENT='Commercial clients that own Arenas and client backoffice workspaces.';

CREATE TABLE organization_memberships (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  organization_id BIGINT UNSIGNED NOT NULL,
  user_id BIGINT UNSIGNED NOT NULL,
  membership_state VARCHAR(20) NOT NULL DEFAULT 'active',
  joined_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  revoked_at DATETIME(6) NULL,
  PRIMARY KEY (id),
  UNIQUE KEY uq_membership_org_user (organization_id, user_id),
  KEY ix_membership_user_state (user_id, membership_state),
  CONSTRAINT fk_membership_org FOREIGN KEY (organization_id) REFERENCES organizations(id),
  CONSTRAINT fk_membership_user FOREIGN KEY (user_id) REFERENCES users(id),
  CONSTRAINT ck_membership_state CHECK (membership_state IN ('active','revoked'))
) ENGINE=InnoDB COMMENT='User access to a client organization and its backoffice.';

CREATE TABLE staff_assignments (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  user_id BIGINT UNSIGNED NOT NULL,
  role_code VARCHAR(30) NOT NULL,
  organization_id BIGINT UNSIGNED NULL,
  scope_key BIGINT UNSIGNED GENERATED ALWAYS AS (COALESCE(organization_id, 0)) STORED,
  assignment_state VARCHAR(20) NOT NULL DEFAULT 'active',
  granted_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  revoked_at DATETIME(6) NULL,
  PRIMARY KEY (id),
  UNIQUE KEY uq_staff_assignment (user_id, role_code, scope_key),
  KEY ix_staff_scope (organization_id, role_code, assignment_state),
  CONSTRAINT fk_staff_user FOREIGN KEY (user_id) REFERENCES users(id),
  CONSTRAINT fk_staff_org FOREIGN KEY (organization_id) REFERENCES organizations(id),
  CONSTRAINT ck_staff_role CHECK (role_code IN ('administrator','moderator','commercial')),
  CONSTRAINT ck_staff_state CHECK (assignment_state IN ('active','revoked'))
) ENGINE=InnoDB COMMENT='AgonUp staff roles and optional organization-scoped permissions.';

CREATE TABLE organization_invitations (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  organization_id BIGINT UNSIGNED NOT NULL,
  user_id BIGINT UNSIGNED NOT NULL,
  token_hash BINARY(32) NOT NULL,
  invitation_state VARCHAR(20) NOT NULL DEFAULT 'pending',
  expires_at DATETIME(6) NOT NULL,
  accepted_at DATETIME(6) NULL,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  PRIMARY KEY (id),
  UNIQUE KEY uq_invitation_token (token_hash),
  KEY ix_invitation_org_user (organization_id, user_id, invitation_state),
  CONSTRAINT fk_invitation_org FOREIGN KEY (organization_id) REFERENCES organizations(id),
  CONSTRAINT fk_invitation_user FOREIGN KEY (user_id) REFERENCES users(id),
  CONSTRAINT ck_invitation_state CHECK (invitation_state IN ('pending','accepted','expired','revoked'))
) ENGINE=InnoDB COMMENT='Invitations linking existing user accounts to client organizations.';

CREATE TABLE commercial_coverages (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  organization_id BIGINT UNSIGNED NOT NULL,
  contract_reference VARCHAR(120) NULL,
  starts_at DATETIME(6) NOT NULL,
  ends_at DATETIME(6) NOT NULL,
  coverage_state VARCHAR(20) NOT NULL DEFAULT 'active',
  created_by_user_id BIGINT UNSIGNED NOT NULL,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  PRIMARY KEY (id),
  KEY ix_coverage_org_dates (organization_id, starts_at, ends_at),
  CONSTRAINT fk_coverage_org FOREIGN KEY (organization_id) REFERENCES organizations(id),
  CONSTRAINT fk_coverage_operator FOREIGN KEY (created_by_user_id) REFERENCES users(id),
  CONSTRAINT ck_coverage_dates CHECK (ends_at > starts_at),
  CONSTRAINT ck_coverage_state CHECK (coverage_state IN ('active','cancelled'))
) ENGINE=InnoDB COMMENT='Contract validity periods governing client commercial access.';

CREATE TABLE arenas (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  organization_id BIGINT UNSIGNED NOT NULL,
  replaces_arena_id BIGINT UNSIGNED NULL,
  name VARCHAR(200) NOT NULL,
  description TEXT NULL,
  logo_media_id BIGINT UNSIGNED NULL,
  cover_media_id BIGINT UNSIGNED NULL,
  brand_color CHAR(7) NULL,
  sponsor_name VARCHAR(200) NULL,
  sponsor_url VARCHAR(2048) NULL,
  external_url VARCHAR(2048) NULL,
  lifecycle_state VARCHAR(20) NOT NULL DEFAULT 'draft',
  is_suspended BOOLEAN NOT NULL DEFAULT FALSE,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
  PRIMARY KEY (id),
  UNIQUE KEY uq_arena_org (id, organization_id),
  KEY ix_arena_org_state (organization_id, lifecycle_state, is_suspended),
  KEY ix_arena_replaces (replaces_arena_id),
  CONSTRAINT fk_arena_org FOREIGN KEY (organization_id) REFERENCES organizations(id),
  CONSTRAINT fk_arena_replaces FOREIGN KEY (replaces_arena_id) REFERENCES arenas(id),
  CONSTRAINT fk_arena_logo FOREIGN KEY (logo_media_id) REFERENCES media_assets(id),
  CONSTRAINT fk_arena_cover FOREIGN KEY (cover_media_id) REFERENCES media_assets(id),
  CONSTRAINT ck_arena_lifecycle CHECK (lifecycle_state IN ('draft','active','expired'))
) ENGINE=InnoDB COMMENT='Client-owned Arena identity, replacement linkage, and public access state.';

CREATE TABLE arena_categories (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  arena_id BIGINT UNSIGNED NOT NULL,
  name VARCHAR(120) NOT NULL,
  sort_order INT UNSIGNED NOT NULL,
  PRIMARY KEY (id),
  UNIQUE KEY uq_category_arena_id (id, arena_id),
  UNIQUE KEY uq_category_name (arena_id, name),
  UNIQUE KEY uq_category_order (arena_id, sort_order),
  CONSTRAINT fk_category_arena FOREIGN KEY (arena_id) REFERENCES arenas(id)
) ENGINE=InnoDB COMMENT='Ordered challenge categories within one Arena.';

CREATE TABLE arena_cycles (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  arena_id BIGINT UNSIGNED NOT NULL,
  cycle_number INT UNSIGNED NOT NULL,
  starts_at DATETIME(6) NOT NULL,
  ends_at DATETIME(6) NOT NULL,
  time_zone VARCHAR(64) NOT NULL,
  cycle_state VARCHAR(20) NOT NULL DEFAULT 'planned',
  base_allowance INT UNSIGNED NOT NULL,
  added_capacity INT UNSIGNED NOT NULL DEFAULT 0,
  used_submissions INT UNSIGNED NOT NULL DEFAULT 0,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  activated_at DATETIME(6) NULL,
  PRIMARY KEY (id),
  UNIQUE KEY uq_cycle_arena_id (id, arena_id),
  UNIQUE KEY uq_cycle_number (arena_id, cycle_number),
  KEY ix_cycle_dates (starts_at, ends_at),
  KEY ix_cycle_arena_state (arena_id, cycle_state),
  CONSTRAINT fk_cycle_arena FOREIGN KEY (arena_id) REFERENCES arenas(id),
  CONSTRAINT ck_cycle_dates CHECK (ends_at > starts_at),
  CONSTRAINT ck_cycle_state CHECK (cycle_state IN ('planned','active','expired')),
  CONSTRAINT ck_cycle_capacity CHECK (used_submissions <= base_allowance + added_capacity)
) ENGINE=InnoDB COMMENT='Monthly Arena periods with dates, time zone, quota, and authoritative usage.';

CREATE TABLE capacity_adjustments (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  arena_cycle_id BIGINT UNSIGNED NOT NULL,
  adjustment_kind VARCHAR(20) NOT NULL,
  quantity INT NOT NULL,
  reason TEXT NOT NULL,
  request_key VARCHAR(100) NULL,
  effective_at DATETIME(6) NOT NULL,
  operator_user_id BIGINT UNSIGNED NOT NULL,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  PRIMARY KEY (id),
  UNIQUE KEY uq_capacity_request (request_key),
  KEY ix_capacity_cycle_date (arena_cycle_id, effective_at),
  CONSTRAINT fk_capacity_cycle FOREIGN KEY (arena_cycle_id) REFERENCES arena_cycles(id),
  CONSTRAINT fk_capacity_operator FOREIGN KEY (operator_user_id) REFERENCES users(id),
  CONSTRAINT ck_capacity_kind CHECK (adjustment_kind IN ('increase','usage_correction')),
  CONSTRAINT ck_capacity_quantity CHECK (quantity <> 0 AND (adjustment_kind <> 'increase' OR quantity > 0))
) ENGINE=InnoDB COMMENT='Audited quota increases and usage corrections for an Arena cycle.';

CREATE TABLE challenges (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  creator_user_id BIGINT UNSIGNED NOT NULL,
  arena_id BIGINT UNSIGNED NULL,
  arena_cycle_id BIGINT UNSIGNED NULL,
  category_id BIGINT UNSIGNED NULL,
  parent_video_media_id BIGINT UNSIGNED NOT NULL,
  title VARCHAR(240) NOT NULL,
  description TEXT NOT NULL,
  rules TEXT NOT NULL,
  prize_description TEXT NULL,
  sponsor_name VARCHAR(200) NULL,
  sponsor_media_id BIGINT UNSIGNED NULL,
  sponsor_url VARCHAR(2048) NULL,
  participation_type VARCHAR(20) NOT NULL DEFAULT 'public',
  publication_state VARCHAR(20) NOT NULL DEFAULT 'draft',
  is_suspended BOOLEAN NOT NULL DEFAULT FALSE,
  global_visibility VARCHAR(20) NOT NULL DEFAULT 'visible',
  published_at DATETIME(6) NULL,
  ends_at DATETIME(6) NOT NULL,
  publish_request_key VARCHAR(100) NULL,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
  PRIMARY KEY (id),
  UNIQUE KEY uq_challenge_publish_request (publish_request_key),
  KEY ix_challenge_cycle_state (arena_cycle_id, publication_state, ends_at),
  KEY ix_challenge_arena_state (arena_id, publication_state),
  KEY ix_challenge_creator_date (creator_user_id, published_at),
  KEY ix_challenge_title (title),
  CONSTRAINT fk_challenge_creator FOREIGN KEY (creator_user_id) REFERENCES users(id),
  CONSTRAINT fk_challenge_cycle_arena FOREIGN KEY (arena_cycle_id, arena_id) REFERENCES arena_cycles(id, arena_id),
  CONSTRAINT fk_challenge_category_arena FOREIGN KEY (category_id, arena_id) REFERENCES arena_categories(id, arena_id),
  CONSTRAINT fk_challenge_video FOREIGN KEY (parent_video_media_id) REFERENCES media_assets(id),
  CONSTRAINT fk_challenge_sponsor_media FOREIGN KEY (sponsor_media_id) REFERENCES media_assets(id),
  CONSTRAINT ck_challenge_scope CHECK ((arena_id IS NULL AND arena_cycle_id IS NULL AND category_id IS NULL) OR (arena_id IS NOT NULL AND arena_cycle_id IS NOT NULL)),
  CONSTRAINT ck_challenge_participation CHECK (participation_type IN ('public','restricted','code')),
  CONSTRAINT ck_challenge_publication CHECK (publication_state IN ('draft','published')),
  CONSTRAINT ck_challenge_global_visibility CHECK (global_visibility IN ('visible','hidden','removed')),
  CONSTRAINT ck_challenge_publish_time CHECK (published_at IS NULL OR ends_at > published_at)
) ENGINE=InnoDB COMMENT='Original challenge content, rules, publication, eligibility, and cycle context.';

CREATE TABLE challenge_allowed_users (
  challenge_id BIGINT UNSIGNED NOT NULL,
  user_id BIGINT UNSIGNED NOT NULL,
  added_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  PRIMARY KEY (challenge_id, user_id),
  KEY ix_allowed_user (user_id),
  CONSTRAINT fk_allowed_challenge FOREIGN KEY (challenge_id) REFERENCES challenges(id),
  CONSTRAINT fk_allowed_user FOREIGN KEY (user_id) REFERENCES users(id)
) ENGINE=InnoDB COMMENT='Account allowlist for restricted challenges.';

CREATE TABLE challenge_access_codes (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  challenge_id BIGINT UNSIGNED NOT NULL,
  code_hash BINARY(32) NOT NULL,
  is_active BOOLEAN NOT NULL DEFAULT TRUE,
  expires_at DATETIME(6) NULL,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  PRIMARY KEY (id),
  UNIQUE KEY uq_access_code_hash (code_hash),
  UNIQUE KEY uq_access_code_challenge (id, challenge_id),
  KEY ix_access_code_challenge (challenge_id, is_active),
  CONSTRAINT fk_access_code_challenge FOREIGN KEY (challenge_id) REFERENCES challenges(id)
) ENGINE=InnoDB COMMENT='Hashed codes used to enter private challenges.';

CREATE TABLE challenge_access_grants (
  challenge_id BIGINT UNSIGNED NOT NULL,
  user_id BIGINT UNSIGNED NOT NULL,
  access_code_id BIGINT UNSIGNED NOT NULL,
  granted_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  PRIMARY KEY (challenge_id, user_id),
  KEY ix_access_grant_user (user_id),
  CONSTRAINT fk_access_grant_challenge FOREIGN KEY (challenge_id) REFERENCES challenges(id),
  CONSTRAINT fk_access_grant_user FOREIGN KEY (user_id) REFERENCES users(id),
  CONSTRAINT fk_access_grant_code FOREIGN KEY (access_code_id, challenge_id) REFERENCES challenge_access_codes(id, challenge_id)
) ENGINE=InnoDB COMMENT='Users authorized to enter a challenge after code validation.';

CREATE TABLE submissions (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  challenge_id BIGINT UNSIGNED NOT NULL,
  author_user_id BIGINT UNSIGNED NOT NULL,
  video_media_id BIGINT UNSIGNED NOT NULL,
  accepted_at DATETIME(6) NOT NULL,
  request_key VARCHAR(100) NOT NULL,
  local_visibility VARCHAR(20) NOT NULL DEFAULT 'visible',
  global_visibility VARCHAR(20) NOT NULL DEFAULT 'visible',
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  PRIMARY KEY (id),
  UNIQUE KEY uq_submission_attempt (challenge_id, author_user_id),
  UNIQUE KEY uq_submission_request (request_key),
  KEY ix_submission_challenge_date (challenge_id, accepted_at),
  KEY ix_submission_author_date (author_user_id, accepted_at),
  KEY ix_submission_visibility (global_visibility, local_visibility),
  CONSTRAINT fk_submission_challenge FOREIGN KEY (challenge_id) REFERENCES challenges(id),
  CONSTRAINT fk_submission_author FOREIGN KEY (author_user_id) REFERENCES users(id),
  CONSTRAINT fk_submission_video FOREIGN KEY (video_media_id) REFERENCES media_assets(id),
  CONSTRAINT ck_submission_local CHECK (local_visibility IN ('visible','hidden')),
  CONSTRAINT ck_submission_global CHECK (global_visibility IN ('visible','hidden','removed'))
) ENGINE=InnoDB COMMENT='One accepted participant video per user and challenge, with visibility states.';

CREATE TABLE reaction_types (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  reaction_code VARCHAR(50) NOT NULL,
  label VARCHAR(100) NOT NULL,
  is_active BOOLEAN NOT NULL DEFAULT TRUE,
  sort_order INT UNSIGNED NOT NULL DEFAULT 0,
  PRIMARY KEY (id),
  UNIQUE KEY uq_reaction_code (reaction_code)
) ENGINE=InnoDB COMMENT='Available reaction choices returned to the mobile applications.';

CREATE TABLE content_interactions (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  user_id BIGINT UNSIGNED NOT NULL,
  challenge_id BIGINT UNSIGNED NULL,
  submission_id BIGINT UNSIGNED NULL,
  target_kind CHAR(1) GENERATED ALWAYS AS (CASE WHEN challenge_id IS NOT NULL THEN 'C' ELSE 'S' END) STORED,
  target_id BIGINT UNSIGNED GENERATED ALWAYS AS (COALESCE(challenge_id, submission_id)) STORED,
  interaction_kind VARCHAR(20) NOT NULL,
  reaction_type_id BIGINT UNSIGNED NULL,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  PRIMARY KEY (id),
  UNIQUE KEY uq_content_interaction (user_id, target_kind, target_id, interaction_kind),
  KEY ix_interaction_challenge (challenge_id, interaction_kind),
  KEY ix_interaction_submission (submission_id, interaction_kind),
  KEY ix_interaction_reaction (reaction_type_id),
  CONSTRAINT fk_interaction_user FOREIGN KEY (user_id) REFERENCES users(id),
  CONSTRAINT fk_interaction_challenge FOREIGN KEY (challenge_id) REFERENCES challenges(id),
  CONSTRAINT fk_interaction_submission FOREIGN KEY (submission_id) REFERENCES submissions(id),
  CONSTRAINT fk_interaction_reaction FOREIGN KEY (reaction_type_id) REFERENCES reaction_types(id),
  CONSTRAINT ck_interaction_target CHECK ((challenge_id IS NOT NULL) + (submission_id IS NOT NULL) = 1),
  CONSTRAINT ck_interaction_kind CHECK (interaction_kind IN ('like','reaction','save')),
  CONSTRAINT ck_interaction_reaction CHECK ((interaction_kind = 'reaction' AND reaction_type_id IS NOT NULL) OR (interaction_kind <> 'reaction' AND reaction_type_id IS NULL))
) ENGINE=InnoDB COMMENT='Likes, reactions, and saved challenge or submission items.';

CREATE TABLE submission_quota_charges (
  submission_id BIGINT UNSIGNED NOT NULL,
  arena_cycle_id BIGINT UNSIGNED NOT NULL,
  charged_at DATETIME(6) NOT NULL,
  PRIMARY KEY (submission_id),
  KEY ix_charge_cycle_date (arena_cycle_id, charged_at),
  CONSTRAINT fk_charge_submission FOREIGN KEY (submission_id) REFERENCES submissions(id),
  CONSTRAINT fk_charge_cycle FOREIGN KEY (arena_cycle_id) REFERENCES arena_cycles(id)
) ENGINE=InnoDB COMMENT='One authoritative Arena-cycle quota charge per accepted submission.';

CREATE TABLE votes (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  voter_user_id BIGINT UNSIGNED NOT NULL,
  submission_id BIGINT UNSIGNED NOT NULL,
  vote_state VARCHAR(20) NOT NULL DEFAULT 'valid',
  voted_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  PRIMARY KEY (id),
  UNIQUE KEY uq_vote_voter_submission (voter_user_id, submission_id),
  KEY ix_votes_submission_state (submission_id, vote_state, voted_at),
  KEY ix_votes_voter_date (voter_user_id, voted_at),
  CONSTRAINT fk_vote_voter FOREIGN KEY (voter_user_id) REFERENCES users(id),
  CONSTRAINT fk_vote_submission FOREIGN KEY (submission_id) REFERENCES submissions(id),
  CONSTRAINT ck_vote_state CHECK (vote_state IN ('valid','invalid'))
) ENGINE=InnoDB COMMENT='Community votes used for challenge ranking and validity accounting.';

CREATE TABLE ai_modules (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  module_code VARCHAR(80) NOT NULL,
  description VARCHAR(255) NULL,
  PRIMARY KEY (id),
  UNIQUE KEY uq_ai_module_code (module_code)
) ENGINE=InnoDB COMMENT='Catalog of available AI analysis modules.';

CREATE TABLE organization_ai_modules (
  organization_id BIGINT UNSIGNED NOT NULL,
  ai_module_id BIGINT UNSIGNED NOT NULL,
  is_enabled BOOLEAN NOT NULL DEFAULT FALSE,
  changed_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  changed_by_user_id BIGINT UNSIGNED NOT NULL,
  PRIMARY KEY (organization_id, ai_module_id),
  CONSTRAINT fk_org_ai_org FOREIGN KEY (organization_id) REFERENCES organizations(id),
  CONSTRAINT fk_org_ai_module FOREIGN KEY (ai_module_id) REFERENCES ai_modules(id),
  CONSTRAINT fk_org_ai_operator FOREIGN KEY (changed_by_user_id) REFERENCES users(id)
) ENGINE=InnoDB COMMENT='AI modules enabled for each commercial client.';

CREATE TABLE ai_analyses (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  media_asset_id BIGINT UNSIGNED NOT NULL,
  ai_module_id BIGINT UNSIGNED NOT NULL,
  analysis_state VARCHAR(20) NOT NULL DEFAULT 'queued',
  model_version VARCHAR(120) NULL,
  attributes_json JSON NULL,
  confidence_json JSON NULL,
  attempt_count INT UNSIGNED NOT NULL DEFAULT 0,
  analyzed_at DATETIME(6) NULL,
  last_error TEXT NULL,
  updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
  PRIMARY KEY (id),
  UNIQUE KEY uq_analysis_media_module (media_asset_id, ai_module_id),
  KEY ix_analysis_state (analysis_state, updated_at),
  CONSTRAINT fk_analysis_media FOREIGN KEY (media_asset_id) REFERENCES media_assets(id),
  CONSTRAINT fk_analysis_module FOREIGN KEY (ai_module_id) REFERENCES ai_modules(id),
  CONSTRAINT ck_analysis_state CHECK (analysis_state IN ('queued','processing','completed','failed','not_analyzable'))
) ENGINE=InnoDB COMMENT='Current asynchronous AI result and processing state per video and module.';

CREATE TABLE report_types (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  report_code VARCHAR(60) NOT NULL,
  label VARCHAR(120) NOT NULL,
  is_active BOOLEAN NOT NULL DEFAULT TRUE,
  sort_order INT UNSIGNED NOT NULL DEFAULT 0,
  PRIMARY KEY (id),
  UNIQUE KEY uq_report_code (report_code)
) ENGINE=InnoDB COMMENT='Reasons offered when users report content.';

CREATE TABLE moderation_cases (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  reporter_user_id BIGINT UNSIGNED NOT NULL,
  organization_id BIGINT UNSIGNED NULL,
  submission_id BIGINT UNSIGNED NULL,
  challenge_id BIGINT UNSIGNED NULL,
  report_type_id BIGINT UNSIGNED NULL,
  reason TEXT NOT NULL,
  case_state VARCHAR(20) NOT NULL DEFAULT 'open',
  resolution TEXT NULL,
  resolved_by_user_id BIGINT UNSIGNED NULL,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  resolved_at DATETIME(6) NULL,
  PRIMARY KEY (id),
  KEY ix_case_queue (case_state, created_at),
  KEY ix_case_org (organization_id, case_state),
  CONSTRAINT fk_case_reporter FOREIGN KEY (reporter_user_id) REFERENCES users(id),
  CONSTRAINT fk_case_org FOREIGN KEY (organization_id) REFERENCES organizations(id),
  CONSTRAINT fk_case_submission FOREIGN KEY (submission_id) REFERENCES submissions(id),
  CONSTRAINT fk_case_challenge FOREIGN KEY (challenge_id) REFERENCES challenges(id),
  CONSTRAINT fk_case_report_type FOREIGN KEY (report_type_id) REFERENCES report_types(id),
  CONSTRAINT fk_case_resolver FOREIGN KEY (resolved_by_user_id) REFERENCES users(id),
  CONSTRAINT ck_case_target CHECK ((submission_id IS NOT NULL) + (challenge_id IS NOT NULL) = 1),
  CONSTRAINT ck_case_state CHECK (case_state IN ('open','resolved'))
) ENGINE=InnoDB COMMENT='Reported content queue and AgonUp resolution decisions.';

CREATE TABLE moderation_actions (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  moderation_case_id BIGINT UNSIGNED NULL,
  operator_user_id BIGINT UNSIGNED NOT NULL,
  target_user_id BIGINT UNSIGNED NULL,
  target_arena_id BIGINT UNSIGNED NULL,
  target_challenge_id BIGINT UNSIGNED NULL,
  target_submission_id BIGINT UNSIGNED NULL,
  scope_code VARCHAR(20) NOT NULL,
  action_code VARCHAR(30) NOT NULL,
  previous_state VARCHAR(30) NOT NULL,
  new_state VARCHAR(30) NOT NULL,
  reason TEXT NOT NULL,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  PRIMARY KEY (id),
  KEY ix_moderation_operator_date (operator_user_id, created_at),
  KEY ix_moderation_submission (target_submission_id, created_at),
  KEY ix_moderation_challenge (target_challenge_id, created_at),
  CONSTRAINT fk_action_case FOREIGN KEY (moderation_case_id) REFERENCES moderation_cases(id),
  CONSTRAINT fk_action_operator FOREIGN KEY (operator_user_id) REFERENCES users(id),
  CONSTRAINT fk_action_user FOREIGN KEY (target_user_id) REFERENCES users(id),
  CONSTRAINT fk_action_arena FOREIGN KEY (target_arena_id) REFERENCES arenas(id),
  CONSTRAINT fk_action_challenge FOREIGN KEY (target_challenge_id) REFERENCES challenges(id),
  CONSTRAINT fk_action_submission FOREIGN KEY (target_submission_id) REFERENCES submissions(id),
  CONSTRAINT ck_action_target CHECK ((target_user_id IS NOT NULL) + (target_arena_id IS NOT NULL) + (target_challenge_id IS NOT NULL) + (target_submission_id IS NOT NULL) = 1),
  CONSTRAINT ck_action_scope CHECK (scope_code IN ('arena','global')),
  CONSTRAINT ck_action_code CHECK (action_code IN ('hide','restore','remove','suspend'))
) ENGINE=InnoDB COMMENT='Audited local or global moderation state changes.';

CREATE TABLE capacity_requests (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  arena_cycle_id BIGINT UNSIGNED NOT NULL,
  requested_by_user_id BIGINT UNSIGNED NOT NULL,
  requested_quantity INT UNSIGNED NULL,
  request_state VARCHAR(20) NOT NULL DEFAULT 'open',
  note TEXT NULL,
  decided_by_user_id BIGINT UNSIGNED NULL,
  decided_at DATETIME(6) NULL,
  capacity_adjustment_id BIGINT UNSIGNED NULL,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  PRIMARY KEY (id),
  UNIQUE KEY uq_capacity_request_adjustment (capacity_adjustment_id),
  KEY ix_capacity_request_cycle (arena_cycle_id, request_state),
  CONSTRAINT fk_request_cycle FOREIGN KEY (arena_cycle_id) REFERENCES arena_cycles(id),
  CONSTRAINT fk_request_user FOREIGN KEY (requested_by_user_id) REFERENCES users(id),
  CONSTRAINT fk_request_decider FOREIGN KEY (decided_by_user_id) REFERENCES users(id),
  CONSTRAINT fk_request_adjustment FOREIGN KEY (capacity_adjustment_id) REFERENCES capacity_adjustments(id),
  CONSTRAINT ck_request_state CHECK (request_state IN ('open','approved','declined')),
  CONSTRAINT ck_request_quantity CHECK (requested_quantity IS NULL OR requested_quantity > 0)
) ENGINE=InnoDB COMMENT='Client requests for extra Arena-cycle submission capacity.';

CREATE TABLE notifications (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  organization_id BIGINT UNSIGNED NOT NULL,
  arena_cycle_id BIGINT UNSIGNED NULL,
  notification_code VARCHAR(40) NOT NULL,
  body TEXT NULL,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  read_at DATETIME(6) NULL,
  PRIMARY KEY (id),
  UNIQUE KEY uq_notification_once_per_cycle (arena_cycle_id, notification_code),
  KEY ix_notification_org_date (organization_id, created_at),
  CONSTRAINT fk_notification_org FOREIGN KEY (organization_id) REFERENCES organizations(id),
  CONSTRAINT fk_notification_cycle FOREIGN KEY (arena_cycle_id) REFERENCES arena_cycles(id)
) ENGINE=InnoDB COMMENT='Client notices such as a cycle reaching its submission allowance.';

CREATE TABLE analytics_events (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  event_code VARCHAR(40) NOT NULL,
  occurred_at DATETIME(6) NOT NULL,
  actor_user_id BIGINT UNSIGNED NULL,
  organization_id BIGINT UNSIGNED NULL,
  arena_id BIGINT UNSIGNED NULL,
  arena_cycle_id BIGINT UNSIGNED NULL,
  challenge_id BIGINT UNSIGNED NULL,
  submission_id BIGINT UNSIGNED NULL,
  event_key VARCHAR(100) NULL,
  PRIMARY KEY (id),
  UNIQUE KEY uq_analytics_event_key (event_key),
  KEY ix_event_type_date (event_code, occurred_at),
  KEY ix_event_org_date (organization_id, occurred_at),
  KEY ix_event_arena_date (arena_id, occurred_at),
  KEY ix_event_challenge_date (challenge_id, occurred_at),
  KEY ix_event_actor_date (actor_user_id, occurred_at),
  CONSTRAINT fk_event_actor FOREIGN KEY (actor_user_id) REFERENCES users(id),
  CONSTRAINT fk_event_org FOREIGN KEY (organization_id) REFERENCES organizations(id),
  CONSTRAINT fk_event_arena FOREIGN KEY (arena_id) REFERENCES arenas(id),
  CONSTRAINT fk_event_cycle FOREIGN KEY (arena_cycle_id) REFERENCES arena_cycles(id),
  CONSTRAINT fk_event_challenge FOREIGN KEY (challenge_id) REFERENCES challenges(id),
  CONSTRAINT fk_event_submission FOREIGN KEY (submission_id) REFERENCES submissions(id),
  CONSTRAINT ck_event_code CHECK (event_code IN ('sign_in','challenge_view','challenge_published','submission_accepted','vote_valid'))
) ENGINE=InnoDB COMMENT='Timestamped activity and view events for reporting metrics.';

CREATE TABLE activity_log (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  operator_user_id BIGINT UNSIGNED NOT NULL,
  organization_id BIGINT UNSIGNED NULL,
  object_type VARCHAR(60) NOT NULL,
  object_id BIGINT UNSIGNED NOT NULL,
  action_code VARCHAR(80) NOT NULL,
  previous_values_json JSON NULL,
  new_values_json JSON NULL,
  reason TEXT NULL,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  PRIMARY KEY (id),
  KEY ix_activity_operator_date (operator_user_id, created_at),
  KEY ix_activity_object (object_type, object_id, created_at),
  KEY ix_activity_org_date (organization_id, created_at),
  CONSTRAINT fk_activity_operator FOREIGN KEY (operator_user_id) REFERENCES users(id),
  CONSTRAINT fk_activity_org FOREIGN KEY (organization_id) REFERENCES organizations(id)
) ENGINE=InnoDB COMMENT='Operator audit trail for administration, commercial, and content changes.';

CREATE TABLE app_config (
  config_key VARCHAR(120) NOT NULL,
  config_value_json JSON NOT NULL,
  updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
  updated_by_user_id BIGINT UNSIGNED NULL,
  PRIMARY KEY (config_key),
  CONSTRAINT fk_config_operator FOREIGN KEY (updated_by_user_id) REFERENCES users(id)
) ENGINE=InnoDB COMMENT='Startup configuration values consumed by mobile applications.';
