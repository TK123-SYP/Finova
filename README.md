# Finova

Finova is a Streamlit banking-intelligence demo for customer management,
transaction analytics, churn-risk review, segmentation, customer ranking, and
product recommendations.

## Technologies

- Python 3.12
- Streamlit, pandas, NumPy, scikit-learn, and Plotly
- SQLite for local/demo persistence

## Features

- Viewer, Analyst, and Admin roles with PBKDF2-SHA256 password hashes
- Customer profiles, search, filtering, and audited changes
- Transaction management and analytics
- Churn-risk, segmentation, high-value customer, and product recommendation views
- SQLite schema initialization, backups, and restore tools
- Reproducible synthetic-data generation and import tools

## Project layout

```text
app.py                  Streamlit entry point and multipage navigation
pages/                  Application pages
database/               SQLite connection and persistence modules
models/                 Churn, segmentation, ranking, and recommendation logic
utils/                  Authentication, charts, styling, and shared helpers
data/                   Synthetic dataset generators and import tools
tools/                  Account and database administration commands
tests/                  Unit and integration-style test suite
assets/                 Application images
```

## Run locally

Install Python 3.12, then create a virtual environment and install the pinned
dependencies:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

From the project root, start the app:

```powershell
streamlit run app.py
```

On a fresh local install, Finova displays an initial Admin setup screen. It
stores only a salted password hash in `.streamlit/auth_users.json`. That file
and `.streamlit/secrets.toml` are ignored by Git.

## Deploy to Streamlit Community Cloud

The entry point is `app.py` at the repository root. Community Cloud runs the
app from the repository root, and the dependencies are declared in the root
`requirements.txt`.

1. Sign in at [share.streamlit.io](https://share.streamlit.io) and choose
   **Create app**.
2. Select **Yup, I have an app**, then choose the Finova GitHub repository,
   branch `main`, and main file path `app.py`.
3. Open **Advanced settings**, choose Python 3.12, and paste the required
   `secrets.toml` contents shown below into **Secrets**.
4. Choose **Deploy**. Check the Community Cloud app logs if startup fails.

### Required deployment secrets

Create a PBKDF2-SHA256 hash locally without putting a password in source code:

```powershell
python -m tools.manage_auth --username admin --role Admin
```

The tool securely prompts for the password and prints a JSON account entry.
Copy its `password_hash` into the Community Cloud **Secrets** configuration.
Repeat for each account, using only the supported roles `Viewer`, `Analyst`, or
`Admin`. Passwords must be at least 12 characters.

Use `.streamlit/secrets.toml.example` as a template and replace every
placeholder. The configuration has this shape:

```toml
[database]
path = "/tmp/finova/finova.db"

[auth]
users = [
  { username = "admin", password_hash = "PASTE_GENERATED_HASH_HERE", role = "Admin" }
]
```

Configure at least one Admin account in `auth.users` before deploying. Do not
leave the placeholder hash in place, and never commit real secrets or password
hashes to GitHub. Streamlit Community Cloud stores these values in app settings;
the actual `.streamlit/secrets.toml` file is not tracked by Git.

When authentication users are supplied through Streamlit secrets, manage those
accounts by updating the Cloud secrets and restarting the app. The Admin page's
local-account controls edit only the local fallback file, not Cloud secrets.

## Database and persistence

Locally, Finova defaults to `database/finova.db`. Set `FINOVA_DATABASE_PATH` to
override it with an absolute or project-relative path. In Community Cloud, the
`database.path` Streamlit secret configures the path; the example uses
`/tmp/finova/finova.db`. Finova creates the parent directory and initializes
missing tables at startup. It does not import synthetic data automatically.

SQLite files (`*.db`) are excluded from Git, so a Cloud deployment starts with a
new, empty database unless data is added after startup. Community Cloud's local
filesystem is ephemeral: data may be lost when an app restarts, sleeps, or is
redeployed. SQLite is also local to one app instance and is not suitable for
shared, highly concurrent, or durable production storage. Use a managed
persistent database for important records. Do not use this demo deployment for
real customer or financial data without an appropriate security, privacy, and
compliance review.

## Tests and checks

Compile the Python sources:

```powershell
python -m compileall -q app.py database models pages utils tools tests
```

Run the test suite. Tests create isolated temporary databases and do not read or
write the local customer database:

```powershell
python -m unittest discover -s tests -v
```

Synthetic records are used only by tests in temporary databases. GitHub Actions
also compiles the sources and runs the test suite with Python 3.12.

## Docker

```powershell
docker build -t finova .
docker run --rm -p 8501:8501 -v finova-data:/app/database finova
```

For deployments that need durable records, configure persistent database and
secret services instead of relying on local files.

## Backups

Create an integrity-checked SQLite backup:

```powershell
python -m tools.backup_database create backups/finova-backup.db
```

The restore command refuses to overwrite an existing destination:

```powershell
python -m tools.backup_database restore backups/finova-backup.db database/finova-restored.db
```

## Synthetic data

The generator and importer are manual tools; they are not run by the app or
deployment:

```powershell
python data/generate_synthetic_dataset.py --customers 500 --transactions 10000
python -c "from database.initialize_db import initialize_database; initialize_database()"
python data/import_synthetic_dataset.py --apply --database database/finova_test.db
```
