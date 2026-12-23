from django.contrib.auth.models import User
from django.core.management.base import BaseCommand, CommandError
from pydicts import lod
from moneymoney.investing_com import InvestingCom


class Command(BaseCommand):
    """Print products from Investing.com portfolio CSV that are not found in the catalog."""

    help = "Returns a list of products don't found in products autoupdate"

    def handle(self, *args, **options):
        user = (
            User.objects.select_related("profile")
            .exclude(profile__investing_com_curl__isnull=True)
            .exclude(profile__investing_com_curl="")
            .first()
        )
        if user is None:
            raise CommandError("No user has Profile.investing_com_curl configured.")

        try:
            ic = InvestingCom.from_curl(user.profile.zone, user.profile.investing_com_curl)
        except ValueError as exc:
            raise CommandError(str(exc)) from exc

        lol_csv = ic.lol
        r = ic.get()
        r = lod.lod_filter_dictionaries(r, lambda d, index: "Product wasn't found" in d["log"])
        for d in r:
            d["csv"] = [csv_ for csv_ in lol_csv if csv_[1] in d["code"]]
        lod.lod_print(r)
