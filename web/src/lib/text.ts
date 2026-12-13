import type { EvidenceItem } from "../api/types";
import { codePointToUtf16 } from "./offsets";

/** A highlighted range of one field, in UTF-16 indexes, with the facts it is evidence for. */
export interface Mark {
  start: number;
  end: number;
  facts: readonly string[];
}

/** A run of text, highlighted when `facts` is not null. */
export interface Segment {
  text: string;
  facts: readonly string[] | null;
}

/** One block of the body; `start` and `end` are UTF-16 indexes into the whole body. */
export interface Paragraph {
  start: number;
  end: number;
  segments: readonly Segment[];
}

const BREAK = /\r\n|\n/g;
const NOT_BLANK = /\S/;

/**
 * The marks for `field` ("title" or "body") of `text`: evidence of other fields, with null,
 * reversed or out-of-range offsets is left out; overlapping or touching ranges are merged and list
 * every fact once. Sorted by start.
 */
export function buildMarks(text: string, field: string, evidence: readonly EvidenceItem[]): Mark[] {
  const ranges: { start: number; end: number; fact: string }[] = [];
  for (const item of evidence) {
    if (item.field !== field || item.start === null || item.end === null) {
      continue;
    }
    const start = codePointToUtf16(text, item.start);
    const end = codePointToUtf16(text, item.end);
    if (start !== null && end !== null && start < end) {
      ranges.push({ start, end, fact: item.fact });
    }
  }
  ranges.sort((a, b) => a.start - b.start);
  const marks: { start: number; end: number; facts: string[] }[] = [];
  for (const { start, end, fact } of ranges) {
    const last = marks.at(-1);
    if (last !== undefined && start <= last.end) {
      last.end = Math.max(last.end, end);
      if (!last.facts.includes(fact)) {
        last.facts.push(fact);
      }
    } else {
      marks.push({ start, end, facts: [fact] });
    }
  }
  return marks;
}

/** `text` cut at the mark boundaries; the segments concatenate back to `text`. */
export function splitSegments(text: string, marks: readonly Mark[]): Segment[] {
  const segments: Segment[] = [];
  let at = 0;
  for (const mark of marks) {
    if (mark.start > at) {
      segments.push({ text: text.slice(at, mark.start), facts: null });
    }
    segments.push({ text: text.slice(mark.start, mark.end), facts: mark.facts });
    at = mark.end;
  }
  if (at < text.length) {
    segments.push({ text: text.slice(at), facts: null });
  }
  return segments;
}

/** The UTF-16 ranges of the runs of non-blank lines. */
function blocks(body: string): [number, number][] {
  const found: [number, number][] = [];
  let open: [number, number] | null = null;
  let lineStart = 0;
  const addLine = (lineEnd: number) => {
    if (!NOT_BLANK.test(body.slice(lineStart, lineEnd))) {
      open = null;
    } else if (open === null) {
      open = [lineStart, lineEnd];
      found.push(open);
    } else {
      open[1] = lineEnd;
    }
  };
  for (const match of body.matchAll(BREAK)) {
    addLine(match.index);
    lineStart = match.index + match[0].length;
  }
  addLine(body.length);
  return found;
}

/**
 * The body cut at blank lines (empty or whitespace-only lines, LF or CRLF). The blank lines are
 * not part of any paragraph; a mark crossing a break is clipped into each paragraph it touches.
 */
export function splitParagraphs(body: string, marks: readonly Mark[]): Paragraph[] {
  return blocks(body).map(([start, end]) => {
    const inside: Mark[] = [];
    for (const mark of marks) {
      if (mark.start < end && mark.end > start) {
        inside.push({
          start: Math.max(mark.start, start) - start,
          end: Math.min(mark.end, end) - start,
          facts: mark.facts,
        });
      }
    }
    return { start, end, segments: splitSegments(body.slice(start, end), inside) };
  });
}
