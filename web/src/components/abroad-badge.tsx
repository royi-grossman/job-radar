import { t } from "../strings/t";
import { Badge } from "./ui/badge";

/** Marks a posting outside Israel. */
export function AbroadBadge() {
  return (
    <Badge data-testid="abroad-chip" className="shrink-0 bg-muted/60">
      {t("common.abroad")}
    </Badge>
  );
}
