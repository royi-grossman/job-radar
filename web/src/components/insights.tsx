import { useJobInsights } from "../api/queries";
import type { ModelInsight } from "../api/types";
import { t } from "../strings/t";
import { CompanyLogo } from "./company-logo";
import { Badge } from "./ui/badge";
import { VerdictChip } from "./verdict-chip";

/** `claude-opus-5-5` becomes "Claude Opus 5.5"; an id that does not look like one shows as it is. */
export function modelName(id: string): string {
  const match = /^claude-([a-z]+)-(\d+)(?:-(\d{1,2}))?$/.exec(id);
  if (match === null) {
    return id;
  }
  const [, family = "", major = "", minor] = match;
  const version = minor === undefined ? major : `${major}.${minor}`;
  return `Claude ${family.charAt(0).toUpperCase()}${family.slice(1)} ${version}`;
}

function Points({ title, items }: { title: string; items: readonly string[] }) {
  if (items.length === 0) {
    return null;
  }
  return (
    <div className="flex flex-col gap-1">
      <h4 className="text-xs tracking-wide text-muted-foreground uppercase">{title}</h4>
      <ul className="flex flex-col gap-1 text-sm">
        {items.map((item) => (
          <li key={item} dir="auto" className="flex gap-2">
            <span aria-hidden="true" className="mt-2 size-1.5 shrink-0 rounded-full bg-brand" />
            {item}
          </li>
        ))}
      </ul>
    </div>
  );
}

function ModelVerdict({ model }: { model: ModelInsight }) {
  return (
    <section data-testid="model-verdict" className="surface flex flex-col gap-3 rounded-card p-4">
      <div className="flex items-center justify-between gap-2">
        <h3 className="font-semibold">{t("insights.modelVerdict")}</h3>
        <Badge className="bg-muted/60">
          {t("insights.model", { model: modelName(model.model) })}
        </Badge>
      </div>
      <VerdictChip verdict={model.verdict} factsMissing={false} />
      <p dir="auto" className="text-sm leading-relaxed">
        {model.summary}
      </p>
      {model.quotes.length > 0 && (
        <div className="flex flex-col gap-1.5">
          <h4 className="text-xs tracking-wide text-muted-foreground uppercase">
            {t("insights.quotes")}
          </h4>
          {model.quotes.map((quote) => (
            <blockquote
              key={quote}
              dir="auto"
              className="border-s-2 border-primary ps-3 text-sm text-muted-foreground italic"
            >
              {quote}
            </blockquote>
          ))}
        </div>
      )}
      <div className="grid grid-cols-2 gap-4">
        <Points title={t("insights.strengths")} items={model.strengths} />
        <Points title={t("insights.gaps")} items={model.gaps} />
      </div>
    </section>
  );
}

/** The model's verdict when there is one; a failed load or no verdict shows nothing. */
export function ModelInsights({ postingId }: { postingId: number }) {
  const model = useJobInsights(postingId).data?.model;
  return model ? <ModelVerdict model={model} /> : null;
}

/** Similar open roles; a failed load shows nothing. */
export function SimilarRoles({
  postingId,
  onSelect,
}: {
  postingId: number;
  onSelect?: (postingId: number) => void;
}) {
  const data = useJobInsights(postingId).data;
  if (data === undefined) {
    return null;
  }
  return (
    <section className="flex flex-col gap-2">
      <h3 className="font-semibold">{t("insights.similar")}</h3>
      {data.similar.length === 0 ? (
        <p className="text-sm text-muted-foreground">{t("insights.similarEmpty")}</p>
      ) : (
        <ul className="flex flex-col gap-1.5">
          {data.similar.map((item) => (
            <li key={item.id}>
              <button
                type="button"
                data-testid="similar-item"
                onClick={() => onSelect?.(item.id)}
                className="surface flex w-full items-center gap-3 rounded-xl p-2.5 text-start transition-colors hover:bg-accent"
              >
                <CompanyLogo
                  id={item.company_id}
                  name={item.company_name}
                  hasLogo={item.has_logo}
                />
                <span className="flex min-w-0 flex-1 flex-col">
                  <span dir="auto" className="max-w-full self-start truncate text-sm font-medium">
                    {item.title}
                  </span>
                  <span
                    dir="auto"
                    className="max-w-full self-start truncate text-xs text-muted-foreground"
                  >
                    {item.company_name}
                  </span>
                </span>
                <span className="text-xs text-muted-foreground tabular-nums">
                  {t("insights.match", { score: Math.round(item.score) })}
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
