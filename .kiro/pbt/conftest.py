"""Hypothesis profiles shared by the KINSHIP property suites in this directory.

Select a profile with ``HYPOTHESIS_PROFILE`` (``dev`` by default, ``ci`` in GitHub Actions).
"""

import os

from hypothesis import HealthCheck, settings

settings.register_profile("dev", max_examples=200, deadline=None)
settings.register_profile(
    "ci",
    max_examples=1000,
    deadline=None,
    derandomize=True,
    suppress_health_check=[HealthCheck.too_slow],
)
settings.load_profile(os.environ.get("HYPOTHESIS_PROFILE", "dev"))
