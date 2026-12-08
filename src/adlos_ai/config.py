"""Configuration management using pydantic-settings and OS-native platformdirs."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from platformdirs import user_config_dir
from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

APP_NAME = "adlos-ai"
APP_AUTHOR = "adlos"


def default_state_file() -> Path:
    """Return the OS-appropriate default path for state.json."""
    return Path(user_config_dir(APP_NAME, APP_AUTHOR)) / "state.json"


class Settings(BaseSettings):
    """Application settings loaded from environment variables and optional .env file."""

    model_config = SettingsConfigDict(
        env_prefix="ADLOS_AI_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # Adlos / PocketBase Relay
    relay_url: str = Field(
        default="https://your-pocketbase.example.com",
        description="Base URL of the PocketBase relay server.",
    )
    bot_name: str = Field(
        default="Adlos AI",
        description="Display name shown in Adlos Messenger.",
    )
    bot_id: str | None = Field(
        default=None,
        description="Optional fixed bot contact ID. Auto-generated and persisted if omitted.",
    )
    poll_interval_seconds: float = Field(
        default=3.0,
        ge=0.5,
        le=300.0,
        description="Polling fallback interval in seconds.",
    )

    # LLM Backend
    llm_backend: Literal["ollama", "openai"] = Field(
        default="ollama",
        description="Active LLM backend ('ollama' or 'openai').",
    )
    llm_model: str = Field(
        default="llama3.2",
        description="Default model name for chat completions.",
    )
    ollama_base_url: str = Field(
        default="http://localhost:11434",
        description="Base URL for native Ollama API.",
    )
    openai_base_url: str = Field(
        default="http://localhost:1234/v1",
        description="Base URL for OpenAI-compatible API (LM Studio, vLLM, LocalAI, OpenWebUI).",
    )
    openai_api_key: str = Field(
        default="not-needed",
        description="API key for OpenAI-compatible backend.",
    )
    llm_timeout_seconds: float = Field(
        default=180.0,
        ge=5.0,
        le=3600.0,
        description="HTTP timeout for LLM inference requests.",
    )
    max_history_messages: int = Field(
        default=20,
        ge=0,
        le=200,
        description="Maximum number of non-system messages retained per room.",
    )
    system_prompt: str = Field(
        default=(
            "You are Adlos AI, a helpful private AI assistant running locally. "
            "Answer concisely and clearly."
        ),
        description="Default system prompt for conversations.",
    )

    # Voice / Audio transcription (optional)
    whisper_mode: Literal["disabled", "api", "local"] = Field(
        default="disabled",
        description="Voice transcription mode: 'disabled', 'api', or 'local' (faster-whisper).",
    )
    whisper_api_url: str = Field(
        default="http://localhost:8000/v1/audio/transcriptions",
        description="OpenAI-compatible Whisper transcription endpoint.",
    )
    whisper_api_key: str = Field(
        default="",
        description="Optional Bearer token for the Whisper API.",
    )
    whisper_model: str = Field(
        default="whisper-1",
        description="Model name sent to the Whisper API.",
    )
    whisper_local_model: str = Field(
        default="base",
        description="Model size/name for local faster-whisper.",
    )
    whisper_local_device: str = Field(
        default="auto",
        description="Device for faster-whisper ('auto', 'cpu', 'cuda').",
    )
    whisper_local_compute_type: str = Field(
        default="int8",
        description="Compute type for faster-whisper (e.g., 'int8', 'float16').",
    )

    # Storage & Logging
    state_file: Path = Field(
        default_factory=default_state_file,
        description="Path to persistent bot state JSON file.",
    )
    log_level: str = Field(
        default="INFO",
        description="Logging level (DEBUG, INFO, WARNING, ERROR).",
    )

    @field_validator("relay_url", "ollama_base_url", "openai_base_url", mode="before")
    @classmethod
    def _strip_trailing_slash(cls, value: str) -> str:
        if isinstance(value, str):
            return value.strip().rstrip("/")
        return value
