"""Validated environment configuration shared by Nexora services."""
from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "Nexora"
    database_url: str = Field(default="", repr=False)
    database_write_url: str = Field(default="", repr=False)
    demo_username: str = ""
    demo_password: str = Field(default="", repr=False)
    demo_password_hash: str = Field(default="", repr=False)
    api_signing_key: str = Field(default="", repr=False)
    demo_name: str = ""
    demo_employee_id: str = ""
    demo_department: str = ""
    session_idle_seconds: int = 1800
    openai_api_key: str = Field(default="", repr=False)
    groq_api_key: str = Field(default="", repr=False)
    groq_model: str = "openai/gpt-oss-20b"
    tavily_api_key: str = Field(default="", repr=False)
    smtp_email: str = Field(default="", repr=False)
    smtp_password: str = Field(default="", repr=False)
    smtp_server: str = "smtp.gmail.com"
    smtp_port: int = 587


@lru_cache
def get_settings() -> Settings:
    return Settings()
