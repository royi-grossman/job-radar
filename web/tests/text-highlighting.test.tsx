import { render } from "@testing-library/react";
import { expect, test } from "vitest";
import type { EvidenceItem } from "@/api/types";
import { PostingBody } from "@/components/posting-body";
import { codePointToUtf16 } from "@/lib/offsets";
import { buildMarks, splitParagraphs, splitSegments } from "@/lib/text";
import { renderWithServices } from "./support/render";

/** The `[start, end)` code-point offsets of `part` in `text`, as the API counts them. */
function span(text: string, part: string): { start: number; end: number } {
  const index = text.indexOf(part);
  expect(index).toBeGreaterThanOrEqual(0);
  const start = Array.from(text.slice(0, index)).length;
  return { start, end: start + Array.from(part).length };
}

function item(overrides: Partial<EvidenceItem>): EvidenceItem {
  return { fact: "min_years", field: "body", text: "", start: null, end: null, ...overrides };
}

const MIXED = "🚀 דרוש/ה מפתח/ת Backend 𝔸 👩‍💻\r\n\r\nניסיון של 3+ שנים 😀 ב-Python\nעוד שורה";

test("every code point offset converts to the matching UTF-16 index", () => {
  const points = Array.from(MIXED);
  for (let offset = 0; offset <= points.length; offset += 1) {
    expect(codePointToUtf16(MIXED, offset)).toBe(points.slice(0, offset).join("").length);
  }
});

test("offsets outside the text do not convert", () => {
  const count = Array.from(MIXED).length;
  expect(codePointToUtf16(MIXED, -1)).toBeNull();
  expect(codePointToUtf16(MIXED, 1.5)).toBeNull();
  expect(codePointToUtf16(MIXED, count + 1)).toBeNull();
});

test("a highlight after characters outside the BMP covers exactly the evidence", () => {
  for (const part of ["מפתח/ת", "3+ שנים", "😀 ב-Python", "𝔸 👩‍💻", "עוד שורה"]) {
    const range = span(MIXED, part);
    const marks = buildMarks(MIXED, "body", [item({ ...range, text: part })]);
    expect(marks).toHaveLength(1);
    expect(MIXED.slice(marks[0]?.start, marks[0]?.end)).toBe(part);
  }
});

test("only items of the requested field are marked", () => {
  const text = "Senior Backend Developer";
  const evidence = [
    item({ field: "title", fact: "seniority", text: "Senior", ...span(text, "Senior") }),
    item({ field: "body", fact: "role_family", text: "Backend", ...span(text, "Backend") }),
  ];
  const title = buildMarks(text, "title", evidence);
  expect(title.map((mark) => text.slice(mark.start, mark.end))).toEqual(["Senior"]);
  const body = buildMarks(text, "body", evidence);
  expect(body.map((mark) => text.slice(mark.start, mark.end))).toEqual(["Backend"]);
});

test("null, reversed, empty and out-of-range items make no mark", () => {
  const text = "three years 😀";
  const length = Array.from(text).length;
  const marks = buildMarks(text, "body", [
    item({ start: null, end: null }),
    item({ start: 0, end: null }),
    item({ start: null, end: 3 }),
    item({ start: 5, end: 2 }),
    item({ start: 4, end: 4 }),
    item({ start: -1, end: 3 }),
    item({ start: 0, end: length + 1 }),
    item({ start: length + 5, end: length + 9 }),
  ]);
  expect(marks).toEqual([]);
});

test("overlapping ranges merge into one mark that lists both facts", () => {
  const text = "senior developer with five years";
  const marks = buildMarks(text, "body", [
    item({ fact: "min_years", ...span(text, "with five years") }),
    item({ fact: "seniority", ...span(text, "developer with") }),
  ]);
  expect(marks).toHaveLength(1);
  expect(text.slice(marks[0]?.start, marks[0]?.end)).toBe("developer with five years");
  expect([...(marks[0]?.facts ?? [])].sort()).toEqual(["min_years", "seniority"]);
});

test("touching ranges merge and separate ranges come out in order", () => {
  const text = "abc def ghi";
  const marks = buildMarks(text, "body", [
    item({ start: 8, end: 11 }),
    item({ start: 0, end: 2 }),
    item({ fact: "seniority", start: 2, end: 3 }),
  ]);
  expect(marks.map((mark) => text.slice(mark.start, mark.end))).toEqual(["abc", "ghi"]);
});

test("segments join back to the original text", () => {
  const marks = buildMarks(MIXED, "body", [item({ ...span(MIXED, "3+ שנים") })]);
  const segments = splitSegments(MIXED, marks);
  expect(segments.map((segment) => segment.text).join("")).toBe(MIXED);
  expect(segments.filter((segment) => segment.facts !== null).map((s) => s.text)).toEqual([
    "3+ שנים",
  ]);
});

test("paragraphs break at blank lines and keep single newlines", () => {
  const body = "first\nstill first\r\n\r\nשנייה 😀\n   \n\n\nthird\r\nline\n";
  const paragraphs = splitParagraphs(body, []);
  expect(paragraphs).toHaveLength(3);
  for (const paragraph of paragraphs) {
    const text = paragraph.segments.map((segment) => segment.text).join("");
    expect(text).toBe(body.slice(paragraph.start, paragraph.end));
    expect(text.trim()).not.toBe("");
  }
  const texts = paragraphs.map((p) =>
    p.segments
      .map((s) => s.text)
      .join("")
      .trimEnd(),
  );
  expect(texts).toEqual(["first\nstill first", "שנייה 😀", "third\r\nline"]);
});

test("a highlight across a paragraph break is split with nothing lost or repeated", () => {
  const body = "😀 need five\r\n\r\nyears of work";
  const marks = buildMarks(body, "body", [item({ ...span(body, "five\r\n\r\nyears") })]);
  const paragraphs = splitParagraphs(body, marks);
  const marked = paragraphs.map((paragraph) =>
    paragraph.segments
      .filter((segment) => segment.facts !== null)
      .map((segment) => segment.text)
      .join(""),
  );
  expect(marked).toEqual(["five", "years"]);
  expect(paragraphs.map((p) => p.segments.map((s) => s.text).join(""))).toEqual([
    "😀 need five",
    "years of work",
  ]);
});

test("the rendered body has one automatic-direction paragraph per block and its marks", () => {
  const body = "🚀 שלום\n\nRequires 3 years of Python";
  const marks = buildMarks(body, "body", [item({ ...span(body, "3 years") })]);
  const { container } = renderWithServices(<PostingBody body={body} marks={marks} />);
  const paragraphs = container.querySelectorAll("p");
  expect(paragraphs).toHaveLength(2);
  for (const paragraph of paragraphs) {
    expect(paragraph).toHaveAttribute("dir", "auto");
  }
  const highlighted = container.querySelectorAll("mark");
  expect(highlighted).toHaveLength(1);
  expect(highlighted[0]?.textContent).toBe("3 years");
  expect(highlighted[0]).toHaveAttribute("data-facts", "min_years");
  expect(paragraphs[1]?.textContent).toBe("Requires 3 years of Python");
});

test("markup in a posting body is shown as text", () => {
  const body = "<img src=x onerror=alert(1)> & <b>bold</b>";
  const { container } = render(<PostingBody body={body} />);
  expect(container.querySelector("img")).toBeNull();
  expect(container.textContent).toBe(body);
});
