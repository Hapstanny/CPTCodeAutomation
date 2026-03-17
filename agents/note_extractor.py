"""
NoteExtractor Agent - Extracts coding-relevant facts from clinical notes.
Uses chat completion model for efficient extraction.
"""
import json
import logging
from typing import Optional

from agent_framework import ChatAgent, Executor, handler, WorkflowContext
from agent_framework.azure import AzureOpenAIChatClient
from azure.identity import AzureCliCredential

from models import ExtractedFacts, WorkflowState
from prompts import NOTE_EXTRACTOR_SYSTEM_PROMPT, NOTE_EXTRACTOR_USER_PROMPT, EXTRACTION_REVISION_PROMPT
from config import config

logger = logging.getLogger(__name__)

# Create a token provider for Entra ID authentication
_credential = AzureCliCredential(
    tenant_id=config.azure_openai.tenant_id,
    process_timeout=60
)

def _get_token() -> str:
    """Get Azure AD token for cognitive services."""
    token = _credential.get_token("https://cognitiveservices.azure.com/.default")
    return token.token


class NoteExtractorAgent(Executor):
    """
    Agent responsible for extracting coding-relevant facts from clinical notes.
    Uses chat completion model (gpt-4o) for efficient extraction.
    """
    
    def __init__(self, id: str = "note_extractor"):
        super().__init__(id=id)
        self._agent: Optional[ChatAgent] = None
        self._initialize_agent()
    
    def _initialize_agent(self) -> None:
        """Initialize the Azure OpenAI chat agent."""
        try:
            # Use ad_token_provider for Entra ID authentication
            chat_client = AzureOpenAIChatClient(
                ad_token_provider=_get_token,
                endpoint=config.azure_openai.endpoint,
                deployment_name=config.azure_openai.chat_deployment,
                api_version=config.azure_openai.api_version,
                timeout=300.0  # 5 minutes timeout for longer responses
            )
            
            self._agent = ChatAgent(
                chat_client=chat_client,
                name="NoteExtractor",
                instructions=NOTE_EXTRACTOR_SYSTEM_PROMPT
            )
            logger.info("NoteExtractor agent initialized successfully")
        except Exception as e:
            logger.error(f"Failed to initialize NoteExtractor agent: {e}")
            raise
    
    def _parse_extraction_response(self, response: str) -> ExtractedFacts:
        """Parse the LLM response into ExtractedFacts model."""
        try:
            # Clean up the response if it contains markdown code blocks
            cleaned_response = response.strip()
            if cleaned_response.startswith("```json"):
                cleaned_response = cleaned_response[7:]
            if cleaned_response.startswith("```"):
                cleaned_response = cleaned_response[3:]
            if cleaned_response.endswith("```"):
                cleaned_response = cleaned_response[:-3]
            
            data = json.loads(cleaned_response.strip())
            return ExtractedFacts(**data)
        except json.JSONDecodeError as e:
            logger.error(f"Failed to parse extraction response as JSON: {e}")
            logger.debug(f"Response was: {response}")
            # Return empty extraction with error flag
            return ExtractedFacts(
                missing_information=["Failed to parse extraction response"],
                red_flags_for_coder_review=[f"Extraction parsing error: {str(e)}"]
            )
        except Exception as e:
            logger.error(f"Failed to create ExtractedFacts: {e}")
            return ExtractedFacts(
                missing_information=["Failed to create extraction model"],
                red_flags_for_coder_review=[f"Model creation error: {str(e)}"]
            )
    
    async def extract(
        self,
        clinical_note: str,
        revision_feedback: Optional[str] = None,
        previous_extraction: Optional[ExtractedFacts] = None
    ) -> ExtractedFacts:
        """
        Extract coding-relevant facts from a clinical note.
        
        Args:
            clinical_note: The clinical note text to extract from
            revision_feedback: Optional feedback from reviewer for revision
            previous_extraction: Previous extraction result if revising
            
        Returns:
            ExtractedFacts model with all extracted information
        """
        if self._agent is None:
            raise RuntimeError("NoteExtractor agent not initialized")
        
        # Determine if this is a revision or new extraction
        if revision_feedback and previous_extraction:
            prompt = EXTRACTION_REVISION_PROMPT.format(
                clinical_note=clinical_note,
                previous_extraction=previous_extraction.model_dump_json(indent=2),
                reviewer_feedback=revision_feedback,
                issues_to_fix=revision_feedback
            )
        else:
            prompt = NOTE_EXTRACTOR_USER_PROMPT.format(clinical_note=clinical_note)
        
        logger.info(f"Running NoteExtractor {'revision' if revision_feedback else 'extraction'}")
        
        try:
            result = await self._agent.run(prompt)
            
            # Extract the text content from the result using .text property
            response_text = result.text if hasattr(result, 'text') and result.text else str(result)
            logger.debug(f"Response text (first 500 chars): {response_text[:500] if response_text else 'EMPTY'}")
            
            extraction = self._parse_extraction_response(response_text)
            logger.info(f"Extraction completed: {len(extraction.problems_addressed)} problems, "
                       f"{len(extraction.data_reviewed)} data items")
            
            return extraction
            
        except Exception as e:
            logger.error(f"Extraction failed: {e}")
            return ExtractedFacts(
                missing_information=["Extraction process failed"],
                red_flags_for_coder_review=[f"Extraction error: {str(e)}"]
            )
    
    @handler
    async def process(self, state: WorkflowState, ctx: WorkflowContext) -> None:
        """
        Workflow handler for extraction.
        
        Args:
            state: Current workflow state
            ctx: Workflow context for sending messages
        """
        logger.info(f"NoteExtractor processing iteration {state.iteration}")
        
        # Check if this is a revision
        revision_feedback = None
        previous_extraction = None
        
        if state.review_result and state.extraction_result:
            if state.review_result.extraction_feedback.requires_revision:
                revision_feedback = "\n".join(
                    state.review_result.extraction_feedback.issues_found +
                    state.review_result.extraction_feedback.suggestions
                )
                previous_extraction = state.extraction_result
        
        # Perform extraction
        extraction = await self.extract(
            clinical_note=state.clinical_note,
            revision_feedback=revision_feedback,
            previous_extraction=previous_extraction
        )
        
        # Update state
        state.extraction_result = extraction
        
        # Send updated state to next executor
        await ctx.send_message(state)


# Factory function for workflow builder
def create_note_extractor_agent() -> NoteExtractorAgent:
    """Create and return a NoteExtractor agent instance."""
    return NoteExtractorAgent()
