from django.contrib.auth.models import User
from django.core.management.base import BaseCommand
from pydicts import lod
from moneymoney.investing_com import InvestingCom


class Command(BaseCommand):
    help = "Returns a list of products don't found in products autoupdate"

    def handle(self, *args, **options):
        user = User.objects.all()[0]
        ic = InvestingCom.from_curl(user.profile.zone, user.profile.investing_com_curl)

        lol_csv = ic.lol
        r = ic.get()
        r = lod.lod_filter_dictionaries(r, lambda d, index: "Product wasn't found" in d["log"])
        for d in r:
            got_ = []
            for csv_ in lol_csv:
                if csv_[1] in d["code"]:
                    got_.append(csv_)
            d["csv"] = got_
        lod.lod_print(r)
