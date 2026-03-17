"""
Simple DevUI-compatible agent definitions for CPT Code Automation.
Uses directory-based discovery for Agent Framework DevUI CLI.

To run: devui ./devui_agents --port 8090
"""
from dotenv import load_dotenv
load_dotenv()

from agent_framework import ChatAgent
from agent_framework.azure import AzureOpenAIChatClient
from azure.identity import DefaultAzureCredential

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from prompts import NOTE_EXTRACTOR_SYSTEM_PROMPT
from config import config


def create_agent() -> ChatAgent:
    """Create the NoteExtractor agent."""
    credential = DefaultAzureCredential()
    chat_client = AzureOpenAIChatClient(
        credential=credential,
        endpoint=config.azure_openai.endpoint,
        deployment_name=config.azure_openai.chat_deployment,
        api_version=config.azure_openai.api_version
    )
    
    return ChatAgent(
        chat_client=chat_client,
        name="NoteExtractor",
        description="Extracts coding-relevant facts from clinical notes for CPT code analysis",
        instructions=NOTE_EXTRACTOR_SYSTEM_PROMPT
    )


# Export the agent for DevUI discovery
agent = create_agent()
