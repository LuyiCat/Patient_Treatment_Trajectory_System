from __future__ import annotations

import os
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT_DIR / "dataset"
PROCESSED_DIR = DATA_DIR / "processed"
VAR_DIR = ROOT_DIR / "var"
EXPORT_DIR = VAR_DIR / "exports"


class Settings:
    def __init__(self) -> None:
        VAR_DIR.mkdir(parents=True, exist_ok=True)
        EXPORT_DIR.mkdir(parents=True, exist_ok=True)
        self.app_name = "迹析 · 患者诊疗轨迹分析平台"
        self.api_prefix = "/api/v1"
        self.environment = os.getenv("APP_ENV", "development")
        self.database_url = os.getenv(
            "DATABASE_URL", f"sqlite:///{VAR_DIR / 'medtrace.db'}"
        )
        self.jwt_secret = os.getenv("JWT_SECRET", "dev-only-change-me-medtrace-2026")
        self.jwt_algorithm = os.getenv("JWT_ALGORITHM", "HS256")
        self.access_token_minutes = int(os.getenv("ACCESS_TOKEN_MINUTES", "480"))
        self.cursor_secret = os.getenv("CURSOR_SECRET", self.jwt_secret + "-cursor")
        self.policy_version = os.getenv("POLICY_VERSION", "policy-2026-12-17")
        self.source_version = os.getenv("SOURCE_VERSION", "mimic-iv-3.1-subset-v1")
        self.concept_version = os.getenv("CONCEPT_VERSION", "concepts-2026-12-17")
        self.etl_version = os.getenv("ETL_VERSION", "etl-v1.0.0")
        self.graph_version = os.getenv("GRAPH_VERSION", "graph-v1.0.0")
        self.redis_url = os.getenv("REDIS_URL", "")
        self.neo4j_uri = os.getenv("NEO4J_URI", "")
        self.neo4j_user = os.getenv("NEO4J_USER", "neo4j")
        self.neo4j_password = os.getenv("NEO4J_PASSWORD", "")
        self.llm_enabled = os.getenv("LLM_ENABLED", "false").lower() == "true"
        self.llm_base_url = os.getenv("LLM_BASE_URL", "")
        self.llm_api_key = os.getenv("LLM_API_KEY", "")
        self.llm_model = os.getenv("LLM_MODEL", "")
        self.seed_demo = os.getenv("SEED_DEMO", "true").lower() == "true"
        self.cors_origins = [
            item.strip()
            for item in os.getenv(
                "CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173"
            ).split(",")
            if item.strip()
        ]


settings = Settings()
