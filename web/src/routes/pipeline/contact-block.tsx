import { EyeOff, UserRound } from "lucide-react";
import type { PipelineCard } from "../../api/types";
import { t, tValue } from "../../strings/t";

type Contact = NonNullable<PipelineCard["contact"]>;

/** True when the card has anything to show as a contact. */
export function hasContact(contact: PipelineCard["contact"]): contact is Contact {
  return Boolean(contact?.name || contact?.role);
}

/**
 * The person to reach out to: the role first, the masked name below it. The label follows the
 * column the card is in.
 */
export function ContactBlock({
  contact,
  stage,
  variant,
}: {
  contact: Contact;
  stage: string;
  variant: "card" | "panel";
}) {
  const card = variant === "card";
  return (
    <div
      data-testid="pipeline-contact"
      className={card ? "mt-2 flex flex-col gap-0.5 border-t pt-2 text-xs" : "flex flex-col gap-1"}
    >
      {card && (
        <span className="flex items-center gap-1 text-muted-foreground">
          <UserRound aria-hidden="true" className="size-3 shrink-0" />
          {tValue("contactLabel", stage)}
        </span>
      )}
      {contact.role && (
        <span dir="auto" className={`font-medium break-words ${card ? "line-clamp-2" : ""}`}>
          {contact.role}
        </span>
      )}
      {contact.name && (
        <span
          dir="auto"
          title={t("pipeline.nameHidden")}
          className="flex items-center gap-1 break-words text-muted-foreground"
        >
          <EyeOff aria-hidden="true" className="size-3 shrink-0" />
          <span className="sr-only">{t("pipeline.nameHidden")}: </span>
          {contact.name}
        </span>
      )}
    </div>
  );
}
