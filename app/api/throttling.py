from rest_framework.throttling import AnonRateThrottle

from app.security import get_client_ip
from webodm import settings


class AnonJobsThrottle(AnonRateThrottle):
    """
    Limits how many processing jobs (exports, contours, etc.) a visitor
    that is not logged in can start on public tasks
    """
    scope = 'anon_jobs'

    def get_rate(self):
        return settings.ANONYMOUS_JOBS_RATE

    def get_ident(self, request):
        return get_client_ip(request)
