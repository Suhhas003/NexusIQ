import { Construction } from "lucide-react";
import { Alert, Badge, Card, PageHeader } from "@/components/ui";
import type { NavItem } from "@/lib/nav";

/** Honest placeholder: states that the screen has no backend yet. Shows no numbers. */
export function NotImplemented({ item }: { item: NavItem }) {
  return (
    <div className="max-w-3xl space-y-4">
      <PageHeader
        eyebrow={<>{item.contribution && <Badge tone="brand">Research contribution {item.contribution}</Badge>}
          <Badge tone="amber">Scheduled: milestone {item.phase}</Badge></>}
        title={item.label}
      />
      <Alert kind="warning">
        Not implemented yet. This screen has no working backend in the current build, so it shows no data.
      </Alert>
      <Card title="What this screen will do" icon={Construction}>
        <p className="text-sm text-slate-700">{item.summary}</p>
      </Card>
    </div>
  );
}
