from django.core.management.base import CommandError
from django.test.runner import DiscoverRunner


class RequiredTestsRunner(DiscoverRunner):
    def build_suite(self, *args, **kwargs):
        suite = super().build_suite(*args, **kwargs)
        if not suite.countTestCases():
            raise CommandError("The selected test suite contains zero tests.")
        return suite

    def suite_result(self, suite, result, **kwargs):
        return super().suite_result(suite, result, **kwargs) + len(result.skipped)
