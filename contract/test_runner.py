from pathlib import Path
from tempfile import TemporaryDirectory

from django.db import connections
from django.core.management.base import CommandError
from django.test.runner import DiscoverRunner, iter_test_cases


RELEASE_WALKTHROUGHS = {
    "handoff.tests.test_phase06_browser.DeliveryRecoveryBrowserTests."
    "test_saved_delivery_files_version_history_erasure_restart_and_restore",
    "handoff.tests.test_phase07_keyboard.KeyboardWalkthroughTests."
    "test_cedar_keyboard_from_failed_submission_to_two_accepted_versions",
}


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

    def build_suite(self, test_labels=None, **kwargs):
        suite = super().build_suite(test_labels, **kwargs)
        if not suite.countTestCases():
            raise CommandError("The selected test suite contains zero tests.")
        complete_suite = (
            tuple(test_labels or ()) == ("handoff.tests",)
            and self.pattern in (None, "test*.py")
            and not any((self.test_name_patterns, self.tags, self.exclude_tags))
        )
        if complete_suite:
            missing = RELEASE_WALKTHROUGHS.difference(test.id() for test in iter_test_cases(suite))
            if missing:
                raise CommandError("Missing required release walkthrough: " + ", ".join(sorted(missing)))
        return suite

    def suite_result(self, suite, result, **kwargs):
        return super().suite_result(suite, result, **kwargs) + len(result.skipped)
