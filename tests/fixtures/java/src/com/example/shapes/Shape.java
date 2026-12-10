package com.example.shapes;

/** Anything with an area. */
public interface Shape {
    /** Returns the area in square units. */
    double area();

    /** Default description. */
    default String describe() { return "shape"; }

    /** Private interface helpers are excluded. */
    private void secret() {}

    /** A constant-free nested enum, implicitly public. */
    enum Unit { CM, INCH }

    /** A generic holder. */
    class Box<T extends Shape> {
        public T get() { return null; }
    }
}
