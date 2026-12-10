# com.acme.shapes

2 symbols, 100% summarized.

### interface Shape — core/src/main/java/com/acme/shapes/Shape.java:4
Anything with an area.
- `area(): double` — Area in square units.
- `largerThan(Shape other): boolean` — True when this shape's area exceeds the other's.

### enum Shape.Color — core/src/main/java/com/acme/shapes/Shape.java:16
The common colors, with their CSS names.
- `css(): String` — CSS color name, e.g. "red".
