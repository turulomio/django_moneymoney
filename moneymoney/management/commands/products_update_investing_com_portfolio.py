from django.contrib.auth.models import User
from django.core.management.base import BaseCommand, CommandError

from moneymoney.investing_com import InvestingCom


class Command(BaseCommand):
    """
    Django management command that downloads the Investing.com portfolio CSV using
    `InvestingCom.from_curl()` and prints its contents to stdout without modifying
    the database.
    """

    help = (
        "Downloads the Investing.com portfolio CSV using InvestingCom.from_curl() "
        "(from a user's Profile.investing_com_curl or --curl) and prints its content."
    )

    def add_arguments(self, parser):
        """Register CLI arguments for user selection, cURL override, and timeout."""
        parser.add_argument(
            "--username",
            type=str,
            default=None,
            help=(
                "Django username whose Profile.investing_com_curl will be used "
                "(defaults to the first user with investing_com_curl configured)."
            ),
        )
        parser.add_argument(
            "--curl",
            type=str,
            default=None,
            help="Optional cURL parameters string to use instead of Profile.investing_com_curl.",
        )
        parser.add_argument(
            "--timeout",
            type=int,
            default=30,
            help="curl timeout in seconds (default: 30).",
        )

    def _resolve_curl_and_zone(self, options):
        """Return (zone, curl_command) from --curl or the selected user's Profile."""
        if options.get("curl"):
            return "Europe/Madrid", options["curl"]

        username = options.get("username")
        if username:
            user = User.objects.select_related("profile").filter(username=username).first()
            if user is None:
                raise CommandError(f"User '{username}' does not exist.")
        else:
            user = (
                User.objects.select_related("profile")
                .exclude(profile__investing_com_curl__isnull=True)
                .exclude(profile__investing_com_curl="")
                .first()
            )
            if user is None:
                raise CommandError(
                    "No user has Profile.investing_com_curl configured. "
                    "Configure it in /profile/ or pass --curl."
                )

        if not user.profile.investing_com_curl:
            raise CommandError(f"User '{user.username}' has no Profile.investing_com_curl configured.")

        return user.profile.zone, user.profile.investing_com_curl

    def handle(self, *args, **options):
        """Download the portfolio CSV via InvestingCom.from_curl() and print it to stdout."""
        zone, curl_command = self._resolve_curl_and_zone(options)
        try:
            ic = InvestingCom.from_curl(zone, curl_command, timeout=options.get("timeout", 30))
        except ValueError as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(ic.csv_text)
