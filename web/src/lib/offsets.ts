/**
 * The API's offsets count Unicode code points; JavaScript string indexes count UTF-16 units.
 * Returns the UTF-16 index of code point `offset` in `text` (the text's length for the offset just
 * past the last code point), or null when `offset` is not a whole number in that range.
 */
export function codePointToUtf16(_text: string, _offset: number): number | null {
  throw new Error("not implemented");
}
