"""Settings: defaults here, overrides from environment variables or the git-ignored `.env` in the project root."""
import os
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load_env_file():
    env = ROOT / '.env'
    if env.exists():
        for line in env.read_text().splitlines():
            if '=' in line and not line.lstrip().startswith('#'):
                key, value = line.split('=', 1)
                os.environ.setdefault(key.strip(), value.strip())


_load_env_file()


def _get(name, default, cast=str):
    value = os.environ.get(name)
    return default if value in (None, '') else cast(value)


@dataclass(frozen=True)
class Settings:
    db_dsn: str = _get('TWIN_DB_DSN', '')
    robot_id: str = _get('TWIN_ROBOT_ID', 'm20id25-01')
    robot_name: str = _get('TWIN_ROBOT_NAME', 'FANUC M-20iD/25')
    # The simulator is off in the product; tests (and a showroom without a robot, if ever wanted) set this to 1 and
    # connect to the address "simulator".
    allow_simulator: bool = _get('TWIN_ALLOW_SIMULATOR', '0') == '1'
    sample_hz: float = _get('TWIN_SAMPLE_HZ', 100.0, float)   # simulator rate
    live_poll_hz: float = _get('TWIN_LIVE_POLL_HZ', 5.0, float)  # HTTP/FTP position polling (SNPX will be faster)
    ftp_user: str = _get('TWIN_FTP_USER', 'anonymous')
    ftp_password: str = _get('TWIN_FTP_PASSWORD', '')
    ui_hz: float = _get('TWIN_UI_HZ', 30.0, float)            # samples per second pushed to each browser
    buffer_seconds: int = _get('TWIN_BUFFER_SECONDS', 600, int)  # in-memory history for late joiners / charts
    raw_retention_days: int = _get('TWIN_RAW_RETENTION_DAYS', 14, int)
    host: str = _get('TWIN_HOST', '127.0.0.1')
    port: int = _get('TWIN_PORT', 8090, int)


settings = Settings()
