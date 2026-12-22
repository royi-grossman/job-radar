import { Link } from "@tanstack/react-router";
import { Check, Copy, ExternalLink, MoreHorizontal, Send, UserRound } from "lucide-react";
import { motion, useReducedMotion } from "motion/react";
import { DropdownMenu } from "radix-ui";
import { type ReactNode, useEffect, useMemo, useState } from "react";
import { usePipeline } from "../../api/queries";
import type { PipelineCard } from "../../api/types";
import { CompanyLogo } from "../../components/company-logo";
import { ErrorBanner } from "../../components/error-banner";
import { PageHeader } from "../../components/page-header";
import { ScoreRing } from "../../components/score-ring";
import { Button } from "../../components/ui/button";
import { Sheet, SheetContent, SheetTitle } from "../../components/ui/sheet";
import { Skeleton } from "../../components/ui/skeleton";
import { jerusalemDay } from "../../lib/format";
import { loadPipelineLocal, type PipelineLocal, savePipelineLocal } from "../../lib/pipeline-store";
import { isWebUrl } from "../../lib/url";
import { t, tValue } from "../../strings/t";
import { ContactBlock, hasContact } from "./contact-block";

type Stage = PipelineCard["stage"];

export const STAGES: readonly Stage[] = ["saved", "contacted", "applied", "interview", "offer"];
const isStage = (value: string | undefined): value is Stage => STAGES.includes(value as Stage);
const COPIED_MS = 1500;

interface Placed extends PipelineCard {
  /** The stage on this device: the saved move, else the file's. */
  here: Stage;
}

function CardTile({
  card,
  onOpen,
  onMove,
}: {
  card: Placed;
  onOpen: () => void;
  onMove: (stage: Stage) => void;
}) {
  const reduced = useReducedMotion();
  const company = card.posting.company_name ?? t("common.none");
  const step = (delta: number) => {
    const next = STAGES[STAGES.indexOf(card.here) + delta];
    if (next !== undefined) {
      onMove(next);
    }
  };
  return (
    <motion.li
      layout={!reduced}
      layoutId={reduced ? undefined : card.id}
      transition={{ duration: 0.3, ease: [0.16, 1, 0.3, 1] }}
      data-testid="pipeline-card"
      data-card-id={card.id}
    >
      {/* biome-ignore lint/a11y/noStaticElementInteractions: dragging is a mouse extra; the menu moves cards by keyboard */}
      <div
        draggable
        onDragStart={(event) => {
          event.dataTransfer.setData("text/plain", card.id);
          event.dataTransfer.effectAllowed = "move";
        }}
        className="surface relative cursor-grab rounded-xl p-3 active:cursor-grabbing"
      >
        <button
          type="button"
          aria-label={
            hasContact(card.contact)
              ? t("pipeline.cardLabelContact", {
                  title: card.posting.title,
                  company,
                  role: card.contact.role || t("pipeline.noRole"),
                })
              : t("pipeline.cardLabel", { title: card.posting.title, company })
          }
          onClick={onOpen}
          onKeyDown={(event) => {
            if (event.altKey && (event.key === "ArrowRight" || event.key === "ArrowLeft")) {
              event.preventDefault();
              step(event.key === "ArrowRight" ? 1 : -1);
            }
          }}
          className="flex w-full min-w-0 flex-col text-start"
        >
          <span className="flex min-w-0 items-start gap-3 pe-7">
            <CompanyLogo
              id={card.posting.company_id}
              name={card.posting.company_name ?? ""}
              hasLogo={card.posting.has_logo}
            />
            <span className="flex min-w-0 flex-col">
              <span dir="auto" className="line-clamp-2 self-start text-sm font-medium">
                {card.posting.title}
              </span>
              <span dir="auto" className="line-clamp-2 self-start text-xs text-muted-foreground">
                {company}
              </span>
            </span>
          </span>
          {hasContact(card.contact) && (
            <ContactBlock contact={card.contact} stage={card.here} variant="card" />
          )}
        </button>
        <div className="absolute end-2 top-2">
          <MoveMenu
            label={t("pipeline.moveMenu", { title: card.posting.title })}
            current={card.here}
            onMove={onMove}
          />
        </div>
      </div>
    </motion.li>
  );
}

function MoveMenu({
  label,
  current,
  onMove,
}: {
  label: string;
  current: Stage;
  onMove: (stage: Stage) => void;
}) {
  return (
    <DropdownMenu.Root>
      <DropdownMenu.Trigger asChild>
        <Button variant="ghost" size="icon" aria-label={label} className="size-7 shrink-0">
          <MoreHorizontal aria-hidden="true" className="size-4" />
        </Button>
      </DropdownMenu.Trigger>
      <DropdownMenu.Portal>
        <DropdownMenu.Content
          align="end"
          sideOffset={4}
          className="z-50 min-w-40 rounded-xl border bg-card p-1 shadow-lg"
        >
          <DropdownMenu.Label className="px-2 py-1 text-xs text-muted-foreground">
            {t("pipeline.moveTo")}
          </DropdownMenu.Label>
          {STAGES.map((stage) => (
            <DropdownMenu.Item
              key={stage}
              disabled={stage === current}
              onSelect={() => onMove(stage)}
              className="flex cursor-pointer items-center rounded-lg px-2 py-1.5 text-sm outline-none data-[disabled]:opacity-40 data-[highlighted]:bg-accent"
            >
              {tValue("stage", stage)}
            </DropdownMenu.Item>
          ))}
        </DropdownMenu.Content>
      </DropdownMenu.Portal>
    </DropdownMenu.Root>
  );
}

function Column({
  stage,
  cards,
  onDropCard,
  children,
}: {
  stage: Stage;
  cards: number;
  onDropCard: (id: string) => void;
  children: ReactNode;
}) {
  const [over, setOver] = useState(false);
  return (
    <section
      aria-label={tValue("stage", stage)}
      data-testid="pipeline-column"
      data-stage={stage}
      onDragOver={(event) => {
        event.preventDefault();
        setOver(true);
      }}
      onDragLeave={() => setOver(false)}
      onDrop={(event) => {
        event.preventDefault();
        setOver(false);
        const id = event.dataTransfer.getData("text/plain");
        if (id !== "") {
          onDropCard(id);
        }
      }}
      className={`flex min-h-64 min-w-0 flex-col gap-3 overflow-hidden rounded-card border bg-card/30 p-3 transition-colors ${over ? "border-primary bg-accent/40" : ""}`}
    >
      <h2 className="flex items-center justify-between px-1 text-sm font-medium text-muted-foreground">
        {tValue("stage", stage)}
        <span className="rounded-full bg-muted px-2 py-0.5 text-xs tabular-nums">{cards}</span>
      </h2>
      <ul className="-mx-1 flex min-h-0 flex-col gap-2 overflow-y-auto px-1 pb-1">{children}</ul>
      {cards === 0 && (
        <p className="grid flex-1 place-items-center px-1 text-xs text-muted-foreground">
          {t("pipeline.empty")}
        </p>
      )}
    </section>
  );
}

function CardPanel({
  card,
  sent,
  onClose,
  onMove,
  onSend,
}: {
  card: Placed | undefined;
  sent: boolean;
  onClose: () => void;
  onMove: (stage: Stage) => void;
  onSend: () => void;
}) {
  const [copied, setCopied] = useState(false);
  useEffect(() => {
    if (!copied) {
      return;
    }
    const timer = setTimeout(() => setCopied(false), COPIED_MS);
    return () => clearTimeout(timer);
  }, [copied]);
  const copy = async () => {
    if (card?.draft) {
      try {
        await navigator.clipboard.writeText(card.draft);
        setCopied(true);
      } catch {
        // Copying is refused without permission; the text stays selectable.
      }
    }
  };
  return (
    <Sheet open={card !== undefined} onOpenChange={(open) => !open && onClose()}>
      <SheetContent
        data-testid="pipeline-panel"
        aria-describedby={undefined}
        closeLabel={t("common.close")}
      >
        {card && (
          <>
            <header className="flex items-center gap-4">
              <CompanyLogo
                id={card.posting.company_id}
                name={card.posting.company_name ?? ""}
                hasLogo={card.posting.has_logo}
                size="lg"
              />
              <div className="flex min-w-0 flex-col">
                <SheetTitle dir="auto" className="text-xl font-semibold">
                  {card.posting.title}
                </SheetTitle>
                <p dir="auto" className="text-muted-foreground">
                  {card.posting.company_name ?? t("common.none")}
                </p>
              </div>
            </header>
            <div className="flex flex-wrap items-center gap-2">
              {isWebUrl(card.posting.url) && (
                <a
                  href={card.posting.url}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="inline-flex items-center gap-1.5 rounded-lg border bg-card/60 px-3 py-1.5 text-sm hover:bg-accent"
                >
                  {t("pipeline.openPosting")}
                  <ExternalLink aria-hidden="true" className="size-3.5" />
                </a>
              )}
              {card.posting.company_id !== null && (
                <Link
                  to="/companies/$id"
                  params={{ id: String(card.posting.company_id) }}
                  className="rounded-lg border bg-card/60 px-3 py-1.5 text-sm hover:bg-accent"
                >
                  {card.posting.company_name}
                </Link>
              )}
              <MoveMenu
                label={t("pipeline.moveMenu", { title: card.posting.title })}
                current={card.here}
                onMove={onMove}
              />
              <span className="rounded-full bg-muted px-2.5 py-0.5 text-xs">
                {tValue("stage", card.here)}
              </span>
            </div>
            <ol aria-hidden="true" className="grid grid-cols-5 gap-1.5">
              {STAGES.map((stage) => (
                <li key={stage} className="flex flex-col gap-1.5">
                  <span
                    className={`h-1.5 rounded-full ${STAGES.indexOf(stage) <= STAGES.indexOf(card.here) ? "bg-brand" : "bg-muted"}`}
                  />
                  <span
                    className={`text-xs ${stage === card.here ? "font-medium" : "text-muted-foreground"}`}
                  >
                    {tValue("stage", stage)}
                  </span>
                </li>
              ))}
            </ol>
            <section className="flex flex-col gap-2">
              {hasContact(card.contact) ? (
                <>
                  <h3 className="font-semibold">{tValue("contactLabel", card.here)}</h3>
                  <div className="surface flex items-center gap-3 rounded-xl p-3">
                    <span className="grid size-10 shrink-0 place-items-center rounded-full bg-accent text-primary">
                      <UserRound aria-hidden="true" className="size-5" />
                    </span>
                    <ContactBlock contact={card.contact} stage={card.here} variant="panel" />
                  </div>
                </>
              ) : (
                <>
                  <h3 className="font-semibold">{t("pipeline.contact")}</h3>
                  <p className="text-sm text-muted-foreground">{t("pipeline.noContact")}</p>
                </>
              )}
            </section>
            <section className="flex flex-col gap-2">
              <h3 className="font-semibold">{t("pipeline.draft")}</h3>
              {card.draft ? (
                <p
                  data-testid="pipeline-draft"
                  dir="auto"
                  className="surface rounded-xl p-5 leading-7 whitespace-pre-wrap"
                >
                  {card.draft}
                </p>
              ) : (
                <p className="text-sm text-muted-foreground">{t("pipeline.noDraft")}</p>
              )}
              <div className="flex gap-2">
                <Button variant="outline" disabled={!card.draft} onClick={() => void copy()}>
                  {copied ? (
                    <Check aria-hidden="true" className="size-4" />
                  ) : (
                    <Copy aria-hidden="true" className="size-4" />
                  )}
                  {copied ? t("common.copied") : t("common.copy")}
                </Button>
                <Button disabled={sent} onClick={onSend}>
                  <Send aria-hidden="true" className="size-4" />
                  {sent ? t("pipeline.markedSent") : t("pipeline.markSent")}
                </Button>
              </div>
            </section>
            {card.note && (
              <section className="flex flex-col gap-1">
                <h3 className="font-semibold">{t("pipeline.note")}</h3>
                <p dir="auto" className="text-sm whitespace-pre-wrap">
                  {card.note}
                </p>
              </section>
            )}
          </>
        )}
      </SheetContent>
    </Sheet>
  );
}

export function PipelineScreen() {
  const pipeline = usePipeline();
  const today = jerusalemDay(new Date());
  const [local, setLocal] = useState<PipelineLocal>(() => loadPipelineLocal(today));
  const [openId, setOpenId] = useState<string>();
  useEffect(() => savePipelineLocal(local), [local]);

  const cards = useMemo<Placed[]>(
    () =>
      (pipeline.data?.cards ?? []).map((card) => {
        const moved = local.moves[card.id];
        return { ...card, here: isStage(moved) ? moved : card.stage };
      }),
    [pipeline.data, local.moves],
  );
  const move = (id: string, stage: Stage) => {
    if (!cards.some((card) => card.id === id)) {
      return;
    }
    setLocal((previous) => ({ ...previous, moves: { ...previous.moves, [id]: stage } }));
  };
  const send = (card: Placed) =>
    setLocal((previous) => ({
      ...previous,
      sent: previous.sent.includes(card.id) ? previous.sent : [...previous.sent, card.id],
      moves: card.here === "saved" ? { ...previous.moves, [card.id]: "contacted" } : previous.moves,
    }));
  const known = useMemo(() => new Set(cards.map((card) => card.id)), [cards]);
  // A card that left the file no longer counts as sent today.
  const sentToday = local.sent.filter((id) => known.has(id)).length;
  const quota = pipeline.data?.quota;
  const remaining = quota ? Math.max(0, quota.limit - quota.used - sentToday) : 0;
  const open = cards.find((card) => card.id === openId);

  return (
    <>
      <PageHeader
        title={t("pipeline.title")}
        subtitle={t("pipeline.subtitle")}
        actions={
          quota && (
            <div className="flex items-center gap-3">
              <div className="flex flex-col items-end text-sm">
                <span className="text-muted-foreground">{t("pipeline.quota")}</span>
                <span data-testid="quota-text" className="tabular-nums">
                  {t("pipeline.quotaLabel", {
                    used: quota.used + sentToday,
                    limit: quota.limit,
                  })}
                </span>
              </div>
              {quota.limit > 0 && (
                <ScoreRing
                  value={remaining}
                  max={quota.limit}
                  label={t("pipeline.quota")}
                  className="size-16 [&_span]:text-lg"
                />
              )}
            </div>
          )
        }
      />
      <ErrorBanner error={pipeline.error} onRetry={() => void pipeline.refetch()} />
      {pipeline.isPending && <Skeleton className="h-64" />}
      {pipeline.data && (
        <div className="grid min-h-80 flex-1 grid-cols-5 grid-rows-[minmax(0,1fr)] gap-3">
          {STAGES.map((stage) => {
            const inStage = cards.filter((card) => card.here === stage);
            return (
              <Column
                key={stage}
                stage={stage}
                cards={inStage.length}
                onDropCard={(id) => move(id, stage)}
              >
                {inStage.map((card) => (
                  <CardTile
                    key={card.id}
                    card={card}
                    onOpen={() => setOpenId(card.id)}
                    onMove={(next) => move(card.id, next)}
                  />
                ))}
              </Column>
            );
          })}
        </div>
      )}
      <CardPanel
        card={open}
        sent={open !== undefined && local.sent.includes(open.id)}
        onClose={() => setOpenId(undefined)}
        onMove={(stage) => open && move(open.id, stage)}
        onSend={() => open && send(open)}
      />
    </>
  );
}
