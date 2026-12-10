package com.example.shapes;

/** Marks a shape as cacheable. */
public @interface Marker {
    String value() default "";
}
