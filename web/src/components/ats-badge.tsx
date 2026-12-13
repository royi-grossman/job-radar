import { tValue } from "../strings/t";
import { Badge } from "./ui/badge";

/** The hiring system of a posting; nothing when unknown. */
export function AtsBadge({ ats }: { ats: string | null }) {
  return ats === null ? null : (
    <Badge data-testid="ats-badge" className="bg-muted">
      {tValue("ats", ats)}
    </Badge>
  );
}
