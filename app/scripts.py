"""Check that translated text is written in the script its language uses.

Fast models sometimes return a sentence in English letters (romanized Hindi) or slip a
word from a neighbouring script (a Bengali word in Kannada). We catch both so the
translation can be retried, and never show garbled text to a frightened user.
"""

from __future__ import annotations

# Unicode block (start, end) and script name for each supported language.
SCRIPTS: dict[str, tuple[int, int, str]] = {
    "hi-IN": (0x0900, 0x097F, "Devanagari"),
    "mr-IN": (0x0900, 0x097F, "Devanagari"),
    "bn-IN": (0x0980, 0x09FF, "Bengali"),
    "pa-IN": (0x0A00, 0x0A7F, "Gurmukhi"),
    "gu-IN": (0x0A80, 0x0AFF, "Gujarati"),
    "ta-IN": (0x0B80, 0x0BFF, "Tamil"),
    "te-IN": (0x0C00, 0x0C7F, "Telugu"),
    "kn-IN": (0x0C80, 0x0CFF, "Kannada"),
    "ml-IN": (0x0D00, 0x0D7F, "Malayalam"),
}
LATIN_END = 0x024F
DANDA = (0x0964, 0x0965)  # sentence marks shared by many Indian scripts
GENERAL_PUNCTUATION = (0x2000, 0x206F)  # also holds the zero-width joiners
RUPEE_SIGN = 0x20B9
# A string this many Latin words long with no native letters is a romanized sentence, not a brand name.
ROMANIZED_WORD_LIMIT = 3


def script_name(language_code: str) -> str:
    return SCRIPTS[language_code][2] if language_code in SCRIPTS else "Latin"


def _allowed_extra(code: int) -> bool:
    return code in DANDA or code == RUPEE_SIGN or GENERAL_PUNCTUATION[0] <= code <= GENERAL_PUNCTUATION[1]


def script_ok(text: str, language_code: str) -> bool:
    """True if text uses only the language's script, plus Latin for names, numbers and links."""
    if language_code not in SCRIPTS or not text:
        return True
    start, end, _name = SCRIPTS[language_code]
    native = 0
    for char in text:
        code = ord(char)
        if start <= code <= end:
            native += 1
        elif code > LATIN_END and not _allowed_extra(code):
            return False  # a letter from some other script
    if native:
        return True
    latin_words = [w for w in text.split() if any(c.isalpha() for c in w)]
    return len(latin_words) < ROMANIZED_WORD_LIMIT
