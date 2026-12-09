"""Run one unittest suite in GitHub Actions: the usual output, and each failure as an annotation.

Usage: unittest_annotate.py START_DIR PATTERN. Annotations of a public repository can be read
without signing in (check-runs API); the job log cannot."""
import sys
import unittest


def escape(text, property_value=False):
    """Encode text for a workflow command: its data, or with property_value a property such as title."""
    text = text.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
    return text.replace(":", "%3A").replace(",", "%2C") if property_value else text


def main(start_dir, pattern):
    suite = unittest.defaultTestLoader.discover(start_dir, pattern)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    for test, trace in result.errors + result.failures:
        print(f"::error title={escape(test.id(), property_value=True)}::{escape(trace)}", flush=True)
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
