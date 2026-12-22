import type { ReactNode } from "react";
import type { JobRow, Order, Sort } from "../../api/types";
import { AbroadBadge } from "../../components/abroad-badge";
import { AtsBadge } from "../../components/ats-badge";
import { CompanyLogo } from "../../components/company-logo";
import { ScoreBar } from "../../components/score-ring";
import { Badge } from "../../components/ui/badge";
import { VerdictChip } from "../../components/verdict-chip";
import type { Column } from "../../components/virtual-table";
import { formatRelative } from "../../lib/format";
import { t, tValue } from "../../strings/t";

const DEFAULT_ORDER: Record<Sort, Order> = { score: "desc", date: "desc", company: "asc" };

export interface SortState {
  sort?: Sort;
  order?: Order;
}

export function jobColumns(
  { sort, order }: SortState,
  watchlist: boolean,
  onSort: (next: SortState) => void,
): Column<JobRow>[] {
  const active = sort ?? "score";
  const direction = order ?? DEFAULT_ORDER[active];
  const sorted = direction === "asc" ? "ascending" : "descending";

  const sortable = (
    column: Sort,
    label: string,
    cell: (row: JobRow) => ReactNode,
  ): Column<JobRow> => ({
    id: column,
    cell,
    sorted: column === active ? sorted : undefined,
    header: (
      <button
        type="button"
        className="font-medium hover:text-foreground"
        onClick={() => {
          if (column !== active) {
            onSort({ sort: column, order: undefined });
            return;
          }
          const flipped = direction === "asc" ? "desc" : "asc";
          onSort({ sort, order: flipped === DEFAULT_ORDER[column] ? undefined : flipped });
        }}
      >
        {label}
      </button>
    ),
  });

  const columns: Column<JobRow>[] = [
    sortable("score", t("jobs.columnScore"), (row) => <ScoreBar value={row.score} />),
    {
      id: "title",
      header: t("jobs.columnTitle"),
      cell: (row) => (
        <span className="flex items-center gap-2">
          <span dir="auto" className="truncate">
            {row.title}
          </span>
          {row.abroad && <AbroadBadge />}
          {row.closed && <Badge data-testid="closed-chip">{t("jobs.closed")}</Badge>}
        </span>
      ),
    },
    sortable("company", t("jobs.columnCompany"), (row) =>
      row.company ? (
        <span className="flex items-center gap-2">
          <CompanyLogo id={row.company.id} name={row.company.name} size="sm" />
          <span dir="auto" className="truncate">
            {row.company.name}
          </span>
        </span>
      ) : (
        t("common.none")
      ),
    ),
    {
      id: "verdict",
      header: t("jobs.columnVerdict"),
      cell: (row) => (
        <VerdictChip verdict={row.verdict} factsMissing={row.facts_missing} method={row.method} />
      ),
    },
    {
      id: "role_family",
      header: t("jobs.columnRoleFamily"),
      cell: (row) =>
        row.role_family === null ? t("common.none") : tValue("roleFamily", row.role_family),
    },
    {
      id: "min_years",
      header: t("jobs.columnMinYears"),
      cell: (row) => <span className="tabular-nums">{row.min_years ?? t("common.none")}</span>,
    },
    {
      id: "ats",
      header: t("jobs.columnHiringSystem"),
      cell: (row) => <AtsBadge ats={row.ats} />,
    },
    sortable("date", t("jobs.columnFirstSeen"), (row) => (
      <span className="flex items-center gap-1.5 whitespace-nowrap">
        {formatRelative(row.first_seen_at, new Date())}
        {row.new_today && (
          <span
            role="img"
            data-testid="new-today-dot"
            aria-label={t("common.newToday")}
            className="size-2 rounded-full bg-brand glow"
          />
        )}
      </span>
    )),
  ];
  if (watchlist) {
    columns.push({
      id: "reason",
      header: t("jobs.columnReason"),
      cell: (row) => (
        <span className="flex gap-1">
          {row.watch_reasons.map((reason) => (
            <Badge key={reason} data-testid="reason-chip">
              {reason === "company" ? t("jobs.reasonCompany") : t("jobs.reasonPosting")}
            </Badge>
          ))}
        </span>
      ),
    });
  }
  return columns;
}
