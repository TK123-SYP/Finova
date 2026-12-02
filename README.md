# Finova

Finova is a Streamlit banking intelligence application for customer management,
transaction analytics, churn-risk review, segmentation, high-value customer
ranking, and product recommendations.

## Features

- Role-based authentication for Viewer, Analyst, and Admin users
- Customer profiles, search, filtering, and audited changes
- Transaction management and analytics
- Churn-risk, customer segmentation, high-value, and product recommendation views
- SQLite local storage with database backup and restore tools
- Reproducible synthetic customer and transaction data

## Project layout

```text
app.py                  Streamlit application entry point
pages/                  Multipage application views
database/               SQLite connection and persistence modules
models/                 Churn, segmentation, ranking, and recommendation logic
utils/                  Authentication, charts, styling, and shared helpers
data/                   Synthetic dataset generators and import tools
tools/                  Account and database administration commands
tests/                  Unit and integration-style test suite
assets/                 Application images
```

## Requirements

- Python 3.12
- SQLite for local and demo deployments

## Local setup

Create a virtual environment and install the pinned dependencies:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

Start the application:

```powershell
streamlit run app.py
```

On first startup, Finova displays an administrator setup screen. Create a strong
administrator password; only the salted password hash is stored in
`.streamlit/auth_users.json`.

Additional users can be generated with:

```powershell
python -m tools.manage_auth --username analyst --role Analyst
```

## Testing

Run the complete test suite from the project root:

```powershell
$env:FINOVA_DATABASE_PATH = "database/finova_test.db"
python -m unittest discover -s tests -v
```

Compile the application sources with:

```powershell
python -m compileall -q app.py database models pages utils tools tests
```

## Configuration

### Database

By default, Finova uses `database/finova.db`. Set a workspace-relative or absolute
database path with:

```powershell
$env:FINOVA_DATABASE_PATH = "database/finova.db"
```

For tests:

```powershell
$env:FINOVA_DATABASE_PATH = "database/finova_test.db"
python -m unittest discover -s tests -v
```

### Authentication

Finova loads users in this order:

1. `FINOVA_AUTH_USERS_JSON`
2. Streamlit secrets at `auth.users`
3. `.streamlit/auth_users.json`

The environment value must be a JSON array containing `username`,
`password_hash`, and `role`. Supported roles are `Viewer`, `Analyst`, and
`Admin`. A deployment example is available in
`.streamlit/secrets.toml.example`.

## Docker

Build and run the application:

```powershell
docker build -t finova .
docker run --rm -p 8501:8501 -v finova-data:/app/database finova
```

Persist authentication data separately or mount a writable
`.streamlit/auth_users.json` if the container is restarted.

For a production deployment, replace local SQLite storage and local auth files
with managed database and secret services.

## Backups

Create an integrity-checked SQLite backup:

```powershell
python -m tools.backup_database create backups/finova-backup.db
```

Restore a backup only when the destination database does not already exist:

```powershell
Move-Item database/finova.db database/finova.db.before-restore
python -m tools.backup_database restore backups/finova-backup.db database/finova.db
```

## Continuous integration

GitHub Actions compiles all Python sources and runs the 48-test suite for every
push and pull request.

The Admin audit log records account administration and customer/transaction
changes. Customer contact information, transaction amounts, and descriptions
are intentionally excluded from those audit details.

## Synthetic data

Generate and import a reproducible synthetic dataset:

```powershell
python data/generate_synthetic_dataset.py --customers 500 --transactions 10000
python -c "from database.initialize_db import initialize_database; initialize_database()"
python data/import_synthetic_dataset.py --apply --database database/finova_test.db
```
