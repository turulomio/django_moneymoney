from subprocess import TimeoutExpired
from unittest.mock import MagicMock, patch
from rest_framework import status
from moneymoney import investing_com, models
from moneymoney.reusing import tests_helpers
from django.contrib.auth.models import User


def test_Profile(self):
    """
        Test created users has its profile automatically generated,
        and also tests GET and PUT operations on the profile including investing_com_curl.
    """

    # Test automatic profile generation
    a = User()
    a.username = "me"
    a.save()
    self.assertNotEqual(a, None)
    self.assertNotEqual(a.profile, None) # Ensure 'a' also has a profile

    self.assertNotEqual(self.user_authorized_1.profile, None)
    self.assertNotEqual(self.user_authorized_2.profile, None)
    self.assertNotEqual(self.user_catalog_manager.profile, None)

    # Test adding favorites
    p = models.Products.objects.get(pk=79329)
    self.user_authorized_1.profile.favorites.add(p)
    self.user_authorized_1.profile.save()
    self.assertEqual(self.user_authorized_1.profile.favorites.count(), 1)

    # Test PUT request to update profile including investing_com_curl
    current_profile_data = tests_helpers.client_get(self, self.client_authorized_1, "/profile/", status.HTTP_200_OK)
    self.assertIn("investing_com_curl", current_profile_data)
    self.assertNotIn("investing_com_url", current_profile_data)
    self.assertNotIn("investing_com_cookie", current_profile_data)
    self.assertNotIn("investing_com_referer", current_profile_data)

    new_annual_gains_target = 15.5
    sample_curl = (
        "curl 'https://es.investing.com/portfolio/service/Export?portfolio_id=6701551&exptype=csv' "
        "-H 'Referer: https://es.investing.com/portfolio/' "
        "-H 'Cookie: PHPSESSID=test'"
    )
    current_profile_data["annual_gains_target"] = new_annual_gains_target
    current_profile_data["investing_com_curl"] = sample_curl

    updated_profile = tests_helpers.client_put(self, self.client_authorized_1, "/profile/", current_profile_data, status.HTTP_200_OK)
    self.assertEqual(updated_profile["annual_gains_target"], new_annual_gains_target)
    self.assertEqual(updated_profile["investing_com_curl"], sample_curl)

    # Partial PUT should preserve other fields
    partial_updated = tests_helpers.client_put(
        self,
        self.client_authorized_1,
        "/profile/",
        {"investing_com_curl": "https://es.investing.com/portfolio/service/Export?portfolio_id=1&exptype=csv"},
        status.HTTP_200_OK,
    )
    self.assertEqual(partial_updated["annual_gains_target"], new_annual_gains_target)
    self.assertEqual(
        partial_updated["investing_com_curl"],
        "https://es.investing.com/portfolio/service/Export?portfolio_id=1&exptype=csv",
    )


def test_investing_com_parse_and_from_curl(self):
    """
    Test safe parsing of Firefox Copy-as-cURL commands and CSV downloading via InvestingCom.from_curl.
    """
    curl_cmd = (
        "curl 'https://es.investing.com/portfolio/service/Export?portfolio_id=6701551&exptype=csv' \\\n"
        "  --compressed \\\n"
        "  -H 'User-Agent: Mozilla/5.0' \\\n"
        "  -H 'Accept-Encoding: gzip, deflate, br, zstd' \\\n"
        "  -H 'Referer: https://es.investing.com/portfolio/' \\\n"
        "  -b 'PHPSESSID=abc; cf_clearance=xyz'"
    )
    url, headers = investing_com.InvestingCom.parse_curl_command(curl_cmd)
    self.assertEqual(url, "https://es.investing.com/portfolio/service/Export?portfolio_id=6701551&exptype=csv")
    self.assertIn("User-Agent: Mozilla/5.0", headers)
    self.assertIn("Referer: https://es.investing.com/portfolio/", headers)
    self.assertIn("Cookie: PHPSESSID=abc; cf_clearance=xyz", headers)

    # Also works without leading 'curl'
    url2, headers2 = investing_com.InvestingCom.parse_curl_command(
        "'https://es.investing.com/portfolio/service/Export?portfolio_id=1&exptype=csv' -H 'Cookie: a=1'"
    )
    self.assertEqual(url2, "https://es.investing.com/portfolio/service/Export?portfolio_id=1&exptype=csv")
    self.assertEqual(headers2, ["Cookie: a=1"])

    # Invalid/empty/unsafe commands raise ValueError
    with self.assertRaises(ValueError):
        investing_com.InvestingCom.parse_curl_command("")
    with self.assertRaises(ValueError):
        investing_com.InvestingCom.parse_curl_command("-H 'Cookie: a=1'")
    # SSRF / non-investing.com / non-HTTPS / userinfo / non-443 port rejected
    with self.assertRaises(ValueError):
        investing_com.InvestingCom.parse_curl_command("'http://127.0.0.1:8000/admin' -H 'Cookie: a=1'")
    with self.assertRaises(ValueError):
        investing_com.InvestingCom.parse_curl_command("'https://evil.example.com/export' -H 'Cookie: a=1'")
    with self.assertRaises(ValueError):
        investing_com.InvestingCom.parse_curl_command("'https://user@es.investing.com/export' -H 'Cookie: a=1'")
    with self.assertRaises(ValueError):
        investing_com.InvestingCom.parse_curl_command("'https://es.investing.com:8443/export' -H 'Cookie: a=1'")
    # curl -H @file local file read rejected
    with self.assertRaises(ValueError):
        investing_com.InvestingCom.parse_curl_command(
            "'https://es.investing.com/portfolio/service/Export' -H '@/etc/passwd'"
        )
    # CRLF header injection rejected
    with self.assertRaises(ValueError):
        investing_com.InvestingCom.parse_curl_command(
            "'https://es.investing.com/portfolio/service/Export' -H 'X-Test: a\r\nEvil: b'"
        )

    # Test from_curl with mocked CSV response
    fake_csv = '"Nombre","Símbolo","Mercado"\n"Repsol","REP","BME"\n'.encode("utf-8")
    mock_res = MagicMock(returncode=0, stdout=fake_csv, stderr=b"")
    with patch("moneymoney.investing_com.run", return_value=mock_res) as mock_run:
        ic = investing_com.InvestingCom.from_curl("Europe/Madrid", curl_cmd)
    mock_run.assert_called_once()
    called_cmd = mock_run.call_args.args[0]
    self.assertEqual(called_cmd[0], "curl")
    self.assertIn("--globoff", called_cmd)
    self.assertIn("--max-filesize", called_cmd)
    self.assertNotIn("-L", called_cmd)
    self.assertNotIn("--compressed", called_cmd)
    self.assertFalse(any("accept-encoding" in arg.lower() for arg in called_cmd))
    self.assertEqual(called_cmd[-1], url)
    self.assertEqual(ic.lol, [["Repsol", "REP", "BME"]])

    # Test from_curl rejects HTML response
    mock_html = MagicMock(returncode=0, stdout=b"<!DOCTYPE html><html></html>", stderr=b"")
    with patch("moneymoney.investing_com.run", return_value=mock_html):
        with self.assertRaises(ValueError):
            investing_com.InvestingCom.from_curl("Europe/Madrid", curl_cmd)

    # Test from_curl converts subprocess TimeoutExpired into a clean ValueError without leaking headers
    with patch("moneymoney.investing_com.run", side_effect=TimeoutExpired(cmd=["curl", "-H", "Cookie: secret"], timeout=35)):
        with self.assertRaises(ValueError) as ctx:
            investing_com.InvestingCom.from_curl("Europe/Madrid", curl_cmd)
        self.assertNotIn("secret", str(ctx.exception))

    # Test ProductsUpdate auto=true returns 400 when profile has no investing_com_curl
    self.user_authorized_1.profile.investing_com_curl = ""
    self.user_authorized_1.profile.save()
    empty_res = tests_helpers.client_post(
        self,
        self.client_authorized_1,
        "/products/update/",
        {"auto": True},
        status.HTTP_400_BAD_REQUEST,
    )
    self.assertEqual(empty_res["status"], "Profile investing_com_curl is not configured.")

    # Test ProductsUpdate auto=true does not expose raw exception details on failure
    self.user_authorized_1.profile.investing_com_curl = curl_cmd
    self.user_authorized_1.profile.save()
    with patch.object(investing_com.InvestingCom, "from_curl", side_effect=ValueError("internal stderr secret")):
        err_res = tests_helpers.client_post(
            self,
            self.client_authorized_1,
            "/products/update/",
            {"auto": True},
            status.HTTP_400_BAD_REQUEST,
        )
    self.assertNotIn("internal stderr secret", err_res["status"])
    self.assertEqual(
        err_res["status"],
        "Invalid Profile investing_com_curl or failed to download CSV from Investing.com.",
    )

    # Test ProductsUpdate auto=true end-to-end with a valid 39-column Investing.com CSV
    self.user_authorized_1.profile.investing_com_curl = curl_cmd
    self.user_authorized_1.profile.save()
    csv_39_cols = (
        '"Nombre","Símbolo","Mercado","Último","Compra","Venta","Horario ampliado","Horario ampliado (%)",'
        '"Apertura","Anterior","Máximo","Mínimo","Var.","% var.","Vol.","Fecha próx. resultados","Fecha/Hora",'
        '"Cap. mercado","Ingresos","Vol. promedio (3m)","BPA","PER","Beta","Dividendo","Rendimiento",'
        '"5 minutos","15 minutos","30 minutos","1 hora","5 horas","Diario","Semanal","Mensual",'
        '"Diario","Semanal","Mensual","Anual","1 año","3 años"\n'
        '"Renta 4 Renta Fija 6 Meses FI","0P0000KY8J","BME","12,851","-","-","--","--",'
        '"12,851","12,848","12,851","12,851","+0,003","+0,02%","-","--","21/12",'
        '"-","","-","-","-","-","-","-","","","","","","Compra fuerte","Compra fuerte","Compra fuerte",'
        '"0,02%","0,04%","0,21%","2,19%","2,18%","8,74%"\n'
    ).encode("utf-8")
    mock_39 = MagicMock(returncode=0, stdout=csv_39_cols, stderr=b"")
    with patch("moneymoney.investing_com.run", return_value=mock_39):
        res = tests_helpers.client_post(
            self,
            self.client_authorized_1,
            "/products/update/",
            {"auto": True},
            status.HTTP_200_OK,
        )
    self.assertIsInstance(res, list)
    self.assertEqual(len(res), 1)
    self.assertEqual(res[0]["code"], "0P0000KY8J#BME")
    self.assertIsNotNone(res[0]["product"])
