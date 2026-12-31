from django.contrib.auth.models import User
from django.core.management.base import BaseCommand

from app.security import get_setup_code


class Command(BaseCommand):
    help = "Show the code needed to create the first administrator from the browser"
    requires_system_checks = []

    def handle(self, **options):
        if User.objects.filter(is_superuser=True).exists():
            self.stdout.write("An administrator already exists, no setup code is needed.")
        else:
            self.stdout.write("Setup code: {}".format(get_setup_code()))
