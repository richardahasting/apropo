"""Language extractors. Each maps source bytes to a FileResult."""

from __future__ import annotations

from . import java, typescript

EXTRACTORS = {
    "java": java.extract,
    "typescript": typescript.extract,
}

EXTENSIONS = {
    "java": (".java",),
    "typescript": (".ts", ".tsx", ".mts", ".cts"),
}

# Excluded for every source of a language unless the config overrides them.
DEFAULT_EXCLUDES = {
    "java": [],
    "typescript": [
        "**/node_modules/**", "**/dist/**", "**/build/**", "**/*.d.ts",
        "**/*.test.ts", "**/*.test.tsx", "**/*.spec.ts", "**/*.spec.tsx",
        "**/__tests__/**", "**/__generated__/**", "**/test/**", "**/tests/**",
    ],
}
