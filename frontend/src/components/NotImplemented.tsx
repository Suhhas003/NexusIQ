import { Alert, Badge, Card } from "@/components/ui";
import type { NavItem } from "@/lib/nav";

/** Honest placeholder: states that the screen has no backend yet. Shows no numbers. */
export function NotImplemented({ item }: { item: NavItem }) {
  return (
    <div className="max-w-3xl space-y-4">
      <header>
        <h1 className="text-2xl font-semibold text-ink">{item.label}</h1>
        <div className="mt-2 flex gap-2">
          {item.contribution && <Badge tone="brand">Research contribution {item.contribution}</Badge>}
          <Badge tone="amber">Scheduled: Phase {item.phase}</Badge>
        </div>
      </header>
      <Alert kind="warning">
        Not implemented yet. This screen has no working backend in the current build, so it shows no data.
      </Alert>
      <Card title="What this screen will do">
        <p className="text-sm text-slate-700">{item.summary}</p>
      </Card>
    </div>
  );
}
