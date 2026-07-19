from typing import Annotated

from pydantic import field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "M2C AWS Agent"
    app_version: str = "0.2.0"
    allowed_origins: Annotated[list[str], NoDecode] = ["http://localhost:3000"]

    # LLM (Anthropic tool-use loop).
    anthropic_api_key: str | None = None
    anthropic_model: str = "claude-sonnet-5"
    max_agent_steps: int = 6
    max_tokens: int = 2048

    # Master execution switch. Reads auto-run and writes run (on confirm) only when enabled.
    execution_enabled: bool = True

    # AWS credentials + region for boto3 (loaded from .env for now). Empty values fall back
    # to boto3's default credential chain.
    aws_region: str = "eu-north-1"
    aws_access_key_id: str | None = None
    aws_secret_access_key: str | None = None
    aws_session_token: str | None = None

    # Account default parameters for local/testing mode. In production these come from
    # core-api per connection; here they let you test the {{default.*}} token flow from .env.
    default_vpc: str | None = None
    default_subnet: str | None = None
    default_ami: str | None = None
    default_instance_type: str | None = None

    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    @field_validator("allowed_origins", mode="before")
    @classmethod
    def parse_origins(cls, value: str | list[str]) -> list[str]:
        if isinstance(value, str):
            return [item.strip() for item in value.split(",") if item.strip()]
        return value

    def aws_credentials(self) -> dict[str, str]:
        """Non-empty boto3 credential kwargs from settings (may be empty -> default chain)."""
        creds = {
            "aws_access_key_id": self.aws_access_key_id,
            "aws_secret_access_key": self.aws_secret_access_key,
            "aws_session_token": self.aws_session_token,
        }
        return {k: v for k, v in creds.items() if v}

    def default_parameters(self) -> dict[str, str]:
        """Non-empty account defaults, keyed for {{default.<key>}} tokens."""
        mapping = {
            "region": self.aws_region,
            "vpc": self.default_vpc,
            "subnet": self.default_subnet,
            "ami": self.default_ami,
            "instance_type": self.default_instance_type,
        }
        return {k: v for k, v in mapping.items() if v}


settings = Settings()
