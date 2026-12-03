"""Request-time bootstrap for stateless platforms such as Vercel.

Vercel has no container entrypoint where ``start.sh`` can run. Each fresh
function instance therefore performs migrations and loads the demo fixture on
its first request. The work is guarded by a process-level flag (so it happens
once per instance) and the seed command itself takes a PostgreSQL advisory lock
(so concurrent instances do not race).
"""

import logging
import threading

from django.core.management import call_command

logger = logging.getLogger(__name__)

_lock = threading.Lock()
_attempted = False


class DemoSeedMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        global _attempted

        if not _attempted and not request.path.startswith("/static/"):
            with _lock:
                if not _attempted:
                    try:
                        call_command("migrate", interactive=False, verbosity=0)
                        call_command("seed_demo_data", verbosity=0)
                    except Exception:
                        # Do not turn a missing database into an infinite
                        # request-time crash loop; Django views will show the
                        # real error if the database is still unusable.
                        logger.exception("Demo bootstrap failed")
                    finally:
                        _attempted = True

        return self.get_response(request)
