"""Gateway settings from environment variables."""

from pydantic import AnyHttpUrl, Field, PositiveFloat
from pydantic_settings import BaseSettings

DEFAULT_UPSTREAM_URL = "http://httpbin:8080"
DEFAULT_CONNECT_TIMEOUT_SECONDS = 2.0
DEFAULT_READ_TIMEOUT_SECONDS = 5.0
DEFAULT_WRITE_TIMEOUT_SECONDS = 5.0
DEFAULT_POOL_TIMEOUT_SECONDS = 2.0


class Settings(BaseSettings):
    """Upstream address and timeouts."""

    upstream_url: AnyHttpUrl = AnyHttpUrl(DEFAULT_UPSTREAM_URL)
    connect_timeout: PositiveFloat = Field(
        DEFAULT_CONNECT_TIMEOUT_SECONDS, description="Seconds to open a connection"
    )
    read_timeout: PositiveFloat = Field(
        DEFAULT_READ_TIMEOUT_SECONDS, description="Seconds to wait between received chunks"
    )
    write_timeout: PositiveFloat = Field(
        DEFAULT_WRITE_TIMEOUT_SECONDS, description="Seconds to send one chunk"
    )
    pool_timeout: PositiveFloat = Field(
        DEFAULT_POOL_TIMEOUT_SECONDS, description="Seconds to wait for a free pooled connection"
    )

    @property
    def upstream_base_url(self) -> str:
        return str(self.upstream_url).rstrip("/")
