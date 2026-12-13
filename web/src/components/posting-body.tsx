import { useMemo } from "react";
import { type Mark, type Segment, splitParagraphs } from "../lib/text";
import { tValue } from "../strings/t";
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from "./ui/tooltip";

const NO_MARKS: readonly Mark[] = [];

/** Text with its highlighted runs; each highlight names its facts on focus or hover. */
export function HighlightedText({ segments }: { segments: readonly Segment[] }) {
  let at = 0;
  return (
    <TooltipProvider delayDuration={100}>
      {segments.map((segment) => {
        const key = at;
        at += segment.text.length;
        if (segment.facts === null) {
          return <span key={key}>{segment.text}</span>;
        }
        return (
          <Tooltip key={key}>
            <TooltipTrigger asChild>
              <mark
                // biome-ignore lint/a11y/noNoninteractiveTabindex: the tooltip opens by keyboard
                tabIndex={0}
                data-facts={segment.facts.join(",")}
                className="rounded-sm bg-mark text-foreground"
              >
                {segment.text}
              </mark>
            </TooltipTrigger>
            <TooltipContent>
              {segment.facts.map((fact) => tValue("facts", fact)).join(", ")}
            </TooltipContent>
          </Tooltip>
        );
      })}
    </TooltipProvider>
  );
}

/** The body as paragraphs with `dir="auto"`, highlighted where `marks` say. */
export function PostingBody({ body, marks = NO_MARKS }: { body: string; marks?: readonly Mark[] }) {
  const paragraphs = useMemo(() => splitParagraphs(body, marks), [body, marks]);
  return (
    <div data-testid="posting-body" className="flex flex-col gap-3 text-sm leading-relaxed">
      {paragraphs.map((paragraph) => (
        <p
          key={paragraph.start}
          dir="auto"
          className="text-start whitespace-pre-wrap [unicode-bidi:plaintext]"
        >
          <HighlightedText segments={paragraph.segments} />
        </p>
      ))}
    </div>
  );
}
