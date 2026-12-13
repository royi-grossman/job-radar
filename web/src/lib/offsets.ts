/**
 * The API's offsets count Unicode code points; JavaScript string indexes count UTF-16 units.
 * Returns the UTF-16 index of code point `offset` in `text` (the text's length for the offset just
 * past the last code point), or null when `offset` is not a whole number in that range.
 */
export function codePointToUtf16(text: string, offset: number): number | null {
  if (!Number.isInteger(offset) || offset < 0) {
    return null;
  }
  let index = 0;
  for (let point = 0; point < offset; point++) {
    const code = text.codePointAt(index);
    if (code === undefined) {
      return null;
    }
    index += code > 0xffff ? 2 : 1;
  }
  return index;
}
