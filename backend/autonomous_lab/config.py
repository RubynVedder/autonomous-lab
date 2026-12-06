from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]


def _pg_url() -> str:
    pw_file = ROOT / "secrets" / "pg_password"
    pw = pw_file.read_text().strip() if pw_file.exists() else "al"
    return f"postgresql+psycopg://al:{pw}@127.0.0.1:55432/autonomous_lab"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="AL_", env_file=ROOT / ".env", extra="ignore")

    database_url: str = ""
    redis_url: str = "redis://127.0.0.1:56379/0"
    ollama_url: str = "http://127.0.0.1:11434"
    api_host: str = "127.0.0.1"
    api_port: int = 8900
    # Optionales Zugriffstoken. Leer = kein Token (nur sicher auf Loopback). Ist es gesetzt, verlangt
    # jede /api-Anfrage (außer /api/health) 'Authorization: Bearer <token>'. Setzen per AL_API_TOKEN.
    api_token: str = ""
    # Rate-Limit je Agent: höchstens so viele Werkzeugausführungen pro Zeitfenster (gegen Flooding).
    tool_rate_max: int = 30
    tool_rate_window_s: float = 60.0
    # GPU: wie viele Modellaufrufe gleichzeitig. 1 = sicher für eine RTX 3090.
    scheduler_concurrency: int = 1
    scheduler_default_timeout_s: float = 300.0
    # Kein Modell darf mehr VRAM brauchen (Bytes, laut Ollama-Größe). 0 = keine Prüfung.
    max_model_bytes: int = 23_000_000_000
    data_dir: Path = ROOT / "data"
    # Container-Runtime für Lab-Container: auto (gVisor wenn installiert), runc oder runsc
    container_runtime: str = "auto"
    # AppArmor-Profil für Lab-Container: auto (eigenes Profil, wenn ladbar; sonst docker-default),
    # docker-default oder autonomous-lab-agent. Das eigene Profil installiert scripts/apparmor/install.sh.
    apparmor_profile: str = "auto"

    def db_url(self) -> str:
        return self.database_url or _pg_url()


@lru_cache
def get_settings() -> Settings:
    return Settings()
