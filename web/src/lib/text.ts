import type { EvidenceItem } from "../api/types";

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

/**
 * The marks for `field` ("title" or "body") of `text`: evidence of other fields, with null,
 * reversed or out-of-range offsets is left out; overlapping or touching ranges are merged and list
 * every fact once. Sorted by start.
 */
export function buildMarks(
  _text: string,
  _field: string,
  _evidence: readonly EvidenceItem[],
): Mark[] {
  throw new Error("not implemented");
}

/** `text` cut at the mark boundaries; the segments concatenate back to `text`. */
export function splitSegments(_text: string, _marks: readonly Mark[]): Segment[] {
  throw new Error("not implemented");
}

/**
 * The body cut at blank lines (empty or whitespace-only lines, LF or CRLF). The blank lines are
 * not part of any paragraph; a mark crossing a break is clipped into each paragraph it touches.
 */
export function splitParagraphs(_body: string, _marks: readonly Mark[]): Paragraph[] {
  throw new Error("not implemented");
}
