import os
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError


PROJECT_ROOT = Path(__file__).resolve().parent.parent

load_dotenv(
    dotenv_path=PROJECT_ROOT / ".env",
    override=False,
)


class Config:
    """
    Base application configuration for Hela360.

    Development defaults are retained. Production requires explicit,
    independently generated secrets and an explicit PostgreSQL URL.
    """

    # ------------------------------------------------------------------
    # Environment
    # ------------------------------------------------------------------

    APP_ENV = os.getenv("APP_ENV", "development").strip().lower()

    # ------------------------------------------------------------------
    # Flask
    # ------------------------------------------------------------------

    SECRET_KEY = os.getenv(
        "SECRET_KEY",
        "dev-secret-change-me",
    )

    DEBUG = False

    # ------------------------------------------------------------------
    # JWT
    # ------------------------------------------------------------------

    JWT_SECRET_KEY = os.getenv(
        "JWT_SECRET_KEY",
        SECRET_KEY,
    )

    JWT_ALGORITHM = os.getenv(
        "JWT_ALGORITHM",
        "HS256",
    )

    JWT_ISSUER = os.getenv(
        "JWT_ISSUER",
        "hela360",
    )

    JWT_AUDIENCE = os.getenv(
        "JWT_AUDIENCE",
        "hela360-api",
    )

    # ------------------------------------------------------------------
    # CORS
    # ------------------------------------------------------------------

    CORS_ALLOWED_ORIGINS = [
        origin.strip()
        for origin in os.getenv(
            "CORS_ALLOWED_ORIGINS",
            "http://localhost:5173,http://127.0.0.1:5173",
        ).split(",")
        if origin.strip()
    ]

    # ------------------------------------------------------------------
    # Database
    # ------------------------------------------------------------------

    DATABASE_URL = os.getenv(
        "DATABASE_URL",
        "postgresql://postgres:postgres@localhost:5432/hela360",
    )

    if DATABASE_URL.startswith("postgresql://"):
        DATABASE_URL = DATABASE_URL.replace(
            "postgresql://",
            "postgresql+psycopg2://",
            1,
        )

    SQLALCHEMY_DATABASE_URI = DATABASE_URL

    SQLALCHEMY_TRACK_MODIFICATIONS = False

    # ------------------------------------------------------------------
    # Production validation
    # ------------------------------------------------------------------

    @staticmethod
    def validate(config) -> None:
        """
        Reject unsafe production configuration.

        Development and testing configurations retain their existing
        defaults. Production must explicitly supply all required values.
        """

        environment = str(
            config.get("APP_ENV", "development")
        ).strip().lower()

        if environment not in {
            "development",
            "testing",
            "staging",
            "production",
        }:
            raise RuntimeError(
                f"Unsupported APP_ENV: {environment!r}"
            )

        if environment != "production":
            return

        required_variables = (
            "SECRET_KEY",
            "JWT_SECRET_KEY",
            "DATABASE_URL",
        )

        missing = [
            name
            for name in required_variables
            if not os.environ.get(name, "").strip()
        ]

        if missing:
            raise RuntimeError(
                "Production configuration is missing required "
                "environment variables: "
                + ", ".join(missing)
            )

        if "CORS_ALLOWED_ORIGINS" not in os.environ:
            raise RuntimeError(
                "Production configuration requires an explicit "
                "CORS_ALLOWED_ORIGINS environment variable. "
                "Use an empty value for same-origin deployments."
            )

        # Flask and JWT must use separate, strong secrets.
        secret_key = str(config.get("SECRET_KEY", ""))
        jwt_secret_key = str(config.get("JWT_SECRET_KEY", ""))

        placeholders = {
            "dev-secret-change-me",
            "replace-with-a-secure-random-secret",
            "replace-with-a-secure-random-jwt-secret",
            "change-me",
            "secret",
            "password",
        }

        for name, value in (
            ("SECRET_KEY", secret_key),
            ("JWT_SECRET_KEY", jwt_secret_key),
        ):
            if value.strip().lower() in placeholders:
                raise RuntimeError(
                    f"{name} contains a known placeholder value."
                )

            if len(value.encode("utf-8")) < 32:
                raise RuntimeError(
                    f"{name} must contain at least 32 bytes."
                )

        if secret_key == jwt_secret_key:
            raise RuntimeError(
                "SECRET_KEY and JWT_SECRET_KEY must be different."
            )

        # Production must explicitly use a complete PostgreSQL URL.
        # Parse it rather than relying on a string-prefix check.
        database_url = str(
            config.get("SQLALCHEMY_DATABASE_URI", "")
        )

        try:
            parsed_database_url = make_url(database_url)
        except (ArgumentError, TypeError, ValueError):
            raise RuntimeError(
                "Production DATABASE_URL must be a valid database URL."
            ) from None

        if parsed_database_url.drivername not in {
            "postgresql",
            "postgresql+psycopg2",
        }:
            raise RuntimeError(
                "Production requires a PostgreSQL DATABASE_URL."
            )

        if not all(
            (
                parsed_database_url.username,
                parsed_database_url.password,
                parsed_database_url.host,
                parsed_database_url.database,
            )
        ):
            raise RuntimeError(
                "Production DATABASE_URL must include a username, "
                "password, host and database name."
            )

        # An empty CORS list is permitted for same-origin deployments.
        # Wildcard origins are never permitted in production.
        origins = config.get("CORS_ALLOWED_ORIGINS")

        if not isinstance(origins, (list, tuple)):
            raise RuntimeError(
                "CORS_ALLOWED_ORIGINS must be a list of origins."
            )

        if any(
            not isinstance(origin, str)
            or not origin.strip()
            for origin in origins
        ):
            raise RuntimeError(
                "CORS_ALLOWED_ORIGINS contains an invalid origin."
            )

        if any("*" in origin for origin in origins):
            raise RuntimeError(
                "wildcard CORS origins are not permitted in production."
            )

        # Never allow Flask debug mode in production.
        config["DEBUG"] = False
