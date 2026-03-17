"""
NoteProcessing Agent - Processes extracted facts to determine E/M coding compliance.
Uses reasoning model (o1-preview) for accurate compliance assessment.
"""
import json
import logging
from typing import Optional

from agent_framework import ChatAgent, Executor, handler, WorkflowContext
from agent_framework.azure import AzureOpenAIChatClient
from azure.identity import AzureCliCredential

from models import (
    ExtractedFacts, ProcessingResult, ProcessingEvidence, EvidenceItem,
    WorkflowState, BilledInfo, PolicyContext, MDMComplexity, DiscrepancyFlag,
    CodingReview, SuggestedCPTCode
)
from prompts import NOTE_PROCESSING_SYSTEM_PROMPT, NOTE_PROCESSING_USER_PROMPT, PROCESSING_REVISION_PROMPT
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


class NoteProcessingAgent(Executor):
    """
    Agent responsible for processing extracted facts and determining E/M coding compliance.
    Uses reasoning model (o1-preview) for accurate compliance assessment.
    """
    
    def __init__(self, id: str = "note_processing"):
        super().__init__(id=id)
        self._agent: Optional[ChatAgent] = None
        self._initialize_agent()
    
    def _initialize_agent(self) -> None:
        """Initialize the Azure OpenAI reasoning agent."""
        try:
            # Use ad_token_provider for Entra ID authentication
            chat_client = AzureOpenAIChatClient(
                ad_token_provider=_get_token,
                endpoint=config.azure_openai.endpoint,
                deployment_name=config.azure_openai.reasoning_deployment,
                api_version=config.azure_openai.api_version,
                timeout=600.0  # 10 minutes timeout for reasoning model
            )
            
            self._agent = ChatAgent(
                chat_client=chat_client,
                name="NoteProcessing",
                instructions=NOTE_PROCESSING_SYSTEM_PROMPT
            )
            logger.info("NoteProcessing agent initialized successfully")
        except Exception as e:
            logger.error(f"Failed to initialize NoteProcessing agent: {e}")
            raise
    
    def _parse_processing_response(self, response: str) -> ProcessingResult:
        """Parse the LLM response into ProcessingResult model."""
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
            
            # Transform evidence structure if needed
            if "evidence" in data:
                evidence_data = data["evidence"]
                transformed_evidence = ProcessingEvidence(
                    problems=[EvidenceItem(**item) for item in evidence_data.get("problems", [])],
                    data=[EvidenceItem(**item) for item in evidence_data.get("data", [])],
                    risk=[EvidenceItem(**item) for item in evidence_data.get("risk", [])],
                    time=[EvidenceItem(**item) for item in evidence_data.get("time", [])]
                )
                data["evidence"] = transformed_evidence
            
            # Convert string enums
            if "supported_em_level_by_mdm" in data:
                try:
                    data["supported_em_level_by_mdm"] = MDMComplexity(data["supported_em_level_by_mdm"])
                except ValueError:
                    data["supported_em_level_by_mdm"] = MDMComplexity.UNABLE_TO_DETERMINE
            
            if "discrepancy_flag" in data:
                try:
                    data["discrepancy_flag"] = DiscrepancyFlag(data["discrepancy_flag"])
                except ValueError:
                    data["discrepancy_flag"] = DiscrepancyFlag.UNABLE_TO_DETERMINE
            
            return ProcessingResult(**data)
            
        except json.JSONDecodeError as e:
            logger.error(f"Failed to parse processing response as JSON: {e}")
            logger.debug(f"Response was: {response}")
            return ProcessingResult(
                reasoning_summary=f"Processing parsing error: {str(e)}",
                risk_or_compliance_notes=[f"Failed to parse response: {str(e)}"]
            )
        except Exception as e:
            logger.error(f"Failed to create ProcessingResult: {e}")
            return ProcessingResult(
                reasoning_summary=f"Model creation error: {str(e)}",
                risk_or_compliance_notes=[f"Failed to create model: {str(e)}"]
            )
    
    async def process_facts(
        self,
        extracted_facts: ExtractedFacts,
        billed_info: BilledInfo,
        policy_context: Optional[PolicyContext] = None,
        revision_feedback: Optional[str] = None,
        previous_processing: Optional[ProcessingResult] = None
    ) -> ProcessingResult:
        """
        Process extracted facts to determine E/M coding compliance.
        
        Args:
            extracted_facts: Facts extracted by NoteExtractor
            billed_info: Information about billed codes
            policy_context: Optional policy context
            revision_feedback: Optional feedback from reviewer for revision
            previous_processing: Previous processing result if revising
            
        Returns:
            ProcessingResult with compliance assessment
        """
        if self._agent is None:
            raise RuntimeError("NoteProcessing agent not initialized")
        
        policy_ctx = policy_context or PolicyContext()
        
        # Determine if this is a revision or new processing
        if revision_feedback and previous_processing:
            prompt = PROCESSING_REVISION_PROMPT.format(
                extracted_facts=extracted_facts.model_dump_json(indent=2),
                previous_processing=previous_processing.model_dump_json(indent=2),
                reviewer_feedback=revision_feedback,
                issues_to_fix=revision_feedback
            )
        else:
            prompt = NOTE_PROCESSING_USER_PROMPT.format(
                extracted_facts=extracted_facts.model_dump_json(indent=2),
                billed_info=billed_info.model_dump_json(indent=2),
                policy_context=policy_ctx.model_dump_json(indent=2)
            )
        
        logger.info(f"Running NoteProcessing {'revision' if revision_feedback else 'analysis'}")
        
        try:
            result = await self._agent.run(prompt)
            
            # Extract the text content from the result using .text property
            response_text = result.text if hasattr(result, 'text') and result.text else str(result)
            
            processing_result = self._parse_processing_response(response_text)
            logger.info(f"Processing completed: discrepancy_flag={processing_result.discrepancy_flag}, "
                       f"confidence={processing_result.confidence}")
            
            return processing_result
            
        except Exception as e:
            logger.error(f"Processing failed: {e}")
            return ProcessingResult(
                reasoning_summary=f"Processing failed: {str(e)}",
                risk_or_compliance_notes=[f"Processing error: {str(e)}"]
            )
    
    @handler
    async def process(self, state: WorkflowState, ctx: WorkflowContext) -> None:
        """
        Workflow handler for processing.
        
        Args:
            state: Current workflow state
            ctx: Workflow context for sending messages
        """
        logger.info(f"NoteProcessing processing iteration {state.iteration}")
        
        if state.extraction_result is None:
            logger.error("No extraction result available for processing")
            await ctx.send_message(state)
            return
        
        # Check if this is a revision
        revision_feedback = None
        previous_processing = None
        
        if state.review_result and state.processing_result:
            if state.review_result.processing_feedback.requires_revision:
                revision_feedback = "\n".join(
                    state.review_result.processing_feedback.issues_found +
                    state.review_result.processing_feedback.suggestions
                )
                previous_processing = state.processing_result
        
        # Perform processing
        processing_result = await self.process_facts(
            extracted_facts=state.extraction_result,
            billed_info=state.billed_info,
            policy_context=state.policy_context,
            revision_feedback=revision_feedback,
            previous_processing=previous_processing
        )
        
        # Update state
        state.processing_result = processing_result
        
        # Send updated state to next executor
        await ctx.send_message(state)


# Factory function for workflow builder
def create_note_processing_agent() -> NoteProcessingAgent:
    """Create and return a NoteProcessing agent instance."""
    return NoteProcessingAgent()
