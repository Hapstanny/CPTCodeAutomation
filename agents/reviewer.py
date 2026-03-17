"""
Reviewer Agent - Reviews quality of extraction and processing outputs.
Uses reasoning model (o1-preview) for thorough quality assessment.
"""
import json
import logging
from typing import Optional, List

from agent_framework import ChatAgent, Executor, handler, WorkflowContext
from agent_framework.azure import AzureOpenAIChatClient
from azure.identity import AzureCliCredential

from models import (
    ExtractedFacts, ProcessingResult, ReviewResult, AgentFeedback,
    WorkflowState, ReviewerDecision
)
from prompts import REVIEWER_SYSTEM_PROMPT, REVIEWER_USER_PROMPT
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


class ReviewerAgent(Executor):
    """
    Agent responsible for reviewing the quality of extraction and processing outputs.
    Uses reasoning model (o1-preview) for thorough quality assessment.
    """
    
    def __init__(self, id: str = "reviewer"):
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
                name="Reviewer",
                instructions=REVIEWER_SYSTEM_PROMPT
            )
            logger.info("Reviewer agent initialized successfully")
        except Exception as e:
            logger.error(f"Failed to initialize Reviewer agent: {e}")
            raise
    
    def _parse_review_response(self, response: str, iteration: int) -> ReviewResult:
        """Parse the LLM response into ReviewResult model."""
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
            
            # Transform feedback structures
            if "extraction_feedback" in data:
                data["extraction_feedback"] = AgentFeedback(**data["extraction_feedback"])
            else:
                data["extraction_feedback"] = AgentFeedback(agent_name="NoteExtractor")
            
            if "processing_feedback" in data:
                data["processing_feedback"] = AgentFeedback(**data["processing_feedback"])
            else:
                data["processing_feedback"] = AgentFeedback(agent_name="NoteProcessing")
            
            # ALWAYS apply decision logic based on score and iteration
            # This ensures score >= 7 always results in ACCEPT, regardless of what the LLM returns
            score = data.get("quality_score", 0)
            if score >= config.workflow.quality_threshold:
                data["decision"] = ReviewerDecision.ACCEPT
                logger.info(f"Score {score} >= threshold {config.workflow.quality_threshold}, setting decision to ACCEPT")
            elif iteration > config.workflow.human_approval_after_iteration:
                data["decision"] = ReviewerDecision.ESCALATE_TO_HUMAN
                logger.info(f"Score {score} < threshold and iteration {iteration} > {config.workflow.human_approval_after_iteration}, setting decision to ESCALATE_TO_HUMAN")
            else:
                data["decision"] = ReviewerDecision.NEEDS_REVISION
                logger.info(f"Score {score} < threshold, iteration {iteration}, setting decision to NEEDS_REVISION")
            
            # Determine if human approval is needed
            if score < config.workflow.quality_threshold and iteration > config.workflow.human_approval_after_iteration:
                data["requires_human_approval"] = True
            else:
                data["requires_human_approval"] = False
            
            return ReviewResult(**data)
            
        except json.JSONDecodeError as e:
            logger.error(f"Failed to parse review response as JSON: {e}")
            logger.debug(f"Response was: {response}")
            return ReviewResult(
                quality_score=1.0,
                reasoning=f"Review parsing error: {str(e)}",
                gaps_identified=[f"Failed to parse review response: {str(e)}"],
                decision=ReviewerDecision.ESCALATE_TO_HUMAN,
                requires_human_approval=True
            )
        except Exception as e:
            logger.error(f"Failed to create ReviewResult: {e}")
            return ReviewResult(
                quality_score=1.0,
                reasoning=f"Model creation error: {str(e)}",
                gaps_identified=[f"Failed to create model: {str(e)}"],
                decision=ReviewerDecision.ESCALATE_TO_HUMAN,
                requires_human_approval=True
            )
    
    async def review(
        self,
        clinical_note: str,
        extraction_result: ExtractedFacts,
        processing_result: ProcessingResult,
        iteration: int,
        previous_feedback: Optional[List[str]] = None
    ) -> ReviewResult:
        """
        Review the quality of extraction and processing outputs.
        
        Args:
            clinical_note: Original clinical note
            extraction_result: Result from NoteExtractor
            processing_result: Result from NoteProcessing
            iteration: Current iteration number
            previous_feedback: Previous review feedback if any
            
        Returns:
            ReviewResult with quality assessment and decision
        """
        if self._agent is None:
            raise RuntimeError("Reviewer agent not initialized")
        
        # Build previous feedback section
        previous_feedback_section = ""
        if previous_feedback:
            previous_feedback_section = f"""
PREVIOUS REVIEW FEEDBACK (from prior iteration):
{chr(10).join(f'- {fb}' for fb in previous_feedback)}

Note: The agents have attempted to address this feedback. Evaluate if the issues were resolved.
"""
        
        prompt = REVIEWER_USER_PROMPT.format(
            iteration=iteration,
            clinical_note=clinical_note,
            extraction_result=extraction_result.model_dump_json(indent=2),
            processing_result=processing_result.model_dump_json(indent=2),
            previous_feedback_section=previous_feedback_section
        )
        
        logger.info(f"Running Reviewer for iteration {iteration}")
        
        try:
            result = await self._agent.run(prompt)
            
            # Extract the text content from the result using .text property
            response_text = result.text if hasattr(result, 'text') and result.text else str(result)
            
            review_result = self._parse_review_response(response_text, iteration)
            logger.info(f"Review completed: score={review_result.quality_score}, "
                       f"decision={review_result.decision}")
            
            return review_result
            
        except Exception as e:
            logger.error(f"Review failed: {e}")
            return ReviewResult(
                quality_score=1.0,
                reasoning=f"Review failed: {str(e)}",
                gaps_identified=[f"Review error: {str(e)}"],
                decision=ReviewerDecision.ESCALATE_TO_HUMAN,
                requires_human_approval=True
            )
    
    @handler
    async def process(self, state: WorkflowState, ctx: WorkflowContext) -> None:
        """
        Workflow handler for review.
        
        Args:
            state: Current workflow state
            ctx: Workflow context for sending messages
        """
        logger.info(f"Reviewer processing iteration {state.iteration}")
        
        if state.extraction_result is None or state.processing_result is None:
            logger.error("Missing extraction or processing result for review")
            await ctx.send_message(state)
            return
        
        # Gather previous feedback if any
        previous_feedback = None
        if state.iteration_history:
            last_iteration = state.iteration_history[-1]
            if "review_result" in last_iteration:
                prev_review = last_iteration["review_result"]
                previous_feedback = prev_review.get("gaps_identified", []) + prev_review.get("suggestions", [])
        
        # Perform review
        review_result = await self.review(
            clinical_note=state.clinical_note,
            extraction_result=state.extraction_result,
            processing_result=state.processing_result,
            iteration=state.iteration,
            previous_feedback=previous_feedback
        )
        
        # Update state
        state.review_result = review_result
        
        # Determine workflow status based on review decision
        if review_result.decision == ReviewerDecision.ACCEPT:
            state.workflow_status = "completed"
            state.human_approval_pending = False
        elif review_result.decision == ReviewerDecision.ESCALATE_TO_HUMAN:
            state.workflow_status = "awaiting_human_approval"
            state.human_approval_pending = True
        else:  # NEEDS_REVISION
            state.workflow_status = "in_progress"
            state.human_approval_pending = False
        
        # Store iteration history
        state.iteration_history.append({
            "iteration": state.iteration,
            "extraction_result": state.extraction_result.model_dump(),
            "processing_result": state.processing_result.model_dump(),
            "review_result": review_result.model_dump()
        })
        
        # Send updated state to next executor
        await ctx.send_message(state)


# Factory function for workflow builder
def create_reviewer_agent() -> ReviewerAgent:
    """Create and return a Reviewer agent instance."""
    return ReviewerAgent()
