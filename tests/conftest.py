"""Test settings shared by every test file."""
import os

from hypothesis import settings

# Hypothesis properties (.claude/rules/tdd.md). CI sets CI=true, and there the "ci" profile is derandomized: every
# push tries the same examples, so a red build is reproducible. Locally the default profile explores, and keeps what
# it finds in .hypothesis/ (not committed). A counterexample it finds becomes an @example on the property before
# the fix.
settings.register_profile("ci", derandomize=True)
settings.load_profile("ci" if os.environ.get("CI") else "default")
