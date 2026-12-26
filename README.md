# 💰 Django MoneyMoney

[![Build Status](https://img.shields.io/endpoint.svg?url=https%3A%2F%2Factions-badge.atrox.dev%2Fturulomio%2Fdjango_moneymoney%2Fbadge%3Fref%3Dmain&style=flat)](https://actions-badge.atrox.dev/turulomio/django_moneymoney/goto?ref=main)
[![Docker Image](https://img.shields.io/badge/docker-turulomio%2Fdjango__moneymoney-blue.svg?logo=docker&logoColor=white)](https://hub.docker.com/r/turulomio/django_moneymoney)

Django MoneyMoney is a powerful, high-performance financial management backend built with **Django** and **Django REST Framework (DRF)**. It tracks and analyzes bank accounts, investment operations, dividends, orders, and credit card expenses across multiple currencies.

This is the backend of the [MoneyMoney](https://github.com/turulomio/moneymoney) app.

---

## ✨ Core Features

- 🏦 **Multi-Account & Multi-Currency Management**: Manage multiple bank accounts and credit cards with built-in currency conversions and automatic balance updates.
- 📈 **Investment Portfolio Tracking**: Support for diverse financial instruments (Shares, ETFs, CFDs, Futures, Leveraged products) under both System (public) and Personal categories.
- 🔀 **Automated Stock Splits**: Sophisticated stock split engine that updates historical quotes, operations, selling prices, limit orders, and dividend per share estimations, with full reversion capability.
- 💵 **Dividends & Estimations**: Record past dividend distributions, map them to account operations, and create future Dividend-Per-Share (DPS) estimations.
- ⚡ **Multi-Tier Caching & Database Indexing**: Employs Request-level (L1) and Server-level (L2) caching for quotes (boosting retrieval up to 200x) alongside compound database indexes on high-throughput lookup fields (`Quotes`, `Investmentsoperations`, `Accountsoperations`, `Orders`, etc.).
- 📊 **Advanced Financial Reporting**: API endpoints for generating rich financial reports, including Annual Performance, Asset Revaluations, Concept-based reports, Asset Evolution, Rankings, and Risk assessments.
- 🔔 **System Alerts**: High-performance alert monitoring endpoint (`/alerts/`) detecting expired orders, inactive banks/accounts/investments with balance, unfinished investment transfers, and products with investments lacking quotes prior to operations.
- 🛠️ **Fully-Documented API**: Integrated with `drf-spectacular` to provide automated OpenAPI schema generation and a Swagger UI dashboard.

---

## 🏗️ Project Architecture & Data Models

- **Accounts**: Standard accounts mapping to specific banks.
- **Investments**: Groups a financial product with a bank account.
- **Investmentsoperations**: Tracks shares purchase/sell operations with price, taxes, and commissions, automatically generating linked `Accountsoperations` ledger records.
- **Quotes**: Historical price points for products.
- **Orders**: Limit orders placed with brokers.
- **Dividends**: Realized dividend payments, linked to `Accountsoperations` for ledger consistency.
- **Dps / EstimationsDps**: Historical and estimated future Dividend-Per-Share figures.
- **Splits**: Triggers automated modifications to quotes and operations upon stock split events.

---

## 🚀 Getting Started

### Prerequisites
- Python 3.10+
- Poetry (for dependency management)
- PostgreSQL (database backend)

### Setup & Installation
1. Clone the repository:
   ```bash
   git clone https://github.com/turulomio/django_moneymoney.git
   cd django_moneymoney
   ```
2. Install dependencies via Poetry:
   ```bash
   poetry install
   ```
3. Run migrations to set up the database schema:
   ```bash
   poetry run python manage.py migrate
   ```
4. Start the development server:
   ```bash
   poetry run python manage.py runserver
   ```

### Configuring `Profile.investing_com_curl` (Investing.com Auto-Update)
The `Profile` model exposes a single `investing_com_curl` field (via `GET`/`PUT /profile/`) used by `POST /products/update/` (with `auto=true`) and the `products_autoupdate_not_found` command to download your Investing.com portfolio CSV automatically.

#### How to obtain and verify the value
1. Log in to [Investing.com](https://es.investing.com/) in **Firefox** and open **Mi Cartera**.
2. Open **Developer Tools** (`F12`) → **Network** tab, then click the **CSV Export** button.
3. Locate the `GET` request to `https://es.investing.com/portfolio/service/Export?portfolio_id=...&exptype=csv`.
4. Extract the `curl` parameters using either method:
   - **Direct**: Right-click the `GET` request → **Copy → Copy as cURL (POSIX)**.
   - **From HAR / request dump with an AI assistant**: Copy the `GET` request (e.g., **Copy → Copy All as HAR** or the request headers/URL) from Firefox Developer Tools and ask an AI assistant to build the equivalent `curl` command, iterating and testing it in your terminal (without `--compressed`, see below) until running `curl ...` outputs the portfolio CSV directly.
5. Verify the command returns valid CSV rows (not an HTML page or `curl (61)` error), then paste all parameters **without the leading `curl` command** into `investing_com_curl` in `/profile/` (a leading `curl` and multiline `\` continuations are also accepted if pasted as-is).
6. Optionally verify the saved profile configuration end-to-end with:
   ```bash
   poetry run python manage.py products_update_investing_com_portfolio
   ```

#### Example value for `investing_com_curl`
```text
'https://es.investing.com/portfolio/service/Export?portfolio_id=6701551&exptype=csv' \
  -H 'User-Agent: Mozilla/5.0 (X11; Linux x86_64; rv:162.0) Gecko/20100101 Firefox/162.0' \
  -H 'Accept: text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8' \
  -H 'Accept-Language: es-ES,es;q=0.9,en-US;q=0.8,en;q=0.7' \
  -H 'Referer: https://es.investing.com/portfolio/?portfolioID=...' \
  -H 'Cookie: PHPSESSID=...; cf_clearance=...; accessToken=...'
```

#### Parsing & Security Notes
- **Supported options**: positional `https://` URL (or `--url`), `-H` / `--header`, `-A` / `--user-agent`, `-e` / `--referer`, and `-b` / `--cookie`.
- **Automatic header cleanup**: `--compressed` and `Accept-Encoding` headers are automatically omitted because Investing.com returns a non-standard `Content-Encoding: UTF-8` header that causes `curl --compressed` to fail with exit code 61.
- **Safe execution**: Parameters are parsed with `shlex.split` and executed via `subprocess.run(..., shell=False)` using only allowlisted flags (`--globoff`, `--proto =https`, `--max-filesize 10485760`, `--max-time`, `-H`, `--`, without following redirects).
- **Validation**: Only `https://` URLs on `investing.com` or `*.investing.com` are accepted; dangerous flags (`-o`, `-O`, `-K`, `--config`, `-d`, `-F`, etc.) are ignored; headers starting with `@` (file inclusion) or containing CR/LF/NUL characters are rejected; `POST /products/update/` returns sanitized HTTP 400 error messages without exposing internal exception details.

### Management Commands
- **Download Investing.com Portfolio CSV (`products_update_investing_com_portfolio`)**:
  Downloads the portfolio CSV using `InvestingCom.from_curl()` (reading `Profile.investing_com_curl` or `--curl`) and prints it to stdout without modifying the database.
  ```bash
  poetry run python manage.py products_update_investing_com_portfolio
  ```
  Optional flags: `--username <user>` (select a specific user's profile), `--curl "<params>"` (override `Profile.investing_com_curl`), and `--timeout <seconds>` (default: `30`).

---

## 🧪 Testing

The project is backed by a comprehensive unit and integration test suite.

To run all tests:
```bash
poetry run python manage.py test
```

---

## 🐳 Docker

The official Docker images are available on [Docker Hub (turulomio/django_moneymoney)](https://hub.docker.com/r/turulomio/django_moneymoney):
- **`turulomio/django_moneymoney:latest`**: Standard production-ready image (requires external PostgreSQL database).
- **`turulomio/django_moneymoney:e2e`**: Standalone testing image with embedded PostgreSQL 16, pre-applied migrations, and pre-loaded fixtures (`all.json`, `test_users.json`) for fast frontend/E2E test runs.

For complete Docker deployment instructions, environment variables, and usage examples, see [DOCKER.md](file:///home/worky/Proyectos/django_moneymoney/DOCKER.md).
