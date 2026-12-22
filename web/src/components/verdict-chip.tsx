import { t } from "../strings/t";
import { Badge } from "./ui/badge";

export interface VerdictChipProps {
  verdict: string;
  /** True shows "Checking…" until the classifier has answered. */
  factsMissing: boolean;
  /** "none" adds "Needs a look". */
  method?: string | null;
}

const LABELS = {
  fit: { key: "verdict.fit", className: "border-primary text-primary" },
  unknown: { key: "verdict.unknown", className: "" },
  unfit: { key: "verdict.unfit", className: "text-muted-foreground" },
} as const;

export function VerdictChip({ verdict, factsMissing, method }: VerdictChipProps) {
  const label = Object.hasOwn(LABELS, verdict) ? LABELS[verdict as keyof typeof LABELS] : null;
  const text = factsMissing ? t("verdict.checking") : label ? t(label.key) : verdict;
  return (
    <span className="inline-flex gap-1">
      <Badge
        data-testid="verdict-chip"
        className={factsMissing ? "border-dashed" : label?.className}
      >
        {text}
      </Badge>
      {method === "none" && !factsMissing && (
        <Badge data-testid="needs-look-chip" className="text-muted-foreground">
          {t("verdict.needsLook")}
        </Badge>
      )}
    </span>
  );
}
