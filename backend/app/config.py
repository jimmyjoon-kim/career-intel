from functools import lru_cache

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Placeholder secrets that ship in the repo; a token signed with one of these could be forged by anyone.
INSECURE_SECRETS = {"", "change-me", "change-me-in-production"}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://career:career@localhost:5432/career_intel"
    jwt_secret: str = "change-me-in-production"
    jwt_expiry_hours: int = 72
    cors_origins: str = "http://localhost:5173,http://localhost:8080"

    # Sign-up: open only while there are no accounts (the first account is admin) unless ALLOW_SIGNUP=true.
    allow_signup: bool = False
    # Invite-only sign-up: comma-separated codes; anyone with a valid code can create an account.
    invite_codes: str = ""
    # Peer collection reads LinkedIn through the owner's own signed-in browser. False = no requests are written, so the
    # hourly task finds nothing to do (press-only and user-contributed sources are unaffected).
    peer_collection: bool = True
    # API docs (/docs) are off by default because the API can be reachable from the internet.
    enable_docs: bool = False
    # Failed logins allowed per email (and 10x that overall) in 15 minutes before a temporary lock.
    login_max_failures: int = 5

    # Per-user daily limits on paid actions (rolling 24 hours). The administrator is exempt.
    quota_ask_per_day: int = 40
    quota_search_per_day: int = 15
    quota_locations_per_day: int = 6
    quota_role_added_per_day: int = 6

    # Comma-separated emails that become admins on sign-up (can import postings, reindex).
    admin_emails: str = ""

    # AI providers. Without keys the app runs in offline mode:
    # keyword tag extraction, hashing embeddings, extractive answers.
    anthropic_api_key: str = ""
    anthropic_model: str = "claude-sonnet-5-5"  # Ask and research
    # Model per job. "critical" = checker and analyst; falls back when the account cannot use it.
    model_bulk: str = "claude-haiku-5-5"
    model_critical: str = "claude-fable-5-1"
    model_critical_fallback: str = "claude-opus-5-5"
    # API spending cap: the agents stop when this month's spend reaches allowance x share.
    api_monthly_allowance_usd: float = 20.0
    budget_share: float = 0.5
    # Agent team
    inbox_dir: str = "/data/inbox"
    auto_approve_holders: bool = True  # screened peer batches join their group on arrival
    agents_enabled: bool = True
    # Search vectors: "ollama" (local model on this Mac), "voyage" (hosted), or "auto" = voyage if a key is set, else hashing.
    embedding_provider: str = "auto"
    ollama_url: str = "http://host.docker.internal:11434"
    ollama_embed_model: str = "snowflake-arctic-embed2"  # 1024 dimensions, same as the database column
    voyage_api_key: str = ""
    voyage_model: str = "voyage-3.5"
    embedding_dim: int = 1024
    # Rough token budget per Voyage request; keep low for accounts with small rate limits.
    voyage_max_batch_tokens: int = 8000

    rag_top_k: int = 8

    @model_validator(mode="after")
    def _refuse_default_secret(self):
        if self.jwt_secret.strip() in INSECURE_SECRETS:
            raise ValueError("JWT_SECRET is unset or still a placeholder. Set JWT_SECRET to a long random value "
                             "(for example `openssl rand -hex 20`) before starting the app.")
        return self

    @property
    def admin_email_set(self) -> set[str]:
        return {e.strip().lower() for e in self.admin_emails.split(",") if e.strip()}

    @property
    def monthly_cap_usd(self) -> float:
        return round(self.api_monthly_allowance_usd * self.budget_share, 2)

    @property
    def embedding_backend(self) -> str:
        if self.embedding_provider in ("ollama", "voyage", "hash"):
            return self.embedding_provider
        return "voyage" if self.voyage_api_key else "hash"

    @property
    def embedding_model_name(self) -> str:
        return {"ollama": f"ollama:{self.ollama_embed_model}", "voyage": self.voyage_model}.get(self.embedding_backend, "local-hash-v1")


@lru_cache
def get_settings() -> Settings:
    return Settings()
