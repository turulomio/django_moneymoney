from datetime import datetime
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
    DEFAULT_LOG_FILE = "products_update_investing_com_portfolio.log"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._log_path = None
        self._redacted_secret = None

    COOKIE_ACCEPT_SELECTORS = (
        "#onetrust-accept-btn-handler",
        "button:has-text('Acepto')",
        "button:has-text('Aceptar todo')",
        "button:has-text('Aceptar')",
    )

    LOGIN_TRIGGER_SELECTORS = (
        "button:has-text('Iniciar sesión')",
        "a:has-text('Iniciar sesión')",
        "button[aria-label*='iniciar sesion' i], a[aria-label*='iniciar sesion' i], [aria-label*='iniciar sesion' i]",
        "button[aria-label*='iniciar sesión' i], a[aria-label*='iniciar sesión' i], [aria-label*='iniciar sesión' i]",
        "button[title*='iniciar sesion' i], a[title*='iniciar sesion' i], button[title*='iniciar sesión' i], a[title*='iniciar sesión' i]",
        "button:has-text('iniciar sesion')",
        "a:has-text('iniciar sesion')",
        "[role='button']:has-text('iniciar sesion')",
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
        parser.add_argument(
            "--log-file",
            type=str,
            default=self.DEFAULT_LOG_FILE,
            help=(
                "Path to write detailed execution logs "
                f"(default: {self.DEFAULT_LOG_FILE})."
            ),
        )

    def _init_log_file(self, log_file):
        """Initialize/truncate the execution log file and record its path."""
        if not log_file:
            self._log_path = None
            return
        self._log_path = Path(log_file).resolve()
        self._log_path.parent.mkdir(parents=True, exist_ok=True)
        self._log_path.write_text("", encoding="utf-8")
        self.stderr.write(f"Log de ejecución: {self._log_path}")

    def _log(self, message):
        """Append a timestamped line to the execution log file if configured, redacting secrets."""
        if self._log_path is None:
            return
        if self._redacted_secret:
            message = message.replace(self._redacted_secret, "***")
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
        with self._log_path.open("a", encoding="utf-8") as fh:
            fh.write(f"[{timestamp}] {message}\n")
            fh.flush()

    def _log_login_dom_snapshot(self, page):
        """Log relevant login modal DOM, visible alerts, and iframes for debugging."""
        try:
            frames_info = [
                {"name": getattr(f, "name", ""), "url": getattr(f, "url", "")}
                for f in getattr(page, "frames", [])
            ]
            if frames_info:
                self._log(f"DOM SNAPSHOT frames ({len(frames_info)}): {frames_info}")
        except Exception as exc:
            self._log(f"DOM SNAPSHOT frames error: {type(exc).__name__}: {exc}")

        try:
            snapshot = page.evaluate(
                """() => {
                    const submit = document.querySelector("[data-test='sign-in-submit-button']");
                    const container =
                        (submit && (submit.closest("[role='dialog']") || submit.closest("form") || submit.parentElement)) ||
                        document.querySelector("[role='dialog']") ||
                        document.querySelector("form");
                    const clone = container ? container.cloneNode(true) : null;
                    if (clone) {
                        clone.querySelectorAll("input[type='password']").forEach(el => {
                            el.setAttribute("value", "***");
                        });
                    }
                    const alerts = Array.from(
                        document.querySelectorAll("[role='alert'], [data-test*='error'], .error, [class*='error'], [class*='Error']")
                    )
                        .map(el => (el.innerText || "").trim())
                        .filter(Boolean);
                    return {
                        url: window.location.href,
                        title: document.title,
                        alerts: alerts.slice(0, 10),
                        containerTag: container ? container.tagName : null,
                        containerHtml: clone ? clone.outerHTML.slice(0, 8000) : null,
                    };
                }"""
            )
            if isinstance(snapshot, dict):
                self._log(
                    f"DOM SNAPSHOT url={snapshot.get('url')} title={snapshot.get('title')!r} "
                    f"alerts={snapshot.get('alerts')}"
                )
                if snapshot.get("containerHtml"):
                    self._log(
                        f"DOM SNAPSHOT container<{snapshot.get('containerTag')}>:\n"
                        f"{snapshot.get('containerHtml')}"
                    )
        except Exception as exc:
            self._log(f"DOM SNAPSHOT evaluate error: {type(exc).__name__}: {exc}")

    def _describe_locator(self, locator):
        """Return a safe diagnostic string describing a locator's state."""
        parts = []
        for label, fn_name in (("visible", "is_visible"), ("enabled", "is_enabled")):
            try:
                val = getattr(locator, fn_name)()
                if isinstance(val, bool):
                    parts.append(f"{label}={val}")
            except Exception as exc:
                parts.append(f"{label}=err({type(exc).__name__})")
        try:
            text = locator.inner_text(timeout=500)
            if isinstance(text, str):
                compact = " ".join(text.split())
                parts.append(f"text={compact!r}")
        except Exception:
            pass
        return ", ".join(parts) if parts else "state=unknown"

    def _get_credentials(self, options):
        """Return (email, password) from CLI options or interactive prompts.

        In --headed mode, credentials are optional because authentication is completed manually
        in the visible browser window.
        """
        if options.get("headed"):
            return options.get("email"), options.get("password")

        email = options.get("email")
        if not email:
            email = input("Email de Investing.com: ").strip()

        password = options.get("password")
        if not password:
            password = getpass("Contraseña de Investing.com: ")

        if not email or not password:
            raise CommandError("Se requieren --email y --password para autenticarse en Investing.com.")

        return email, password

    def _find_first_visible(self, page, selectors, timeout=3000, label="element"):
        """Return the first visible locator matching any selector in `selectors`, or None."""
        self._log(f"Searching for {label} (timeout={timeout}ms, {len(selectors)} selector(s))")
        for selector in selectors:
            locator = page.locator(selector).first
            try:
                locator.wait_for(state="visible", timeout=timeout)
                self._log(f"  MATCH [{label}] selector={selector!r} ({self._describe_locator(locator)})")
                return locator
            except Exception as exc:
                self._log(f"  MISS  [{label}] selector={selector!r} -> {type(exc).__name__}: {exc}")
                continue
        self._log(f"  NOT FOUND [{label}] after trying all selectors")
        return None

    def _dismiss_cookies(self, page):
        """Accept cookie consent banner if displayed."""
        cookie_btn = self._find_first_visible(page, self.COOKIE_ACCEPT_SELECTORS, timeout=3000, label="cookie_accept")
        if cookie_btn is not None:
            self._log("Clicking cookie accept button")
            cookie_btn.click()

    def _authenticate_manually(self, page, timeout, allow_existing_session=False):
        """Pause in --headed mode so the user can complete login manually in the browser."""
        login_btn = self._find_first_visible(page, self.LOGIN_TRIGGER_SELECTORS, timeout=2000, label="login_trigger")
        if login_btn is None:
            if allow_existing_session:
                user_menu = self._find_first_visible(
                    page, self.AUTHENTICATED_USER_SELECTORS, timeout=2000, label="authenticated_user"
                )
                if user_menu is not None:
                    self._log("Existing authenticated session detected (headed mode)")
                    self.stderr.write("Sesión autenticada existente detectada.")
                    return
        else:
            self._log("Opening login modal for manual authentication")
            login_btn.click()

        self._log("Waiting for user to complete manual login in browser window")
        self.stderr.write(
            "Completa el inicio de sesión manualmente en la ventana del navegador "
            "y pulsa Enter aquí para continuar..."
        )
        input()

        still_logged_out = self._find_first_visible(
            page,
            ("button:has-text('Iniciar sesión')", "a:has-text('Iniciar sesión')"),
            timeout=1000,
            label="post_manual_login_check",
        )
        if still_logged_out is not None:
            self._log("Manual login check failed: login button is still visible")
            raise CommandError(
                "No se detectó una sesión autenticada tras el inicio de sesión manual. "
                "Se detiene la ejecución."
            )
        self._log("Manual login confirmed")

    def _authenticate(self, page, email, password, timeout, allow_existing_session=False):
        """Open the login dialog on es.investing.com, submit credentials, and verify authentication."""
        login_btn = self._find_first_visible(page, self.LOGIN_TRIGGER_SELECTORS, timeout=2000, label="login_trigger")
        if login_btn is None:
            if allow_existing_session:
                user_menu = self._find_first_visible(
                    page, self.AUTHENTICATED_USER_SELECTORS, timeout=2000, label="authenticated_user"
                )
                if user_menu is not None:
                    self._log("Existing authenticated session detected")
                    self.stderr.write("Sesión autenticada existente detectada.")
                    return
            try:
                current_title = page.title()
            except Exception:
                current_title = ""
            current_url = getattr(page, "url", self.BASE_URL)
            self._log(f"Authentication aborted: login trigger not found (url={current_url}, title={current_title!r})")
            raise CommandError(
                "No se pudo autenticar: no se encontró el botón de inicio de sesión "
                f"(URL: {current_url}, título: {current_title!r}). "
                "Ejecuta el comando con --headed para comprobar si hay verificación o cambios en la página."
            )

        self._log("Clicking login trigger button")
        login_btn.click()

        # Investing.com's login modal can take ~20s to render the email auth option.
        email_method_btn = self._find_first_visible(
            page, self.EMAIL_AUTH_METHOD_SELECTORS, timeout=timeout, label="email_auth_method"
        )
        if email_method_btn is not None:
            self._log("Clicking email auth method button")
            email_method_btn.click()

        email_input = self._find_first_visible(page, self.EMAIL_INPUT_SELECTORS, timeout=timeout, label="email_input")
        if email_input is None:
            raise CommandError(
                "No se encontró el campo de correo electrónico en el formulario de inicio de sesión. "
                "Si aparece una verificación humana/CAPTCHA, ejecuta el comando con --headed."
            )
        self._log(f"Filling email input with {email!r}")
        email_input.fill(email)

        password_input = self._find_first_visible(
            page, self.PASSWORD_INPUT_SELECTORS, timeout=timeout, label="password_input"
        )
        if password_input is None:
            raise CommandError("No se encontró el campo de contraseña en el formulario de inicio de sesión.")
        self._log("Filling password input (redacted)")
        password_input.fill(password)

        submit_btn = self._find_first_visible(page, self.LOGIN_SUBMIT_SELECTORS, timeout=timeout, label="login_submit")
        if submit_btn is None:
            raise CommandError("No se encontró el botón para enviar el formulario de inicio de sesión.")

        auth_keywords = ("login", "signin", "sign-in", "auth", "session", "token", "captcha", "turnstile", "challenge")

        def _on_response(response):
            try:
                url = getattr(response, "url", "")
                status = getattr(response, "status", None)
                lower_url = url.lower()
                if any(k in lower_url for k in auth_keywords) or (isinstance(status, int) and status >= 400):
                    body_preview = ""
                    if any(k in lower_url for k in auth_keywords):
                        try:
                            body_preview = response.text()[:500]
                        except Exception:
                            body_preview = ""
                    self._log(f"HTTP RESPONSE status={status} url={url} body={body_preview!r}")
            except Exception:
                pass

        has_listener = hasattr(page, "on") and hasattr(page, "remove_listener")
        if has_listener:
            page.on("response", _on_response)

        try:
            self._log(f"Clicking login submit button ({self._describe_locator(submit_btn)})")
            submit_btn.click()
            self._log("Login submit button clicked")

            # Wait for the login form and trigger button to disappear to confirm authentication.
            try:
                self._log("Waiting for password input to hide")
                password_input.wait_for(state="hidden", timeout=timeout)
                self._log("Password input hidden; waiting for login trigger button to hide")
                login_btn.wait_for(state="hidden", timeout=timeout)
                self._log("Login confirmed (form and login trigger hidden)")
            except Exception as exc:
                self._log(
                    f"Login confirmation timed out: {type(exc).__name__}: {exc} | "
                    f"password_input=({self._describe_locator(password_input)}) | "
                    f"submit_btn=({self._describe_locator(submit_btn)}) | "
                    f"login_btn=({self._describe_locator(login_btn)})"
                )
                self._log_login_dom_snapshot(page)
                raise CommandError(
                    "La autenticación no se completó dentro del tiempo esperado. "
                    "Comprueba tus credenciales o ejecuta el comando con --headed si requiere verificación manual."
                ) from exc
        finally:
            if has_listener:
                page.remove_listener("response", _on_response)

    def _open_portfolio(self, page, portfolio_name, timeout):
        """Click on 'Mi Cartera' and optionally select a specific portfolio tab."""
        portfolio_link = self._find_first_visible(
            page, self.PORTFOLIO_LINK_SELECTORS, timeout=timeout, label="portfolio_link"
        )
        if portfolio_link is None:
            raise CommandError("No se encontró el enlace 'Mi Cartera' en es.investing.com.")

        self._log("Clicking 'Mi Cartera' link")
        portfolio_link.click()
        page.wait_for_load_state("domcontentloaded", timeout=timeout)
        self._log(f"Portfolio page loaded (url={getattr(page, 'url', '')})")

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
                label=f"portfolio_tab:{portfolio_name}",
            )
            if tab is None:
                raise CommandError(f"No se encontró la cartera '{portfolio_name}' dentro de Mi Cartera.")
            self._log(f"Clicking portfolio tab {portfolio_name!r}")
            tab.click()
            page.wait_for_load_state("domcontentloaded", timeout=timeout)

    def _download_portfolio_csv(self, page, download_dir, timeout):
        """Click the download button on the portfolio page and return the downloaded CSV text."""
        download_btn = self._find_first_visible(
            page, self.DOWNLOAD_BUTTON_SELECTORS, timeout=timeout, label="download_button"
        )
        if download_btn is None:
            raise CommandError("No se encontró el botón de descarga de la cartera en es.investing.com.")

        download = None
        try:
            self._log("Attempting direct CSV download click")
            with page.expect_download(timeout=timeout) as download_info:
                download_btn.click()
            download = download_info.value
        except Exception as exc:
            self._log(f"Direct download did not trigger ({type(exc).__name__}: {exc}); checking CSV menu option")
            # Some portfolio views open a dropdown menu where CSV must be selected.
            csv_option = self._find_first_visible(
                page, self.CSV_MENU_OPTION_SELECTORS, timeout=5000, label="csv_menu_option"
            )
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
        self._log(f"Downloaded CSV saved to {target_path} ({target_path.stat().st_size} bytes)")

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

    def fetch_portfolio_csv(
        self,
        email,
        password,
        portfolio_name=None,
        headed=False,
        timeout=30000,
        user_data_dir=None,
        log_file=None,
    ):
        """Launch Chromium with Playwright, log in to es.investing.com, download portfolio CSV, and return its text."""
        self._redacted_secret = password
        self._init_log_file(log_file)
        self._log(
            f"Starting fetch_portfolio_csv (email={email!r}, portfolio={portfolio_name!r}, "
            f"headed={headed}, timeout={timeout}, user_data_dir={user_data_dir!r})"
        )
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
                    self._log(f"Navigating to {self.BASE_URL}")
                    page.goto(self.BASE_URL, wait_until="domcontentloaded", timeout=timeout)
                    try:
                        loaded_title = page.title()
                    except Exception:
                        loaded_title = ""
                    self._log(f"Page loaded (url={getattr(page, 'url', '')}, title={loaded_title!r})")
                    self._dismiss_cookies(page)

                    self.stderr.write("Autenticando en Investing.com...")
                    if headed:
                        self._authenticate_manually(
                            page,
                            timeout,
                            allow_existing_session=bool(user_data_dir),
                        )
                    else:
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
                except CommandError as exc:
                    self._log(f"CommandError: {exc}")
                    raise
                except Exception as exc:
                    message = str(exc)
                    self._log(f"Unexpected error: {type(exc).__name__}: {message}")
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
                    self._log("Browser closed")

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
            log_file=options.get("log_file"),
        )
        self.stdout.write(csv_content)
