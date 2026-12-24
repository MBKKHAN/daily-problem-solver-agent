"""
Production SQL Migration Linter & Safety Gate
Catches dangerous schema changes in CI/CD pipelines before deployment.
"""

import argparse
import glob
import os
import re
import sys


RULES = [
    {
        "id": "SQL001",
        "name": "Unsafe ADD COLUMN with DEFAULT",
        "severity": "ERROR",
        "pattern": r"ALTER\s+TABLE\s+[^;]+\s+ADD\s+COLUMN\s+[^;]+\s+DEFAULT\s+[^;]+;",
        "message": "Adding a column with a DEFAULT value rewrites the entire table in older PostgreSQL/MySQL versions, causing long locks. Add column nullable, backfill in batches, then add default."
    },
    {
        "id": "SQL002",
        "name": "Destructive DROP TABLE",
        "severity": "WARNING",
        "pattern": r"DROP\s+TABLE\s+(?!IF\s+EXISTS\s+)[^;]+;",
        "message": "Dropping a table without 'IF EXISTS' can cause immediate deployment failures if run out of order."
    },
    {
        "id": "SQL003",
        "name": "Unindexed Foreign Key Reference",
        "severity": "WARNING",
        "pattern": r"REFERENCES\s+\w+\s*\(\w+\)",
        "message": "Foreign key columns should always have a corresponding index to avoid slow cascading deletes and foreign key checks."
    },
    {
        "id": "SQL004",
        "name": "Table Rename in Production",
        "severity": "ERROR",
        "pattern": r"ALTER\s+TABLE\s+[^;]+\s+RENAME\s+TO\s+[^;]+;",
        "message": "Renaming tables breaks active application traffic instantly. Use dual-writes and view abstractions instead."
    }
]


def lint_sql_content(filename: str, content: str) -> list:
    violations = []
    # Normalize whitespace for multi-line regex matching
    normalized = re.sub(r'\s+', ' ', content)
    
    # Track line numbers roughly by searching statements
    for rule in RULES:
        for match in re.finditer(rule["pattern"], normalized, re.IGNORECASE):
            violations.append({
                "file": filename,
                "rule_id": rule["id"],
                "severity": rule["severity"],
                "message": rule["message"],
                "snippet": match.group(0)[:80]
            })
    return violations


def run_linter(path: str, strict: bool) -> int:
    files = []
    if os.path.isfile(path):
        files = [path]
    elif os.path.isdir(path):
        files = glob.glob(os.path.join(path, "**/*.sql"), recursive=True)
    else:
        print(f"Error: Path '{path}' not found.", file=sys.stderr)
        return 2

    if not files:
        print(f"No SQL files found at {path}.")
        return 0

    all_violations = []
    for filepath in files:
        try:
            with open(filepath, "r", encoding="utf-8") as f:
                content = f.read()
            violations = lint_sql_content(filepath, content)
            all_violations.extend(violations)
        except Exception as e:
            print(f"Error reading {filepath}: {e}", file=sys.stderr)
            return 2

    if not all_violations:
        print(f"SUCCESS: Checked {len(files)} SQL file(s). No safety violations found.")
        return 0

    print(f"LINT FAILED: Found {len(all_violations)} potential database safety issue(s):\n")
    has_errors = False
    for v in all_violations:
        print(f"[{v['severity']}] {v['rule_id']} in {v['file']}")
        print(f"  Reason: {v['message']}")
        print(f"  Snippet: {v['snippet']}...")
        print("-" * 40)
        if v['severity'] == 'ERROR':
            has_errors = True

    if strict or has_errors:
        return 1
    return 0


def main():
    parser = argparse.ArgumentParser(description="Lint SQL migration files for dangerous production anti-patterns.")
    parser.add_argument("path", help="Path to a SQL file or directory containing migrations")
    parser.add_argument("--strict", action="store_true", help="Treat all warnings as errors (exit code 1)")
    
    args = parser.parse_args()
    sys.exit(run_linter(args.path, args.strict))


if __name__ == "__main__":
    main()
