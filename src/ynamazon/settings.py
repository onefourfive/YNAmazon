from typing import Literal, override

from pydantic import EmailStr, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from .exceptions import MissingAnthropicAPIKey, MissingOpenAIAPIKey


class SecretApiKey(SecretStr):
    """Secret API key."""

    @override
    def _display(self) -> str:
        """Masked secret API key."""
        if self._secret_value is None:  # pyright: ignore[reportUnnecessaryComparison]
            return "****empty****"
        return self._secret_value[:4] + "****" + self._secret_value[-4:]


class SecretBudgetId(SecretStr):
    """Secret Budget ID."""

    @override
    def _display(self) -> str:
        """Masked secret Budget ID."""
        if self._secret_value is None:  # pyright: ignore[reportUnnecessaryComparison]
            return "****empty****"
        return self._secret_value[:4] + "****" + self._secret_value[-4:]


class Settings(BaseSettings):
    """Settings configuration for project."""

    model_config: SettingsConfigDict = SettingsConfigDict(  # pyright: ignore[reportIncompatibleVariableOverride]
        env_file=".env",
        env_file_encoding="utf-8",
        env_prefix="",
        extra="ignore",
    )

    ynab_api_key: SecretApiKey
    ynab_budget_id: SecretBudgetId
    amazon_user: EmailStr
    amazon_password: SecretStr
    ai_provider: Literal["openai", "anthropic"] = "openai"
    openai_api_key: SecretApiKey | None = None
    openai_model: str = "gpt-4o-mini"
    anthropic_api_key: SecretApiKey | None = None
    anthropic_model: str = "claude-opus-5-5"

    # A YNAB transaction is an Amazon order charge when its bank import string (or its payee name, for a
    # transaction entered by hand) matches one of these case-insensitive regexes and none of the exclusions.
    # Set either one in .env as a JSON list.
    amazon_import_patterns: list[str] = [
        r"AMAZON MKTPL",
        r"AMZN MKTP",
        r"AMAZON\.COM",
        r"^AMAZON$",
    ]
    # Amazon charges that aren't orders in the order history, so can't be matched
    amazon_import_exclude_patterns: list[str] = [
        r"AMAZON PRIME",
        r"PRIME VIDEO",
        r"AMAZON TIPS",
        r"AMAZON WEB SERVICES",
        r"AWS\.AMAZON",
    ]
    ynab_use_markdown: bool = False
    use_ai_summarization: bool = False
    use_ai_categorization: bool = False
    suppress_partial_order_warning: bool = False

    @model_validator(mode="after")
    def validate_settings(self) -> "Settings":
        """Validate that the configured AI provider's API key is present when an AI feature is enabled."""
        if not (self.use_ai_summarization or self.use_ai_categorization):
            return self
        if self.ai_provider == "openai" and self.openai_api_key is None:
            raise MissingOpenAIAPIKey("OpenAI API key is required when AI features are enabled")
        if self.ai_provider == "anthropic" and self.anthropic_api_key is None:
            raise MissingAnthropicAPIKey(
                "Anthropic API key is required when AI features are enabled"
            )
        return self


settings = Settings()  # pyright: ignore[reportCallIssue]
