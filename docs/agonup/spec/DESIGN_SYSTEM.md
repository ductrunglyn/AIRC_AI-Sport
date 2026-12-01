# AgonUp Backoffice — Design System

Source: `docs/AgonUp_Partner_Dashboard_CTO.html` ("AgonUp · Partner workspace" design preview, illustrative data).
Applies to both the Client Backoffice and AgonUp Admin.

## 1. Character

- **Dark only.** `color-scheme: dark`, warm near-black backgrounds, a single **gold** accent.
- **Glass for navigation and controls only** (buttons, top bar, nav). Content panels stay solid so they're easy to read. This rule comes from a comment in the source CSS.
- Dense, data-first layout: KPI tiles, panels, thin progress tracks, tabular numbers.
- Brand line (sidebar footer): *"The House of Competition. Competition creates participation. Participation creates intelligence."*

## 2. Logo

There is **no logo image** in the file. The logo is a **text wordmark**:

```html
<div class="wordmark">Agon<span>Up</span></div>   <!-- "Up" in gold -->
```
`font-size: 30px; font-weight: 800; letter-spacing: -1.6px;` with the tag line "Partner workspace" under it (13px, muted).

Build it as a Blade component `<x-brand.wordmark :tag="'Partner workspace'|'Admin'" />`. **Ask AgonUp for the official SVG logo and app icon** (for the favicon, emails and the login page). Until then, the wordmark is the logo.

The 13 embedded images are illustrative photos (basketball covers, submissions). They are not brand assets and are not reused.

## 3. Color tokens

| Token | Value | Use |
|---|---|---|
| `--bg` | `#090a09` | Page background |
| `--sidebar` | `#0d0e0c` | Sidebar background |
| `--input` | `#0d0f0c` | Inputs, selects, textareas |
| `--panel` | `#12130f` | Panels, metric tiles, cards |
| `--soft` | `#1a1b15` | Raised surfaces |
| `--line` | `#303027` | Borders, dividers, table rules |
| `--track` | `#292b22` | Progress track background |
| `--text` | `#f7f5ed` | Primary text |
| `--muted` | `#abae9d` | Secondary text, labels |
| `--gold` | `#e8bc43` | **Accent**: active nav, values, progress fill, focus ring, status dot |
| `--accent` | `#edd17c` | Light gold (glass highlights) |
| `--gold-border` | `#5d5030` | Tag/pill border |
| `--gold-surface` | `#252115` / `#1d1c13` | Active nav background, insight banner |
| `--green` | `#b9d7a1` | Positive state |
| `--teal` | `#a5c0bf` | Secondary chart series (dashed) |
| `--baseline` | `#797d6c` | Comparison/baseline series |
| `--error` | `#ffbcb5` | Form errors |
| `--glass` | `rgba(44,46,40,.64)` | Glass control background |

Primary button: text `#f9e7ae`, gold-tinted glass gradient, border `#e9cf7966`; hover background `#51442b`.
Toast: gold background, text `#14120b`.

The design has no states for warning or destructive actions (suspend, remove). **Proposal:** use `--error` for text plus a red-tinted surface `#2a1614` with border `#6b2f2a`, and an amber warning color derived from gold. Validate this with the designer.

Accessibility variants are already defined. Keep them:
- `prefers-contrast: more` → `--muted:#d3d6ca; --line:#777b6a`
- `prefers-reduced-transparency` → solid controls `#272923`, primary `#3b3320`
- `prefers-reduced-motion` → no animations

## 4. Typography

- Font: system stack `-apple-system, BlinkMacSystemFont, "Segoe UI", Arial, sans-serif` (no web font to load).
- Base 18px/1.45 (16px below 1450px width).
- `h1` 36px, letter-spacing −1.15px · `h2` 22px · `h3` 17px.
- Eyebrow/section label: 12–13px, uppercase, letter-spacing 1.1–1.7px, gold, bold.
- Metric value: 38px bold, `font-variant-numeric: tabular-nums`, letter-spacing −1.2px.

## 5. Shape and spacing

- Radii: panels 12–13px, inputs 13px, buttons **pill (999px)**, nav items 18px, tags 99px, dropzone 18px.
- Controls have a minimum height of 44px (touch-friendly).
- Panel padding 20–23px; grid gaps 16–20px; content padding 28px 36px.

## 6. Layout

- **Shell:** 226px sidebar (194px below 1450px; hidden below 1050px and replaced by a horizontal `mobile-nav` strip) plus the main area.
- **Top bar:** 82px, glass (`#11130ed9` + blur), with context on the left (circular gold Arena icon, Arena name / category) and status on the right.
- **Content:** page heading (title + muted subtitle + filter controls) → 4-column metric tiles → two-column or three-column panels.
- Breakpoints: 1450px, 1050px, 650px.

## 7. Components to build (Blade + Tailwind 4, styled over Flux)

| Component | From the design |
|---|---|
| `x-brand.wordmark` | `.wordmark` |
| `x-layout.shell`, `x-layout.sidebar`, `x-layout.topbar`, `x-layout.mobile-nav` | `.shell`, `.sidebar`, `.topbar`, `.mobile-nav` |
| `x-metric` (label, value, context) | `.metric` |
| `x-panel` (head, actions) | `.panel`, `.panel-head` |
| `x-tag` | `.tag` (gold pill) |
| `x-progress` (value, optional baseline) | `.track` / `.fill` / `.baseline` (quota usage, coverage) |
| `x-eyebrow` | `.eyebrow`, `.section-label` |
| `x-insight-banner` | `.insight-banner` (gold left border) |
| `x-empty` | `.empty` (dashed panel) |
| `x-dropzone` | `.dropzone` (logo, cover and video uploads) |
| `x-stepper` | `.stepper` (Arena creation steps) |
| `x-challenge-card` | `.challenge-card` |
| `x-table` | `table.results` (right-aligned tabular numbers) |
| `x-heatmap` | `.heatmap` |
| `x-chart` | SVG line chart: gold solid primary, teal dashed secondary, grid `#ffffff13` |
| `x-event-row` | `.event-row` (activity feed) |
| `x-toast` | `.toast` (action feedback) |

Implementation:
- Tokens go in `resources/css/app.css` as a Tailwind 4 `@theme` (e.g. `--color-gold`, `--color-panel`), so classes like `bg-panel` and `text-gold` work.
- Flux accent: set `--color-accent: #e8bc43` and `--color-accent-foreground: #121209`, and force dark mode on `<html class="dark">`.
- Charts (ApexCharts) get a shared theme with the same palette, so they look like the design's SVG charts.

## 8. Navigation: design vs specification

The design shows **6 sections**: Create Arena · Arena & challenges · Live activity · Community intelligence · Cross insights · Sponsor report.
The specification (§2) defines **8 sections**: Overview · Arenas · Challenges · Submissions · Analytics · AI Intelligence · Plan and Usage · Team and Settings.

Proposed mapping:

| Design section | Spec screen |
|---|---|
| Create Arena | Arenas → Create Arena (stepper, dropzones, live preview) |
| Arena & challenges | Arenas + Challenges |
| Live activity | Overview (recent activity, cumulative chart) |
| Community intelligence | AI Intelligence |
| Cross insights | Analytics → multi-challenge comparison / heatmap |
| Sponsor report | **Not in the v1 spec.** Formatted advanced reports are "later release" (§13). Build it as a printable Analytics summary, or defer it |
| *(missing in design)* | Submissions/moderation, Plan and Usage, Team and Settings |

Use the spec's navigation and the design's visual language. Confirm with AgonUp whether "Sponsor report" is part of v1. **AgonUp Admin** reuses the same shell, with the tag "Admin" under the wordmark and its own navigation.
