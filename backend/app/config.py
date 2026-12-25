from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    ENV: str = "local"                     # local | gcp | prod
    AUTO_INIT_SCHEMA: bool = True          # Auto-creates PG18 tables on startup in local/test

    # Auth & OCR feature flags (switch without code edits when promoting to PROD)
    OTP_MODE: str = "SIMPLE_TEST"          # SIMPLE_TEST | MSG91_DLT
    OCR_MODE: str = "MOCK_TEST"            # MOCK_TEST | VERTEX_AI

    # PostgreSQL 18 (Zero-Redis architecture)
    DB_HOST: str = "db"
    DB_PORT: int = 5432
    DB_NAME: str = "medsaar"
    DB_USER: str = "medsaar_app"
    DB_PASSWORD: str = "local_dev_password_123"
    DB_SSL: str = "disable"                # disable (local) | require (GCP Cloud SQL)

    # Zero-Trust Crypto & JWT
    HMAC_SECRET: str
    JWT_SECRET: str
    JWT_EXPIRY_MINUTES: int = 120
    AES_FALLBACK_KEY_HEX: str              # 64 hex chars (32 bytes AES-256 key)

    # GCP Resources (used when ENV=gcp/prod)
    GCP_PROJECT_ID: str = ""
    GCP_REGION: str = "asia-south1"
    GEMINI_MODEL: str = "gemini-3.5-flash-lite"
    GEMINI_LOCATION: str = "global"        # Use "global" for PayGo; "asia-south1" with Provisioned Throughput
    #GCS_REPORTS_BUCKET: str = ""
    KMS_PII_KEY_NAME: str = ""
    GCS_REPORTS_BUCKET: str = "medsaar-reports"
    INTERNAL_PURGE_SECRET: str = ""

    # ABDM V3 HIU settings
    ABDM_MODE: str = "SANDBOX"
    ABDM_HIU_ID: str = ""
    ABDM_CLIENT_ID: str = ""
    ABDM_CLIENT_SECRET: str = ""

    # PROD MSG91 / TRAI DLT (used only when OTP_MODE=MSG91_DLT)
    MSG91_AUTH_KEY: str = ""
    MSG91_DLT_TEMPLATE_ID: str = ""


settings = Settings()
