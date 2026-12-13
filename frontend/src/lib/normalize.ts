/** Keep evidence matching identical to extraction/validation.py._normalize_quote. */
const quotePairs: Record<string, string> = {
  "\u201c": '"',
  "\u201d": '"',
  "\u201e": '"',
  "\u201f": '"',
  "\u00ab": '"',
  "\u00bb": '"',
  "\u2018": "'",
  "\u2019": "'",
  "\u201a": "'",
  "\u201b": "'",
  "\u0060": "'",
};

/** Python's str.isspace()/re \s set, used by the backend's \s+ expression. */
function isPythonWhitespace(character: string): boolean {
  const codePoint = character.codePointAt(0)!;
  return (
    (codePoint >= 0x09 && codePoint <= 0x0d) ||
    (codePoint >= 0x1c && codePoint <= 0x20) ||
    codePoint === 0x85 ||
    codePoint === 0xa0 ||
    codePoint === 0x1680 ||
    (codePoint >= 0x2000 && codePoint <= 0x200a) ||
    codePoint === 0x2028 ||
    codePoint === 0x2029 ||
    codePoint === 0x202f ||
    codePoint === 0x205f ||
    codePoint === 0x3000
  );
}

export function normalizeQuote(value: string): string {
  let normalized = "";
  let pendingWhitespace = false;

  for (const character of value) {
    if (isPythonWhitespace(character)) {
      pendingWhitespace = normalized.length > 0;
      continue;
    }

    if (pendingWhitespace) normalized += " ";
    normalized += quotePairs[character] ?? character;
    pendingWhitespace = false;
  }

  return normalized;
}

type NormalizedText = {
  value: string;
  /** Original UTF-16 offsets for each normalized UTF-16 code unit. */
  starts: number[];
  ends: number[];
};

/** Normalize while retaining source offsets so the UI can display original text. */
export function normalizeQuoteWithOffsets(value: string): NormalizedText {
  let normalized = "";
  const starts: number[] = [];
  const ends: number[] = [];
  let sourceOffset = 0;
  let pendingWhitespaceStart: number | undefined;

  const append = (character: string, start: number, end: number) => {
    normalized += character;
    for (let index = 0; index < character.length; index += 1) {
      starts.push(start);
      ends.push(end);
    }
  };

  for (const sourceCharacter of value) {
    const start = sourceOffset;
    const end = start + sourceCharacter.length;
    sourceOffset = end;

    if (isPythonWhitespace(sourceCharacter)) {
      if (pendingWhitespaceStart === undefined) pendingWhitespaceStart = start;
      continue;
    }

    if (pendingWhitespaceStart !== undefined && normalized.length > 0) {
      append(" ", pendingWhitespaceStart, start);
    }
    pendingWhitespaceStart = undefined;
    append(quotePairs[sourceCharacter] ?? sourceCharacter, start, end);
  }

  return { value: normalized, starts, ends };
}
