# com.acme.util

Small helpers for dates, text, and numbers.

2 symbols, 100% summarized.

### class DateRangeFormatter — core/src/main/java/com/acme/util/DateRangeFormatter.java:11
Formats a start/end pair as a human-readable range, e.g. "Mar 3 - 7, 2026".
- `format(LocalDate start, LocalDate end): String` — Formats both dates, collapsing the shared month and year.
- `<T extends LocalDate> formatRelative(T day, LocalDate today): String` — Formats relative to today: "today", "yesterday", or a short date.
- `getSplitToken(): String` — The separator, for callers that need to split the output again.
- `undocumented(int a, int... more): int` — (no summary)

### record DateRangeFormatter.Range — core/src/main/java/com/acme/util/DateRangeFormatter.java:61
`(LocalDate start, LocalDate end)`
A parsed range; start is never after the end.
- `days(): long` — Days in the range, counting both ends.
