from io import StringIO
from unittest.mock import patch

from django.core.management import call_command
from django.core.management.base import CommandError

from moneymoney.investing_com import InvestingCom


def test_products_update_investing_com_portfolio_from_profile(self):
    """
    Test that the command uses Profile.investing_com_curl via InvestingCom.from_curl()
    and prints the downloaded CSV text to stdout.
    """
    sample_curl = (
        "'https://es.investing.com/portfolio/service/Export?portfolio_id=6701551&exptype=csv' "
        "-H 'Cookie: PHPSESSID=test'"
    )
    self.user_authorized_1.profile.investing_com_curl = sample_curl
    self.user_authorized_1.profile.save()

    fake_ic = InvestingCom(self.user_authorized_1.profile.zone)
    fake_ic.csv_text = '"Nombre","Símbolo","Mercado"\n"Repsol","REP","BME"\n'

    out = StringIO()
    with patch.object(InvestingCom, "from_curl", return_value=fake_ic) as mock_from_curl:
        call_command(
            "products_update_investing_com_portfolio",
            "--username",
            self.user_authorized_1.username,
            "--timeout",
            "15",
            stdout=out,
        )

    mock_from_curl.assert_called_once_with(
        self.user_authorized_1.profile.zone,
        sample_curl,
        timeout=15,
    )
    self.assertIn('"Repsol","REP","BME"', out.getvalue())

    # Also works without --username by selecting the first user with investing_com_curl
    out_default = StringIO()
    with patch.object(InvestingCom, "from_curl", return_value=fake_ic) as mock_from_curl_default:
        call_command("products_update_investing_com_portfolio", stdout=out_default)

    mock_from_curl_default.assert_called_once_with(
        self.user_authorized_1.profile.zone,
        sample_curl,
        timeout=30,
    )
    self.assertIn('"Repsol","REP","BME"', out_default.getvalue())


def test_products_update_investing_com_portfolio_curl_override(self):
    """
    Test that --curl overrides Profile.investing_com_curl and forwards the value to InvestingCom.from_curl().
    """
    override_curl = (
        "'https://es.investing.com/portfolio/service/Export?portfolio_id=123&exptype=csv' "
        "-H 'Cookie: PHPSESSID=override'"
    )
    fake_ic = InvestingCom("Europe/Madrid")
    fake_ic.csv_text = '"Nombre","Símbolo"\n"Apple","AAPL"\n'

    out = StringIO()
    with patch.object(InvestingCom, "from_curl", return_value=fake_ic) as mock_from_curl:
        call_command(
            "products_update_investing_com_portfolio",
            "--curl",
            override_curl,
            stdout=out,
        )

    mock_from_curl.assert_called_once_with("Europe/Madrid", override_curl, timeout=30)
    self.assertIn('"Apple","AAPL"', out.getvalue())


def test_products_update_investing_com_portfolio_errors(self):
    """
    Test that missing user/config and InvestingCom.from_curl ValueErrors raise CommandError.
    """
    # Non-existent username
    with self.assertRaises(CommandError):
        call_command("products_update_investing_com_portfolio", "--username", "does_not_exist")

    # No user has investing_com_curl configured
    self.user_authorized_1.profile.investing_com_curl = ""
    self.user_authorized_1.profile.save()
    self.user_authorized_2.profile.investing_com_curl = ""
    self.user_authorized_2.profile.save()
    self.user_catalog_manager.profile.investing_com_curl = ""
    self.user_catalog_manager.profile.save()
    with self.assertRaises(CommandError):
        call_command("products_update_investing_com_portfolio")

    # ValueError from InvestingCom.from_curl is surfaced as CommandError
    with patch.object(InvestingCom, "from_curl", side_effect=ValueError("invalid curl")):
        with self.assertRaises(CommandError) as ctx:
            call_command(
                "products_update_investing_com_portfolio",
                "--curl",
                "'https://es.investing.com/portfolio/service/Export'",
            )
    self.assertIn("invalid curl", str(ctx.exception))
