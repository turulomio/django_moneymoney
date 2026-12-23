from contextlib import contextmanager
from io import StringIO
from pathlib import Path
from unittest.mock import MagicMock, patch

from django.core.management import call_command
from django.core.management.base import CommandError

from moneymoney.management.commands.products_update_investing_com_portfolio import Command


def test_products_update_investing_com_portfolio_cli_args(self):
    """
    Test that the management command passes CLI credentials/options to fetch_portfolio_csv
    and writes the returned CSV content to stdout.
    """
    sample_csv = "Nombre,Símbolo,Último\nApple,AAPL,210.50\n"
    out = StringIO()

    with patch.object(Command, "fetch_portfolio_csv", return_value=sample_csv) as mock_fetch:
        call_command(
            "products_update_investing_com_portfolio",
            "--email",
            "user@example.com",
            "--password",
            "secret123",
            "--portfolio",
            "Mi Cartera Principal",
            "--headed",
            "--timeout",
            "15000",
            stdout=out,
        )

    mock_fetch.assert_called_once_with(
        email="user@example.com",
        password="secret123",
        portfolio_name="Mi Cartera Principal",
        headed=True,
        timeout=15000,
        user_data_dir=None,
        log_file=Command.DEFAULT_LOG_FILE,
    )
    self.assertIn("Apple,AAPL,210.50", out.getvalue())


def test_products_update_investing_com_portfolio_interactive_prompts(self):
    """
    Test that missing --email and --password trigger interactive input/getpass prompts.
    """
    sample_csv = "Nombre,Símbolo,Último\nTesla,TSLA,250.00\n"
    out = StringIO()

    with (
        patch("builtins.input", return_value="prompt@example.com") as mock_input,
        patch(
            "moneymoney.management.commands.products_update_investing_com_portfolio.getpass",
            return_value="prompt_secret",
        ) as mock_getpass,
        patch.object(Command, "fetch_portfolio_csv", return_value=sample_csv) as mock_fetch,
    ):
        call_command("products_update_investing_com_portfolio", stdout=out)

    mock_input.assert_called_once()
    mock_getpass.assert_called_once()
    mock_fetch.assert_called_once_with(
        email="prompt@example.com",
        password="prompt_secret",
        portfolio_name=None,
        headed=False,
        timeout=30000,
        user_data_dir=None,
        log_file=Command.DEFAULT_LOG_FILE,
    )
    self.assertIn("Tesla,TSLA,250.00", out.getvalue())


def test_products_update_investing_com_portfolio_empty_credentials_error(self):
    """
    Test that empty credentials raise a CommandError.
    """
    with (
        patch("builtins.input", return_value=""),
        patch(
            "moneymoney.management.commands.products_update_investing_com_portfolio.getpass",
            return_value="",
        ),
    ):
        with self.assertRaises(CommandError):
            call_command("products_update_investing_com_portfolio")


def test_products_update_investing_com_portfolio_playwright_flow(self):
    """
    Test the Playwright workflow: navigate to es.investing.com, accept cookies,
    authenticate, open 'Mi Cartera', download CSV, and return its text.
    """
    expected_csv = "Nombre,Símbolo,Último\nMicrosoft,MSFT,420.00\n"
    cmd = Command()
    cmd.stderr = StringIO()

    locators_by_selector = {}

    def make_locator(selector):
        loc = MagicMock()
        loc.first = loc
        locators_by_selector[selector] = loc
        return loc

    page = MagicMock()
    page.locator.side_effect = make_locator

    fake_download = MagicMock()
    fake_download.suggested_filename = "cartera.csv"

    def save_as(path_str):
        Path(path_str).write_text(expected_csv, encoding="utf-8")

    fake_download.save_as.side_effect = save_as

    @contextmanager
    def fake_expect_download(timeout=30000):
        info = MagicMock()
        info.value = fake_download
        yield info

    page.expect_download.side_effect = fake_expect_download

    context = MagicMock()
    context.new_page.return_value = page
    browser = MagicMock()
    browser.new_context.return_value = context

    playwright_instance = MagicMock()
    playwright_instance.chromium.launch.return_value = browser

    @contextmanager
    def fake_sync_playwright():
        yield playwright_instance

    with patch.object(cmd, "_get_sync_playwright", return_value=fake_sync_playwright):
        result = cmd.fetch_portfolio_csv(
            email="user@example.com",
            password="secret",
            portfolio_name="Acciones",
            headed=False,
            timeout=10000,
        )

    self.assertEqual(result, expected_csv)
    page.goto.assert_called_once_with(
        "https://es.investing.com/",
        wait_until="domcontentloaded",
        timeout=10000,
    )
    locators_by_selector["input[name='email']"].fill.assert_called_once_with("user@example.com")
    locators_by_selector["input[name='password']"].fill.assert_called_once_with("secret")
    locators_by_selector["a:has-text('Mi Cartera')"].click.assert_called_once()
    locators_by_selector['a:has-text("Acciones")'].click.assert_called_once()
    locators_by_selector["a.downloadDataBtn"].click.assert_called_once()
    context.close.assert_called_once()
    browser.close.assert_called_once()


def test_products_update_investing_com_portfolio_missing_browser_error(self):
    """
    Test that a missing Playwright Chromium executable produces a clear CommandError.
    """
    cmd = Command()
    cmd.stderr = StringIO()

    playwright_instance = MagicMock()
    playwright_instance.chromium.launch.side_effect = RuntimeError(
        "BrowserType.launch: Executable doesn't exist at /tmp/chrome"
    )

    @contextmanager
    def fake_sync_playwright():
        yield playwright_instance

    with patch.object(cmd, "_get_sync_playwright", return_value=fake_sync_playwright):
        with self.assertRaises(CommandError) as ctx:
            cmd.fetch_portfolio_csv(email="user@example.com", password="secret")

    self.assertIn("poetry run playwright install chromium", str(ctx.exception))


def test_products_update_investing_com_portfolio_login_label_iniciar_sesion(self):
    """
    Test that login trigger selectors match a button labeled 'iniciar sesion' (without accent)
    via aria-label or visible text.
    """
    self.assertTrue(any("iniciar sesion" in s for s in Command.LOGIN_TRIGGER_SELECTORS))
    self.assertIn("button:has-text('iniciar sesion')", Command.LOGIN_TRIGGER_SELECTORS)

    cmd = Command()
    cmd.stderr = StringIO()

    matched_loc = MagicMock()
    matched_loc.first = matched_loc

    def locator_side_effect(selector):
        if selector == "button:has-text('iniciar sesion')":
            return matched_loc
        missing = MagicMock()
        missing.first = missing
        missing.wait_for.side_effect = TimeoutError("not found")
        return missing

    page = MagicMock()
    page.locator.side_effect = locator_side_effect

    found = cmd._find_first_visible(page, Command.LOGIN_TRIGGER_SELECTORS, timeout=100)
    self.assertIs(found, matched_loc)


def test_products_update_investing_com_portfolio_stops_if_not_authenticated(self):
    """
    Test that the command raises CommandError and stops immediately (does not open portfolio)
    if the login button cannot be found and there is no authenticated session.
    """
    cmd = Command()
    cmd.stderr = StringIO()

    page = MagicMock()
    page.url = "https://es.investing.com/"
    page.title.return_value = "Just a moment..."

    missing = MagicMock()
    missing.first = missing
    missing.wait_for.side_effect = TimeoutError("not found")
    page.locator.return_value = missing

    context = MagicMock()
    context.new_page.return_value = page
    browser = MagicMock()
    browser.new_context.return_value = context

    playwright_instance = MagicMock()
    playwright_instance.chromium.launch.return_value = browser

    @contextmanager
    def fake_sync_playwright():
        yield playwright_instance

    with (
        patch.object(cmd, "_get_sync_playwright", return_value=fake_sync_playwright),
        patch.object(cmd, "_open_portfolio") as mock_open_portfolio,
    ):
        with self.assertRaises(CommandError) as ctx:
            cmd.fetch_portfolio_csv(email="user@example.com", password="secret")

    self.assertIn("No se pudo autenticar", str(ctx.exception))
    self.assertIn("Just a moment...", str(ctx.exception))
    mock_open_portfolio.assert_not_called()


def test_products_update_investing_com_portfolio_social_auth_email_button(self):
    """
    Test that _authenticate waits with the full timeout for the 'Inicie sesión con Email'
    ([data-test='social-auth-button-email']) button and clicks it before filling credentials.
    """
    expected_selector = "[data-test='social-auth-button-email'], button:has-text('Inicie sesión con Email')"
    self.assertEqual(Command.EMAIL_AUTH_METHOD_SELECTORS[0], expected_selector)

    cmd = Command()
    cmd.stderr = StringIO()

    locators = {}

    def locator_side_effect(selector):
        loc = MagicMock()
        loc.first = loc
        locators[selector] = loc
        return loc

    page = MagicMock()
    page.locator.side_effect = locator_side_effect

    cmd._authenticate(page, "user@example.com", "secret", timeout=30000)

    locators[expected_selector].wait_for.assert_called_once_with(state="visible", timeout=30000)
    locators[expected_selector].click.assert_called_once()
    locators["input[name='email']"].fill.assert_called_once_with("user@example.com")
    locators["input[name='password']"].fill.assert_called_once_with("secret")
    locators["[data-test='sign-in-submit-button']"].click.assert_called_once()


def test_products_update_investing_com_portfolio_writes_log_file_without_password(self):
    """
    Test that passing log_file writes detailed step logs and never logs the password.
    """
    from tempfile import TemporaryDirectory

    cmd = Command()
    cmd.stderr = StringIO()

    with TemporaryDirectory() as tmp_dir:
        log_path = Path(tmp_dir) / "run.log"
        locators = {}

        def locator_side_effect(selector):
            loc = MagicMock()
            loc.first = loc
            locators[selector] = loc
            return loc

        page = MagicMock()
        page.url = "https://es.investing.com/"
        page.title.return_value = "Investing.com"
        page.locator.side_effect = locator_side_effect

        cmd._redacted_secret = "SuperSecretPassword123!"
        cmd._init_log_file(str(log_path))
        cmd._authenticate(page, "user@example.com", "SuperSecretPassword123!", timeout=5000)
        cmd._log("Playwright error with value='SuperSecretPassword123!'")

        log_text = log_path.read_text(encoding="utf-8")
        self.assertIn("MATCH [login_submit]", log_text)
        self.assertIn("Login submit button clicked", log_text)
        self.assertIn("value='***'", log_text)
        self.assertNotIn("SuperSecretPassword123!", log_text)


def test_products_update_investing_com_portfolio_headed_manual_login(self):
    """
    Test that --headed mode skips credential prompts, pauses for manual login via input(),
    verifies the login button is gone, and continues to download the portfolio CSV.
    """
    expected_csv = "Nombre,Símbolo,Último\nApple,AAPL,215.00\n"
    out = StringIO()

    with patch("builtins.input", return_value="") as mock_input:
        with patch.object(Command, "fetch_portfolio_csv", return_value=expected_csv) as mock_fetch:
            call_command("products_update_investing_com_portfolio", "--headed", stdout=out)

    mock_input.assert_not_called()
    mock_fetch.assert_called_once_with(
        email=None,
        password=None,
        portfolio_name=None,
        headed=True,
        timeout=30000,
        user_data_dir=None,
        log_file=Command.DEFAULT_LOG_FILE,
    )
    self.assertIn("Apple,AAPL,215.00", out.getvalue())

    cmd = Command()
    cmd.stderr = StringIO()
    page = MagicMock()
    login_btn = MagicMock()
    login_btn.first = login_btn
    missing = MagicMock()
    missing.first = missing
    missing.wait_for.side_effect = TimeoutError("hidden")

    calls = {"count": 0}

    def locator_side_effect(selector):
        if selector == "button:has-text('Iniciar sesión')":
            calls["count"] += 1
            return login_btn if calls["count"] == 1 else missing
        return missing

    page.locator.side_effect = locator_side_effect

    with patch("builtins.input", return_value="") as mock_pause:
        cmd._authenticate_manually(page, timeout=5000, allow_existing_session=False)

    login_btn.click.assert_called_once()
    mock_pause.assert_called_once()


def test_products_update_investing_com_portfolio_headed_manual_login_aborts_if_logged_out(self):
    """
    Test that --headed manual login raises CommandError if the login button is still visible
    after the user presses Enter.
    """
    cmd = Command()
    cmd.stderr = StringIO()
    page = MagicMock()
    login_btn = MagicMock()
    login_btn.first = login_btn
    page.locator.return_value = login_btn

    with patch("builtins.input", return_value=""):
        with self.assertRaises(CommandError) as ctx:
            cmd._authenticate_manually(page, timeout=5000, allow_existing_session=False)

    self.assertIn("No se detectó una sesión autenticada", str(ctx.exception))
