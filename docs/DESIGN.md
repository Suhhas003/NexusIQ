# NexusIQ — Design System

Introduced in Milestone 4. All M1–M3 screens were restyled to it, and every later screen uses it.

## Direction

- **Sign-in, registration, onboarding:** dark green-black night background (`night-900` #0A1311), thin glowing mint
  curves, glass cards, and a glass "N" mark.
- **Loader:** light card with the N mark and an indeterminate mint bar.
- **App:**
  - dark sidebar with a soft glow;
  - mint active pill, icons, and a mint error-count badge on the Explorer item;
  - organization card at the bottom;
  - light main area;
  - top bar with global search (`/` shortcut), notifications, help and user menu.
- **Headings:** one accent word in a mint italic serif (Instrument Serif), for example "Decision evidence *readiness*".
- **Motion:** short rise/fade on cards (≤ 500 ms), a floating glass mark, and an auto-rotating 3D graph. Everything
  respects `prefers-reduced-motion`.

## Tokens (`frontend/src/app/globals.css`, Tailwind v4 `@theme`)

| Token | Value | Use |
|---|---|---|
| `brand-300` | #7EE2B8 | mint accent, active states, glow |
| `brand-400` | #4FCB98 | primary button, chart line |
| `brand-600` | #1F9268 | icons, links on light |
| `night-900` | #0A1311 | auth and sidebar background |
| `ink` | dark slate | body text |
| `line` | #E3E8E6 | card and table borders |

- **Fonts:** Geist (UI) and Instrument Serif (accent words).
- **Numbers:** use the `.tnum` class (tabular figures).

## Components

- **`components/brand.tsx`:**
  - `NMark`, `Logo`;
  - `GlassN`, the floating glass tile;
  - `GlowCurves`;
  - `Accent`, the serif accent word;
  - `Loader`.
- **`components/ui.tsx`:**
  - `Button` (primary, secondary, danger, ghost);
  - `Field` (icon, trailing slot, dark variant), `Select`;
  - `Card` (title icon), `Alert`, `Spinner`, `Skeleton`;
  - `Badge` (slate, brand, amber, red, green, violet);
  - `PageHeader` (eyebrow badges, title, subtitle, actions);
  - `Delta` (change chip).
- **`components/chart.tsx`:** ECharts wrapper, `CHART` palette, `Sparkline`.
- **`components/Graph3D.tsx`:**
  - a dependency-free 3D force layout with a perspective SVG projection;
  - drag to rotate, click to re-centre;
  - the layout is deterministic per graph.

## Honesty rules for the UI

- Synthetic data always carries a violet **Synthetic data** badge.
- Predictive and simulated results carry their label, for example "Predictive simulation".
- No placeholder logos, invented customers, testimonials, made-up statistics or third-party sign-in buttons.
- Screens without a backend say "Not implemented yet" and show no numbers.
- The dashboard date pill shows the reconciled period. It is not a date picker yet.

## Planned

M8 adds the public landing page with 3D and video elements in this style.
