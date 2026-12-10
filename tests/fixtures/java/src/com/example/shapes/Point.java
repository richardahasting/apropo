package com.example.shapes;

/**
 * An immutable 2-D point.
 * @param x horizontal
 * @param y vertical
 */
public record Point(double x, double y) implements Shape {
    /** Points have no area. */
    @Override
    public double area() { return 0; }
}
