"""Placeholder pattern definitions.

Every pattern is a compiled regex describing one family of placeholders
that must survive translation untouched:

- Curly variables: ``{PLAYER_NAME}``, ``{hp}``, ``{0}``, ``{item_03}``
- printf-style: ``%s``, ``%d``, ``%03d``, ``%1$s``, ``%%``
- C-style color tags used by many games: ``[c:red]...[/c]`` style stays
  out of scope; only ``[COLOR=#...]``-like and ``<...>`` tags that clearly
  look like markup are matched.

Adding a new game format later means appending one regex here — nothing
else in the pipeline changes.
"""

import re

# {NAME}, {name}, {0}, {player_hp}
CURLY_BRACES = re.compile(r"\{[A-Za-z0-9_][A-Za-z0-9_.\-]*\}")

# %s %d %03d %-5s %+.2f %1$s %*d ... (printf family) and %% escape
PRINTF = re.compile(
    r"%(?:\d+\$)?[-+#0 ]*(?:\d+|\*)?(?:\.(?:\d+|\*))?[hlLqjzt]?[diuoxXfFeEgGaAcCsSpn]"
)
PERCENT_ESCAPE = re.compile(r"%%")

# <color=#fff> </b> <i> <size=14> ... tags found in game text.
# Tag name starts with a letter; everything up to '>' is kept together so
# <color=#ff0000> (value glued to the name) is matched too.
ANGLE_TAGS = re.compile(r"</?[A-Za-z][A-Za-z0-9_\-]*(?:\s*=?[^>\s]*)*(?:\s+[^>\s]+)*\s*/?>")

# ${name} used by some engines
DOLLAR_CURLY = re.compile(r"\$\{[A-Za-z0-9_][A-Za-z0-9_\-]*\}")

# {{name}} templating (double braces must be matched BEFORE single braces)
DOUBLE_CURLY = re.compile(r"\{\{\s*[A-Za-z0-9_][A-Za-z0-9_.\-]*\s*\}\}")


# Ordered by priority: earlier patterns claim their matches first.
ALL_PATTERNS = [
    DOUBLE_CURLY,
    DOLLAR_CURLY,
    CURLY_BRACES,
    PERCENT_ESCAPE,  # before PRINTF so %% is never read as '% s'
    PRINTF,
    ANGLE_TAGS,
]


def find_placeholders(text: str):
    """Return placeholders found in *text* (left to right, non-overlapping).

    LF-BUG-004: the old overlap predicate (``s <= start < e or s < end <=
    e``) missed a later match that FULLY CONTAINS an already-claimed span
    (e.g. ``<color={X}>`` containing ``{X}``): the detector then returned a
    placeholder whose token was never inserted, which made the affected
    line permanently untranslatable/unsaveable.

    Policy (explicit now):
    - Candidates from all patterns are collected, then claimed greedily by
      position; on the same start the LONGER span wins (a whole tag beats
      the variable inside it), then the earlier pattern's priority wins.
    - A candidate overlapping any claimed span — including full containment
      in either direction — is dropped.
    The result is always a consistent list: protecting it inserts exactly
    one token per reported placeholder.
    """
    candidates = []
    for priority, pattern in enumerate(ALL_PATTERNS):
        for match in pattern.finditer(text):
            candidates.append((match.start(), match.end(), priority))
    # Earliest start first; on ties the longer span first; then priority.
    candidates.sort(key=lambda c: (c[0], -(c[1] - c[0]), c[2]))

    claimed = []
    for start, end, _priority in candidates:
        # Correct interval-overlap test (handles containment both ways).
        if any(not (end <= s or start >= e) for s, e in claimed):
            continue
        claimed.append((start, end))
    claimed.sort()
    return [text[start:end] for start, end in claimed]
