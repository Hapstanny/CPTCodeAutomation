"""
DevUI Application for CPT Code Automation workflow.
Uses Agent Framework's built-in DevUI for workflow visualization.
"""
import os
import sys
from typing import Literal, Never

from dotenv import load_dotenv

# Load environment variables first
load_dotenv()

from agent_framework import (
    ChatAgent, 
    WorkflowBuilder, 
    Executor, 
    handler, 
    response_handler,
    WorkflowContext,
    Case,
    Default
)
from agent_framework.azure import AzureOpenAIChatClient
from azure.identity import DefaultAzureCredential
from pydantic import BaseModel, Field

try:
    from agent_framework.devui import serve, register_cleanup
    DEVUI_AVAILABLE = True
except ImportError as e:
    print(f"Warning: agent-framework-devui import failed: {e}")
    print("Install with: pip install agent-framework-devui --pre")
    DEVUI_AVAILABLE = False
except Exception as e:
    print(f"Warning: DevUI import error: {e}")
    DEVUI_AVAILABLE = False

from prompts import (
    NOTE_EXTRACTOR_SYSTEM_PROMPT,
    NOTE_PROCESSING_SYSTEM_PROMPT,
    REVIEWER_SYSTEM_PROMPT
)
from config import config


# ============================================================================
# Data Models for Workflow
# ============================================================================

class ClinicalNoteInput(BaseModel):
    """Input for the workflow."""
    clinical_note: str = Field(..., description="The clinical note text to analyze")
    billed_cpt_codes: str = Field(..., description="Comma-separated list of billed CPT codes")
    date_of_service: str = Field(default="", description="Date of service (optional)")


class ExtractedFactsOutput(BaseModel):
    """Output from extraction step."""
    extraction_json: str = Field(..., description="JSON string of extracted facts")
    problems_count: int = Field(default=0, description="Number of problems identified")
    data_items_count: int = Field(default=0, description="Number of data items identified")
    has_time_documented: bool = Field(default=False, description="Whether time is documented")


class ProcessingOutput(BaseModel):
    """Output from processing step."""
    processing_json: str = Field(..., description="JSON string of processing result")
    discrepancy_flag: str = Field(default="unknown", description="undercoded/matched/overcoded/unable_to_determine")
    mdm_level: str = Field(default="unknown", description="MDM complexity level")
    confidence: float = Field(default=0.0, description="Confidence score 0-1")


class ReviewOutput(BaseModel):
    """Output from review step."""
    review_json: str = Field(..., description="JSON string of review result")
    quality_score: float = Field(default=0.0, description="Quality score 1-10")
    decision: str = Field(default="unknown", description="accept/needs_revision/escalate_to_human")
    requires_human_approval: bool = Field(default=False)


class HumanApprovalRequest(BaseModel):
    """Request for human approval."""
    iteration: int = Field(..., description="Current iteration number")
    quality_score: float = Field(..., description="Reviewer's quality score")
    review_summary: str = Field(..., description="Summary of review findings")
    discrepancy_flag: str = Field(..., description="Current discrepancy assessment")
    extraction_summary: str = Field(..., description="Summary of extraction")
    processing_summary: str = Field(..., description="Summary of processing")


class HumanApprovalResponse(BaseModel):
    """Human's approval decision."""
    decision: Literal["accept", "reject_and_retry"] = Field(..., description="Human's decision")
    comments: str = Field(default="", description="Additional comments from human reviewer")


class FinalOutput(BaseModel):
    """Final workflow output."""
    status: str = Field(..., description="completed/failed")
    final_decision: str = Field(..., description="Final decision")
    discrepancy_flag: str = Field(..., description="Final discrepancy assessment")
    mdm_level: str = Field(..., description="Supported MDM level")
    confidence: float = Field(..., description="Final confidence")
    iterations: int = Field(..., description="Number of iterations")
    reasoning_summary: str = Field(..., description="Final reasoning")
    coder_actions: list[str] = Field(default_factory=list, description="Actions for coder")
    human_comments: str = Field(default="", description="Human reviewer comments")


# ============================================================================
# Workflow Executors
# ============================================================================

class NoteExtractorExecutor(Executor):
    """Executor for extracting facts from clinical notes."""
    
    def __init__(self, id: str = "note_extractor"):
        super().__init__(id=id)
        self._agent = self._create_agent()
    
    def _create_agent(self) -> ChatAgent:
        """Create the extraction agent."""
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
            instructions=NOTE_EXTRACTOR_SYSTEM_PROMPT
        )
    
    @handler
    async def extract(self, input_data: ClinicalNoteInput, ctx: WorkflowContext[ExtractedFactsOutput]) -> None:
        """Extract coding-relevant facts from the clinical note."""
        prompt = f"""Extract coding-relevant facts from this clinical note.

CLINICAL NOTE:
{input_data.clinical_note}

BILLED CPT CODES: {input_data.billed_cpt_codes}

Return a JSON object with encounter_type, patient_status, problems_addressed, data_reviewed, 
management_risk, procedures, time, missing_information, and red_flags_for_coder_review."""

        result = await self._agent.run(prompt)
        
        # Extract response text
        response_text = ""
        if hasattr(result, 'messages') and result.messages:
            for msg in result.messages:
                if hasattr(msg, 'content'):
                    response_text = msg.content
                    break
        
        # Parse to count items (simplified)
        problems_count = response_text.count('"problem"')
        data_count = response_text.count('"item"')
        has_time = '"total_minutes"' in response_text and '"total_minutes": 0' not in response_text
        
        output = ExtractedFactsOutput(
            extraction_json=response_text,
            problems_count=problems_count,
            data_items_count=data_count,
            has_time_documented=has_time
        )
        
        await ctx.send_message(output)


class NoteProcessingExecutor(Executor):
    """Executor for processing extracted facts."""
    
    def __init__(self, id: str = "note_processing"):
        super().__init__(id=id)
        self._agent = self._create_agent()
    
    def _create_agent(self) -> ChatAgent:
        """Create the processing agent."""
        credential = DefaultAzureCredential()
        chat_client = AzureOpenAIChatClient(
            credential=credential,
            endpoint=config.azure_openai.endpoint,
            deployment_name=config.azure_openai.reasoning_deployment,
            api_version=config.azure_openai.api_version
        )
        return ChatAgent(
            chat_client=chat_client,
            name="NoteProcessing",
            instructions=NOTE_PROCESSING_SYSTEM_PROMPT
        )
    
    @handler
    async def process(self, extraction: ExtractedFactsOutput, ctx: WorkflowContext[ProcessingOutput]) -> None:
        """Process extracted facts to determine E/M coding compliance."""
        prompt = f"""Process these extracted facts to determine E/M coding compliance.

EXTRACTED FACTS:
{extraction.extraction_json}

Analyze using 2021+ E/M guidelines and return a JSON object with:
- billed_codes, scope_applied, supported_method
- supported_em_family, supported_em_level_by_mdm, supported_em_level_by_time
- discrepancy_flag (undercoded/matched/overcoded/unable_to_determine)
- evidence (problems, data, risk, time with quotes)
- reasoning_summary, missing_information_preventing_higher_level
- risk_or_compliance_notes, confidence (0-1), coder_actions"""

        result = await self._agent.run(prompt)
        
        response_text = ""
        if hasattr(result, 'messages') and result.messages:
            for msg in result.messages:
                if hasattr(msg, 'content'):
                    response_text = msg.content
                    break
        
        # Parse key fields
        discrepancy = "unknown"
        for flag in ["undercoded", "overcoded", "matched", "unable_to_determine"]:
            if f'"{flag}"' in response_text.lower():
                discrepancy = flag
                break
        
        mdm_level = "unknown"
        for level in ["high", "moderate", "low", "straightforward"]:
            if f'"{level}"' in response_text.lower():
                mdm_level = level
                break
        
        # Extract confidence
        confidence = 0.0
        import re
        conf_match = re.search(r'"confidence":\s*([\d.]+)', response_text)
        if conf_match:
            try:
                confidence = float(conf_match.group(1))
            except ValueError:
                pass
        
        output = ProcessingOutput(
            processing_json=response_text,
            discrepancy_flag=discrepancy,
            mdm_level=mdm_level,
            confidence=confidence
        )
        
        await ctx.send_message(output)


class ReviewerExecutor(Executor):
    """Executor for reviewing extraction and processing quality."""
    
    def __init__(self, id: str = "reviewer"):
        super().__init__(id=id)
        self._agent = self._create_agent()
        self._iteration = 0
    
    def _create_agent(self) -> ChatAgent:
        """Create the reviewer agent."""
        credential = DefaultAzureCredential()
        chat_client = AzureOpenAIChatClient(
            credential=credential,
            endpoint=config.azure_openai.endpoint,
            deployment_name=config.azure_openai.reasoning_deployment,
            api_version=config.azure_openai.api_version
        )
        return ChatAgent(
            chat_client=chat_client,
            name="Reviewer",
            instructions=REVIEWER_SYSTEM_PROMPT
        )
    
    @handler
    async def review(self, processing: ProcessingOutput, ctx: WorkflowContext[ReviewOutput]) -> None:
        """Review the quality of extraction and processing."""
        self._iteration += 1
        
        prompt = f"""Review the quality of this CPT coding analysis.

ITERATION: {self._iteration}

PROCESSING RESULT:
{processing.processing_json}

Evaluate completeness, accuracy, and evidence alignment.
Return a JSON object with:
- quality_score (1-10), reasoning
- gaps_identified, suggestions
- extraction_feedback (agent_name, issues_found, suggestions, requires_revision)
- processing_feedback (agent_name, issues_found, suggestions, requires_revision)
- decision (accept if score>=7, needs_revision if score<7 and iteration==1, escalate_to_human if score<7 and iteration>1)
- requires_human_approval (true if score<7 and iteration>1)"""

        result = await self._agent.run(prompt)
        
        response_text = ""
        if hasattr(result, 'messages') and result.messages:
            for msg in result.messages:
                if hasattr(msg, 'content'):
                    response_text = msg.content
                    break
        
        # Parse key fields
        import re
        score = 0.0
        score_match = re.search(r'"quality_score":\s*([\d.]+)', response_text)
        if score_match:
            try:
                score = float(score_match.group(1))
            except ValueError:
                pass
        
        decision = "unknown"
        for d in ["accept", "needs_revision", "escalate_to_human"]:
            if f'"{d}"' in response_text:
                decision = d
                break
        
        # Determine if human approval needed
        requires_human = score < config.workflow.quality_threshold and self._iteration > 1
        
        output = ReviewOutput(
            review_json=response_text,
            quality_score=score,
            decision=decision,
            requires_human_approval=requires_human
        )
        
        await ctx.send_message(output)


class HumanApprovalExecutor(Executor):
    """Executor for human-in-the-loop approval."""
    
    def __init__(self, id: str = "human_approval"):
        super().__init__(id=id)
    
    @handler
    async def request_approval(self, review: ReviewOutput, ctx: WorkflowContext[HumanApprovalResponse]) -> None:
        """Request human approval when needed."""
        # Create approval request
        request = HumanApprovalRequest(
            iteration=1,  # Will be updated dynamically
            quality_score=review.quality_score,
            review_summary=f"Quality score: {review.quality_score}, Decision: {review.decision}",
            discrepancy_flag="See processing output",
            extraction_summary="See extraction output",
            processing_summary="See processing output"
        )
        
        # Request human input through DevUI
        await ctx.request_info(
            request_data=request,
            response_type=HumanApprovalResponse
        )
    
    @response_handler
    async def handle_approval(
        self, 
        request: HumanApprovalRequest, 
        response: HumanApprovalResponse, 
        ctx: WorkflowContext[HumanApprovalResponse]
    ) -> None:
        """Handle human's approval response."""
        await ctx.send_message(response)


class FinalOutputExecutor(Executor):
    """Executor for generating final output."""
    
    def __init__(self, id: str = "final_output"):
        super().__init__(id=id)
    
    @handler
    async def finalize_accepted(self, review: ReviewOutput, ctx: WorkflowContext[Never, FinalOutput]) -> None:
        """Generate final output for accepted workflow."""
        output = FinalOutput(
            status="completed",
            final_decision="accepted",
            discrepancy_flag="See processing result",
            mdm_level="See processing result",
            confidence=0.0,
            iterations=1,
            reasoning_summary=f"Workflow completed with quality score {review.quality_score}",
            coder_actions=["Review final output", "Validate with payer policies"],
            human_comments=""
        )
        await ctx.yield_output(output)
    
    @handler
    async def finalize_human_approved(self, approval: HumanApprovalResponse, ctx: WorkflowContext[Never, FinalOutput]) -> None:
        """Generate final output after human approval."""
        output = FinalOutput(
            status="completed",
            final_decision="human_approved" if approval.decision == "accept" else "rejected",
            discrepancy_flag="See processing result",
            mdm_level="See processing result",
            confidence=0.0,
            iterations=1,
            reasoning_summary=f"Workflow completed with human decision: {approval.decision}",
            coder_actions=["Review human comments", "Validate final assessment"],
            human_comments=approval.comments
        )
        await ctx.yield_output(output)


# ============================================================================
# Build Workflow
# ============================================================================

def create_cpt_workflow():
    """Create the CPT coding workflow with DevUI visualization."""
    
    # Create executors
    extractor = NoteExtractorExecutor(id="note_extractor")
    processor = NoteProcessingExecutor(id="note_processing")
    reviewer = ReviewerExecutor(id="reviewer")
    human_approval = HumanApprovalExecutor(id="human_approval")
    final_output = FinalOutputExecutor(id="final_output")
    
    # Build workflow with branching
    workflow = (
        WorkflowBuilder(
            name="CPT Code Analyzer",
            description="Analyzes clinical notes for CPT coding compliance using NoteExtractor → NoteProcessing → Reviewer agents with human-in-loop approval"
        )
        .set_start_executor(extractor)
        .add_edge(extractor, processor)
        .add_edge(processor, reviewer)
        # Branching based on review decision
        .add_switch_case_edge_group(
            reviewer,
            [
                # Accept: go to final output
                Case(
                    condition=lambda r: r.decision == "accept" or r.quality_score >= 7.0,
                    target=final_output
                ),
                # Needs human approval: go to human approval
                Case(
                    condition=lambda r: r.requires_human_approval,
                    target=human_approval
                ),
                # Default: needs revision - loop back (simplified: go to final for now)
                Default(target=final_output)
            ]
        )
        .add_edge(human_approval, final_output)
        .build()
    )
    
    return workflow


# ============================================================================
# Main Application
# ============================================================================

def main():
    """Launch DevUI with the CPT coding workflow."""
    if not DEVUI_AVAILABLE:
        print("ERROR: agent-framework-devui is not installed.")
        print("Please install it with: pip install agent-framework-devui --pre")
        print("\nAlternatively, run the Streamlit app: streamlit run app.py")
        sys.exit(1)
    
    print("Starting CPT Code Automation DevUI...")
    print("=" * 60)
    
    # Create workflow
    workflow = create_cpt_workflow()
    
    # Create a simple standalone agent for testing
    credential = DefaultAzureCredential()
    chat_client = AzureOpenAIChatClient(
        credential=credential,
        endpoint=config.azure_openai.endpoint,
        deployment_name=config.azure_openai.chat_deployment,
        api_version=config.azure_openai.api_version
    )
    
    # Simple chat agent for quick queries
    simple_agent = ChatAgent(
        chat_client=chat_client,
        name="CPT-Coding-Assistant",
        description="Quick assistant for CPT coding questions",
        instructions="""You are a helpful assistant for CPT coding questions.
You can answer questions about:
- E/M coding guidelines (2021+)
- MDM complexity levels
- Time-based billing
- Office/outpatient codes 99202-99215
Keep answers concise and coder-focused."""
    )
    
    print(f"Workflow: {workflow.name}")
    print(f"Agent: {simple_agent.name}")
    print("=" * 60)
    
    # Register cleanup
    register_cleanup(workflow, credential.close)
    
    # Launch DevUI
    serve(
        entities=[workflow, simple_agent],
        port=8090,
        auto_open=True
    )


if __name__ == "__main__":
    main()
