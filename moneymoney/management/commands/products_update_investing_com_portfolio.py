from getpass import getpass
from json import dumps as json_dumps
from pathlib import Path
from tempfile import TemporaryDirectory

from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    """
    Django management command that connects to https://es.investing.com/ using Playwright,
    authenticates with the provided credentials, navigates to "Mi Cartera", downloads the
    portfolio CSV file, and prints its contents to stdout without modifying the database.
    """

    help = (
        "Connects to https://es.investing.com/, authenticates, navigates to "
        "'Mi Cartera', downloads the portfolio CSV, and prints its content."
    )

    BASE_URL = "https://es.investing.com/"

    COOKIE_ACCEPT_SELECTORS = (
        "#onetrust-accept-btn-handler",
        "button:has-text('Acepto')",
        "button:has-text('Aceptar todo')",
        "button:has-text('Aceptar')",
    )

    LOGIN_TRIGGER_SELECTORS = (
        "button[aria-label*='iniciar sesion' i], a[aria-label*='iniciar sesion' i], [aria-label*='iniciar sesion' i]",
        "button[aria-label*='iniciar sesión' i], a[aria-label*='iniciar sesión' i], [aria-label*='iniciar sesión' i]",
        "button[title*='iniciar sesion' i], a[title*='iniciar sesion' i], button[title*='iniciar sesión' i], a[title*='iniciar sesión' i]",
        "button:has-text('iniciar sesion')",
        "a:has-text('iniciar sesion')",
        "[role='button']:has-text('iniciar sesion')",
        "button:has-text('Iniciar sesión')",
        "a:has-text('Iniciar sesión')",
        "[data-test='login-btn']",
        "a:has-text('Acceder')",
    )

    AUTHENTICATED_USER_SELECTORS = (
        "[data-test='user-menu']",
        "[data-test='user-avatar']",
        "button[aria-label*='perfil' i]",
        "a[href*='/members/']",
        "a[href*='logout']",
    )

    EMAIL_AUTH_METHOD_SELECTORS = (
        "[data-test='social-auth-button-email'], button:has-text('Inicie sesión con Email')",
        "button:has-text('Iniciar sesión con correo electrónico')",
        "button:has-text('Continuar con correo electrónico')",
        "button:has-text('Sign in with Email')",
        "[data-test='login-with-email']",
    )

    EMAIL_INPUT_SELECTORS = (
        "input[name='email']",
        "input[type='email']",
        "#loginFormUser_email",
    )

    PASSWORD_INPUT_SELECTORS = (
        "input[name='password']",
        "input[type='password']",
        "#loginForm_password",
    )

    LOGIN_SUBMIT_SELECTORS = (
        "[data-test='sign-in-submit-button']",
        "button[type='submit']:has-text('Iniciar sesión')",
        "button[type='submit']:has-text('iniciar sesion')",
        "form button[type='submit']",
        "button[aria-label*='iniciar sesion' i]",
        "button[aria-label*='iniciar sesión' i]",
        "button[type='submit']",
        "a.orange:has-text('iniciar sesion')",
        "a.orange:has-text('Iniciar sesión')",
    )

    PORTFOLIO_LINK_SELECTORS = (
        "a:has-text('Mi Cartera')",
        "a:has-text('Mi cartera')",
        "[data-test='portfolio-link']",
        "a[href*='/portfolio']",
    )

    DOWNLOAD_BUTTON_SELECTORS = (
        "a.downloadDataBtn",
        "[data-test*='download']",
        "[data-test*='export']",
        "button[title*='Descargar']",
        "a[title*='Descargar']",
        "button[aria-label*='Descargar']",
        "a[aria-label*='Descargar']",
        "button:has-text('Descargar')",
        "a:has-text('Descargar')",
        "a[href*='download']",
    )

    CSV_MENU_OPTION_SELECTORS = (
        "button:has-text('CSV')",
        "a:has-text('CSV')",
        "li:has-text('CSV')",
    )

    def add_arguments(self, parser):
        """Register CLI arguments for credentials, browser mode, and portfolio selection."""
        parser.add_argument(
            "--email",
            type=str,
            default=None,
            help="Email account for https://es.investing.com/ (prompted if omitted).",
        )
        parser.add_argument(
            "--password",
            type=str,
            default=None,
            help="Password for https://es.investing.com/ (prompted securely if omitted).",
        )
        parser.add_argument(
            "--portfolio",
            type=str,
            default=None,
            help="Optional portfolio name to select inside 'Mi Cartera'.",
        )
        parser.add_argument(
            "--headed",
            action="store_true",
            default=False,
            help="Run Chromium with a visible browser window (useful for manual verification).",
        )
        parser.add_argument(
            "--timeout",
            type=int,
            default=30000,
            help="Playwright operation timeout in milliseconds (default: 30000).",
        )
        parser.add_argument(
            "--user-data-dir",
            type=str,
            default=None,
            help="Optional path to a persistent Chromium profile directory to reuse sessions.",
        )

    def _get_credentials(self, options):
        """Return (email, password) from CLI options or interactive prompts."""
        email = options.get("email")
        if not email:
            email = input("Email de Investing.com: ").strip()

        password = options.get("password")
        if not password:
            password = getpass("Contraseña de Investing.com: ")

        if not email or not password:
            raise CommandError("Se requieren --email y --password para autenticarse en Investing.com.")

        return email, password

    def _find_first_visible(self, page, selectors, timeout=3000):
        """Return the first visible locator matching any selector in `selectors`, or None."""
        for selector in selectors:
            locator = page.locator(selector).first
            try:
                locator.wait_for(state="visible", timeout=timeout)
                return locator
            except Exception:
                continue
        return None

    def _dismiss_cookies(self, page):
        """Accept cookie consent banner if displayed."""
        cookie_btn = self._find_first_visible(page, self.COOKIE_ACCEPT_SELECTORS, timeout=3000)
        if cookie_btn is not None:
            cookie_btn.click()

    def _authenticate(self, page, email, password, timeout, allow_existing_session=False):
        """Open the login dialog on es.investing.com, submit credentials, and verify authentication."""
        login_btn = self._find_first_visible(page, self.LOGIN_TRIGGER_SELECTORS, timeout=2000)
        if login_btn is None:
            if allow_existing_session:
                user_menu = self._find_first_visible(page, self.AUTHENTICATED_USER_SELECTORS, timeout=2000)
                if user_menu is not None:
                    self.stderr.write("Sesión autenticada existente detectada.")
                    return
            try:
                current_title = page.title()
            except Exception:
                current_title = ""
            current_url = getattr(page, "url", self.BASE_URL)
            raise CommandError(
                "No se pudo autenticar: no se encontró el botón de inicio de sesión "
                f"(URL: {current_url}, título: {current_title!r}). "
                "Ejecuta el comando con --headed para comprobar si hay verificación o cambios en la página."
            )

        login_btn.click()

        # Investing.com's login modal can take ~20s to render the email auth option.
        email_method_btn = self._find_first_visible(page, self.EMAIL_AUTH_METHOD_SELECTORS, timeout=timeout)
        if email_method_btn is not None:
            email_method_btn.click()

        email_input = self._find_first_visible(page, self.EMAIL_INPUT_SELECTORS, timeout=timeout)
        if email_input is None:
            raise CommandError(
                "No se encontró el campo de correo electrónico en el formulario de inicio de sesión. "
                "Si aparece una verificación humana/CAPTCHA, ejecuta el comando con --headed."
            )
        email_input.fill(email)

        password_input = self._find_first_visible(page, self.PASSWORD_INPUT_SELECTORS, timeout=timeout)
        if password_input is None:
            raise CommandError("No se encontró el campo de contraseña en el formulario de inicio de sesión.")
        password_input.fill(password)

        submit_btn = self._find_first_visible(page, self.LOGIN_SUBMIT_SELECTORS, timeout=timeout)
        if submit_btn is None:
            raise CommandError("No se encontró el botón para enviar el formulario de inicio de sesión.")
        submit_btn.click()

        # Wait for the login form and trigger button to disappear to confirm authentication.
        try:
            password_input.wait_for(state="hidden", timeout=timeout)
            login_btn.wait_for(state="hidden", timeout=timeout)
        except Exception as exc:
            raise CommandError(
                "La autenticación no se completó dentro del tiempo esperado. "
                "Comprueba tus credenciales o ejecuta el comando con --headed si requiere verificación manual."
            ) from exc

    def _open_portfolio(self, page, portfolio_name, timeout):
        """Click on 'Mi Cartera' and optionally select a specific portfolio tab."""
        portfolio_link = self._find_first_visible(page, self.PORTFOLIO_LINK_SELECTORS, timeout=timeout)
        if portfolio_link is None:
            raise CommandError("No se encontró el enlace 'Mi Cartera' en es.investing.com.")

        portfolio_link.click()
        page.wait_for_load_state("domcontentloaded", timeout=timeout)

        if portfolio_name:
            escaped_name = json_dumps(portfolio_name)
            tab = self._find_first_visible(
                page,
                (
                    f"a:has-text({escaped_name})",
                    f"button:has-text({escaped_name})",
                    f"li:has-text({escaped_name})",
                ),
                timeout=timeout,
            )
            if tab is None:
                raise CommandError(f"No se encontró la cartera '{portfolio_name}' dentro de Mi Cartera.")
            tab.click()
            page.wait_for_load_state("domcontentloaded", timeout=timeout)

    def _download_portfolio_csv(self, page, download_dir, timeout):
        """Click the download button on the portfolio page and return the downloaded CSV text."""
        download_btn = self._find_first_visible(page, self.DOWNLOAD_BUTTON_SELECTORS, timeout=timeout)
        if download_btn is None:
            raise CommandError("No se encontró el botón de descarga de la cartera en es.investing.com.")

        download = None
        try:
            with page.expect_download(timeout=timeout) as download_info:
                download_btn.click()
            download = download_info.value
        except Exception:
            # Some portfolio views open a dropdown menu where CSV must be selected.
            csv_option = self._find_first_visible(page, self.CSV_MENU_OPTION_SELECTORS, timeout=5000)
            if csv_option is None:
                raise CommandError(
                    "No se inició la descarga del CSV de la cartera. "
                    "Prueba a ejecutar el comando con --headed para inspeccionar la página."
                )
            with page.expect_download(timeout=timeout) as download_info:
                csv_option.click()
            download = download_info.value

        target_path = Path(download_dir) / (download.suggested_filename or "portfolio.csv")
        download.save_as(str(target_path))

        try:
            return target_path.read_text(encoding="utf-8-sig")
        except UnicodeDecodeError:
            return target_path.read_text(encoding="latin-1")

    def _get_sync_playwright(self):
        """Import and return Playwright's sync_playwright context manager."""
        try:
            from playwright.sync_api import sync_playwright
        except ImportError as exc:
            raise CommandError(
                "Playwright no está instalado. Instálalo con 'poetry install' y "
                "'poetry run playwright install chromium'."
            ) from exc
        return sync_playwright

    def fetch_portfolio_csv(self, email, password, portfolio_name=None, headed=False, timeout=30000, user_data_dir=None):
        """Launch Chromium with Playwright, log in to es.investing.com, download portfolio CSV, and return its text."""
        sync_playwright = self._get_sync_playwright()

        with TemporaryDirectory() as tmp_dir:
            with sync_playwright() as playwright:
                browser = None
                context = None
                try:
                    if user_data_dir:
                        context = playwright.chromium.launch_persistent_context(
                            user_data_dir=user_data_dir,
                            headless=not headed,
                            accept_downloads=True,
                            locale="es-ES",
                        )
                        page = context.pages[0] if context.pages else context.new_page()
                    else:
                        browser = playwright.chromium.launch(headless=not headed)
                        context = browser.new_context(
                            accept_downloads=True,
                            locale="es-ES",
                        )
                        page = context.new_page()

                    page.set_default_timeout(timeout)

                    self.stderr.write(f"Conectando a {self.BASE_URL}...")
                    page.goto(self.BASE_URL, wait_until="domcontentloaded", timeout=timeout)
                    self._dismiss_cookies(page)

                    self.stderr.write("Autenticando en Investing.com...")
                    self._authenticate(
                        page,
                        email,
                        password,
                        timeout,
                        allow_existing_session=bool(user_data_dir),
                    )

                    self.stderr.write("Accediendo a Mi Cartera...")
                    self._open_portfolio(page, portfolio_name, timeout)

                    self.stderr.write("Descargando cartera...")
                    return self._download_portfolio_csv(page, tmp_dir, timeout)
                except CommandError:
                    raise
                except Exception as exc:
                    message = str(exc)
                    if "Executable doesn't exist" in message or "playwright install" in message:
                        raise CommandError(
                            "El navegador Chromium de Playwright no está instalado. "
                            "Ejecuta: poetry run playwright install chromium"
                        ) from exc
                    raise CommandError(f"Error al descargar la cartera de Investing.com: {message}") from exc
                finally:
                    if context is not None:
                        context.close()
                    if browser is not None:
                        browser.close()

    def handle(self, *args, **options):
        """Execute the command and write the downloaded portfolio CSV content to stdout."""
        email, password = self._get_credentials(options)
        csv_content = self.fetch_portfolio_csv(
            email=email,
            password=password,
            portfolio_name=options.get("portfolio"),
            headed=options.get("headed", False),
            timeout=options.get("timeout", 30000),
            user_data_dir=options.get("user_data_dir"),
        )
        self.stdout.write(csv_content)
