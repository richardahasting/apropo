package com.acme.shapes;

/** Anything with an area. */
public interface Shape {
    /** Area in square units. */
    double area();

    /** True when this shape's area exceeds the other's. */
    default boolean largerThan(Shape other) {
        return area() > other.area();
    }

    private void secret() {}

    /** The common colors, with their CSS names. */
    enum Color {
        RED, GREEN;

        /** CSS color name, e.g. "red". */
        public String css() {
            return name().toLowerCase();
        }
    }
}
