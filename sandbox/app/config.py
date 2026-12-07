from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

MAX_BYTES = 5 * 1024 * 1024
MAX_REQUEST_BYTES = 256 * 1024
MAX_SUBREQUESTS = 120
MAX_XHR = 8
QUEUE_TIMEOUT = 2


class Settings(BaseSettings):
    model_config = SettingsConfigDict(hide_input_in_errors=True)

    coranto_sandbox_token: SecretStr = SecretStr("")
    coranto_sandbox_max_concurrency: int = Field(2, ge=1, le=4)
