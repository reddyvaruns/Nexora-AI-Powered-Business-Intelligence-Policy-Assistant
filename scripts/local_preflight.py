"""Check local runtime and required app configuration without printing credentials."""
import argparse
import importlib.util
import os
import sys

from dotenv import load_dotenv


def run(skip_database: bool = False) -> int:
    load_dotenv()
    errors = []
    warnings = []
    print(f"Python: {sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}")
    if sys.version_info < (3, 11):
        errors.append("Python 3.11 or newer is required.")

    username = os.getenv("DEMO_USERNAME", "").strip()
    password_ready = bool(os.getenv("DEMO_PASSWORD_HASH") or (os.getenv("DEMO_PASSWORD") and os.getenv("DEMO_PASSWORD").lower() not in {"change-me", "changeme", "password"}))
    if not username:
        errors.append("Set DEMO_USERNAME to the employee account used for local sign-in.")
    if not password_ready:
        errors.append("Set DEMO_PASSWORD or generate DEMO_PASSWORD_HASH before signing in.")
    if not os.getenv("DATABASE_URL"):
        errors.append("DATABASE_URL is required for the local BI features.")
    if len(os.getenv("API_SIGNING_KEY", "")) < 32:
        errors.append("Set API_SIGNING_KEY to a random value of at least 32 characters.")

    required_modules = ("fastapi", "uvicorn", "streamlit", "sqlalchemy", "psycopg", "mcp", "argon2", "reportlab", "openpyxl")
    missing_modules = [name for name in required_modules if importlib.util.find_spec(name) is None]
    if missing_modules:
        errors.append("Missing project packages: " + ", ".join(missing_modules) + ". Run python -m pip install -r requirements.txt.")
    else:
        print("Core Python packages: available")

    integrations = {
        "Groq": bool(os.getenv("GROQ_API_KEY")),
        "Qdrant": bool(os.getenv("QDRANT_URL") and os.getenv("QDRANT_API_KEY")),
        "Tavily": bool(os.getenv("TAVILY_API_KEY")),
        "Gmail SMTP": bool(os.getenv("SMTP_EMAIL") and os.getenv("SMTP_PASSWORD")),
    }
    for name, configured in integrations.items():
        print(f"{name}: {'configured' if configured else 'not configured'}")
        if not configured:
            warnings.append(f"{name} features will be unavailable until its .env settings are filled in.")

    if skip_database:
        print("PostgreSQL: skipped by request")
    elif os.getenv("DATABASE_URL"):
        try:
            from sqlalchemy import create_engine, inspect, text

            engine = create_engine(os.environ["DATABASE_URL"], connect_args={"connect_timeout": 5}, pool_pre_ping=True)
            schema = os.getenv("DB_SCHEMA", "public")
            allowed = [name.strip() for name in os.getenv("SQL_ALLOWED_TABLES", "dim_customers,dim_products,fact_sales").split(",") if name.strip()]
            with engine.connect() as connection:
                connection.execute(text("SELECT 1"))
                privilege_rows = [
                    connection.execute(
                        text("SELECT has_table_privilege(current_user, :table_name, 'INSERT') OR has_table_privilege(current_user, :table_name, 'UPDATE') OR has_table_privilege(current_user, :table_name, 'DELETE')"),
                        {"table_name": f"{schema}.{table}"},
                    ).scalar()
                    for table in allowed
                ]
            tables = set(inspect(engine).get_table_names(schema=schema))
            missing = sorted(set(allowed) - tables)
            if missing:
                errors.append(f"PostgreSQL is reachable, but analytics tables are missing in {schema}: {', '.join(missing)}.")
            else:
                print(f"PostgreSQL: connected; {len(allowed)} configured analytics tables found")
            if any(privilege_rows):
                warnings.append("The configured database role has write privileges on an analytics table. Use nexora_ro for read-only BI.")
            else:
                print("Analytics role: read-only for INSERT, UPDATE, and DELETE")
            engine.dispose()
        except Exception as exc:
            errors.append(f"PostgreSQL preflight failed ({type(exc).__name__}). Check DATABASE_URL and that the local server is running.")

    for warning in warnings:
        print("WARNING: " + warning)
    for error in errors:
        print("ERROR: " + error)
    if errors:
        return 1
    print("Local preflight: passed")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--skip-database", action="store_true", help="Check local code and configuration without connecting to PostgreSQL.")
    raise SystemExit(run(skip_database=parser.parse_args().skip_database))
