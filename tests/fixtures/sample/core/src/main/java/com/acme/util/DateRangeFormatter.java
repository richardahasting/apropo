package com.acme.util;

import java.time.LocalDate;

/**
 * Formats a start/end pair as a human-readable range, e.g. "Mar 3 - 7, 2026".
 *
 * <p>Shared months and years are collapsed.</p>
 */
@Deprecated(forRemoval = false)
public final class DateRangeFormatter {

    private final String separator;

    /** Creates a formatter using the given separator. */
    public DateRangeFormatter(String separator) {
        this.separator = separator;
    }

    /**
     * Formats both dates, collapsing the shared month and year.
     *
     * @param start first day, inclusive
     * @param end last day, inclusive
     * @return the range text
     */
    public String format(@Deprecated LocalDate start, final LocalDate end) {
        return start + separator + end;
    }

    // Plain comments between the Javadoc and the method are fine.
    /** Formats relative to {@code today}: "today", "yesterday", or a short date. */
    // TODO: localize
    public static <T extends LocalDate> String formatRelative(T day, LocalDate today) {
        return day.toString();
    }

    public String getSeparator() {
        return separator;
    }

    /** The separator, for callers that need to split the output again. */
    public String getSplitToken() {
        return separator;
    }

    @Override
    public String toString() {
        return "DateRangeFormatter";
    }

    private String helper() {
        return "";
    }

    public int undocumented(int a, int... more) {
        return a;
    }

    /** A parsed range; {@link #start} is never after {@link #end the end}. */
    public record Range(@Deprecated LocalDate start, LocalDate end) {
        /** Days in the range, counting both ends. */
        public long days() {
            return end.toEpochDay() - start.toEpochDay() + 1;
        }
    }

    private static class Hidden {
        public void notListed() {}
    }
}
