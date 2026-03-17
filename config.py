"""
Configuration settings for CPT Code Automation system.
"""
import os
from dataclasses import dataclass, field
from typing import Optional
from dotenv import load_dotenv, dotenv_values

# Load .env file values - these will override system environment variables
_env_values = dotenv_values()
load_dotenv(override=True)  # override=True ensures .env takes precedence

def _get_env(key: str, default: str = "") -> str:
    """Get env var, prioritizing .env file over system env."""
    return _env_values.get(key, os.getenv(key, default))


@dataclass
class AzureOpenAIConfig:
    """Azure OpenAI configuration."""
    endpoint: str = field(default_factory=lambda: _get_env("AZURE_OPENAI_ENDPOINT", ""))
    api_key: Optional[str] = field(default_factory=lambda: _get_env("AZURE_OPENAI_API_KEY") or None)
    api_version: str = field(default_factory=lambda: _get_env("AZURE_OPENAI_API_VERSION", "2024-08-01-preview"))
    tenant_id: Optional[str] = field(default_factory=lambda: _get_env("AZURE_TENANT_ID") or None)
    
    # Model deployments - SDK expects _NAME suffix
    chat_deployment: str = field(default_factory=lambda: os.getenv("AZURE_OPENAI_CHAT_DEPLOYMENT_NAME", os.getenv("AZURE_OPENAI_CHAT_DEPLOYMENT", "gpt-4o")))
    reasoning_deployment: str = field(default_factory=lambda: os.getenv("AZURE_OPENAI_REASONING_DEPLOYMENT_NAME", os.getenv("AZURE_OPENAI_REASONING_DEPLOYMENT", "o1-preview")))


@dataclass
class WorkflowConfig:
    """Workflow configuration settings."""
    max_iterations: int = 3
    quality_threshold: float = 7.0
    human_approval_after_iteration: int = 1
    require_human_approval_on_low_score: bool = True


@dataclass
class AppConfig:
    """Main application configuration."""
    azure_openai: AzureOpenAIConfig = field(default_factory=AzureOpenAIConfig)
    workflow: WorkflowConfig = field(default_factory=WorkflowConfig)
    debug_mode: bool = field(default_factory=lambda: os.getenv("DEBUG_MODE", "false").lower() == "true")


# Global configuration instance
config = AppConfig()
