# Copyright (c) 2026 the Hercules contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Beat scheduler that runs only schedule rows whose task exists in this build.

The schedule table is shared with stock Plane. Rows for tasks Hercules removed
stay in the database untouched, so Plane finds them again after a switch back;
this scheduler skips them instead of sending messages no worker can run.
"""

import logging

from django_celery_beat.schedulers import DatabaseScheduler

logger = logging.getLogger("plane.worker")


class RegisteredTaskScheduler(DatabaseScheduler):
    _skipped = frozenset()

    def enabled_models_qs(self):
        queryset = super().enabled_models_qs()
        registered = list(self.app.tasks.keys())
        skipped = frozenset(queryset.exclude(task__in=registered).values_list("name", flat=True))
        for name in sorted(skipped - self._skipped):
            logger.info(
                "Skipping schedule %s: task not in Hercules; expected on a database shared with Plane, "
                "row left unchanged for Plane",
                name,
            )
        self._skipped = skipped
        return queryset.filter(task__in=registered)
