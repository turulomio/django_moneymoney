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

### Management Commands
- **Automatic Investing.com Portfolio Update via Profile (`/products/update/` with `auto=true`)**:
  Configure `investing_com_curl` in `/profile/` with the cURL command (or its parameters) copied from your browser's DevTools ("Copy as cURL") for the Investing.com CSV export request.
- **Download Investing.com Portfolio CSV**:
  Requires installing Playwright's Chromium browser once (`poetry run playwright install chromium`).
  ```bash
  poetry run python manage.py products_update_investing_com_portfolio --email user@example.com --password secret
  ```
  If `--email` or `--password` are omitted, the command prompts interactively. Supports `--headed`, `--portfolio <name>`, `--timeout <ms>`, `--user-data-dir <path>`, and `--log-file <path>` (default: `products_update_investing_com_portfolio.log`).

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
