/*
 * License header: a plain block comment, not Javadoc.
 */
package com.example.shapes;

import java.util.List;

/**
 * Factory and helpers for {@link Shape} instances. Second sentence.
 *
 * @author nobody
 */
@SuppressWarnings("unused")
public final class Shapes {

    /** Creates an empty registry. */
    public Shapes() {}

    Shapes(int packagePrivate) {}

    public Shapes(String undocumentedConstructorIsTrimmed) {}

    public int getSize() { return 0; }

    public boolean isEmpty() { return true; }

    public void setSize(int size) {}

    /** A documented getter is kept. */
    public String getName() { return ""; }

    public Shape getAt(int index) { return null; }

    /**
     * Scales every shape by a factor, e.g. 2.0 doubles them.
     * @param shapes the input
     * @param factor the scale
     * @return the scaled copies
     */
    @Deprecated
    public static <T extends Shape> List<T> scaleAll(final List<T> shapes,
                                                     double factor) throws IllegalStateException {
        return shapes;
    }

    /** Joins names with a separator. */
    public String join(String sep, @Nullable String... names) { return ""; }

    // A line comment is not documentation.
    public int count() { return 0; }

    /** Protected helper for subclasses: included. */
    protected void helper() {}

    /** Package-private: excluded. */
    void internal() {}

    /** Private: excluded. */
    private void hidden() {}

    /** A public nested builder. */
    public static class Builder {
        /** Builds the registry. */
        public Shapes build() { return null; }
    }

    /** A private nested type: excluded with everything in it. */
    private static class Secret {
        public void leak() {}
    }
}

/** Not public: a package-private top-level type is excluded. */
class PackagePrivateHelper {
    public void notCataloged() {}
}
