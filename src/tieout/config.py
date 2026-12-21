"""Settings loaded from the environment / .env (never commit .env)."""

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = REPO_ROOT / "data"
RAW_DIR = DATA_DIR / "raw"
DERIVED_DIR = DATA_DIR / "derived"
EVALS_DIR = REPO_ROOT / "evals"
CONFIGS_DIR = REPO_ROOT / "configs"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=REPO_ROOT / ".env", extra="ignore")

    database_url: str = "postgresql+psycopg://tieout:tieout@localhost:5432/tieout"
    anthropic_api_key: str | None = None
    openai_api_key: str | None = None
    sec_user_agent: str | None = None
    # ADR 0041: no live EDGAR polling until the user approves it; until then the poller
    # reads submissions JSON from edgar_fixture_dir (CIK##########.json files).
    edgar_live: bool = False
    edgar_fixture_dir: str | None = None
    # Automatic change reports for new filings: paid parts stay off until approved.
    report_explain: str = "none"  # none | plain | agent
    report_risk: bool = False  # risk-factor lines (embeddings + Haiku classification)
    default_index_version: str = "struct-v1"
    # ADR 0044: signs the demo role cookie; unset → public role only.
    session_secret: str | None = None
    cookie_secure: bool = False  # True behind HTTPS
    # POST /ask limits (BRIEF › Security; ADR 0046 guardrail)
    ask_config: str = "configs/facts_verifier_final.yaml"  # mode "plain" (the default)
    ask_agent_config: str = "configs/chat_agent.yaml"  # mode "agent" (ADR 0059)
    ask_max_chars: int = 1000
    ask_rate_per_min: float = 10.0
    ask_burst: int = 5
    ask_max_tokens: int = 120_000
    # MCP server (ADR 0056): "<sha256 of key>:<role>,…"; no entry → the server refuses to start
    mcp_api_keys: str | None = None
    mcp_rate_per_min: float = 30.0  # searches (each one embeds the query)
    mcp_burst: int = 10
    guard_advice: bool = True
    ask_cache: bool = True
    # local labelling page for the stage-4 sheets (api/labels.py); never in Docker
    label_ui: bool = False
    # Tracing (obs/trace.py): off unless both keys are set; host per OPEN_QUESTIONS #35
    langfuse_public_key: str | None = None
    langfuse_secret_key: str | None = None
    langfuse_host: str | None = None  # used when no index version is active

    generation_model: str = "claude-haiku-5-5"
    judge_model: str = "claude-sonnet-5-5"
    embedding_model: str = "text-embedding-3-small"


@lru_cache
def get_settings() -> Settings:
    return Settings()
