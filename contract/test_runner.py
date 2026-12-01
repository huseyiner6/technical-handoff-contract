from pathlib import Path
from tempfile import TemporaryDirectory

from django.db import connections
from django.core.management.base import CommandError
from django.test.runner import DiscoverRunner


class RequiredTestsRunner(DiscoverRunner):
    def run_tests(self, test_labels, **kwargs):
        # File-backed SQLite exercises the same writer locking as the running app.
        config = connections["default"].settings_dict["TEST"]
        if config.get("NAME"):
            return super().run_tests(test_labels, **kwargs)
        with TemporaryDirectory(prefix="handoff-tests-") as directory:
            config["NAME"] = str(Path(directory) / "test.sqlite3")
            try:
                return super().run_tests(test_labels, **kwargs)
            finally:
                config["NAME"] = None

    def build_suite(self, *args, **kwargs):
        suite = super().build_suite(*args, **kwargs)
        if not suite.countTestCases():
            raise CommandError("The selected test suite contains zero tests.")
        return suite

    def suite_result(self, suite, result, **kwargs):
        return super().suite_result(suite, result, **kwargs) + len(result.skipped)
