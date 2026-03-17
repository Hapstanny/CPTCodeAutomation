"""
CPT Coding Workflow for DevUI visualization.
Sequential workflow: NoteExtractor → NoteProcessing → Reviewer

To run: devui ./devui_agents --port 8090
"""
from dotenv import load_dotenv
load_dotenv()

from typing import Never
from agent_framework import (
    WorkflowBuilder, 
    Executor, 
    handler, 
    WorkflowContext
)
from agent_framework.azure import AzureOpenAIChatClient
from azure.identity import DefaultAzureCredential
from pydantic import BaseModel, Field

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from prompts import (
    NOTE_EXTRACTOR_SYSTEM_PROMPT,
    NOTE_PROCESSING_SYSTEM_PROMPT,
    REVIEWER_SYSTEM_PROMPT
)
from config import config


# ============================================================================
# Data Models
# ============================================================================

class ClinicalNoteInput(BaseModel):
    """Input: Clinical note and billed codes."""
    clinical_note: str = Field(..., description="The clinical note text to analyze")
    billed_cpt_codes: str = Field(default="99213", description="Comma-separated CPT codes")


class ExtractionOutput(BaseModel):
    """Output from extraction step."""
    extracted_facts: str = Field(..., description="JSON of extracted facts")
    summary: str = Field(default="", description="Brief summary")


class ProcessingOutput(BaseModel):
    """Output from processing step."""
    processing_result: str = Field(..., description="JSON of processing result")
    discrepancy: str = Field(default="unknown", description="Discrepancy flag")
    confidence: float = Field(default=0.0)


class ReviewOutput(BaseModel):
    """Output from review step."""
    review_result: str = Field(..., description="JSON of review result")
    quality_score: float = Field(default=0.0)
    decision: str = Field(default="unknown")


class FinalResult(BaseModel):
    """Final workflow output."""
    status: str
    discrepancy_flag: str
    quality_score: float
    summary: str


# ============================================================================
# Executors
# ============================================================================

class ExtractorExecutor(Executor):
    """Extracts coding facts from clinical notes."""
    
    def __init__(self, id: str = "extractor"):
        super().__init__(id=id)
        credential = DefaultAzureCredential()
        self._client = AzureOpenAIChatClient(
            credential=credential,
            endpoint=config.azure_openai.endpoint,
            deployment_name=config.azure_openai.chat_deployment,
            api_version=config.azure_openai.api_version
        )
    
    @handler
    async def extract(self, input_data: ClinicalNoteInput, ctx: WorkflowContext[ExtractionOutput]) -> None:
        """Extract coding-relevant facts."""
        from agent_framework import ChatAgent
        
        agent = ChatAgent(
            chat_client=self._client,
            name="Extractor",
            instructions=NOTE_EXTRACTOR_SYSTEM_PROMPT
        )
        
        prompt = f"""Extract coding-relevant facts from this note.

CLINICAL NOTE:
{input_data.clinical_note}

BILLED CPT: {input_data.billed_cpt_codes}

Return JSON with: encounter_type, patient_status, problems_addressed, data_reviewed, 
management_risk, procedures, time, missing_information, red_flags_for_coder_review"""
        
        result = await agent.run(prompt)
        response = str(result.messages[-1].content) if result.messages else ""
        
        output = ExtractionOutput(
            extracted_facts=response,
            summary=f"Extracted from {len(input_data.clinical_note)} chars"
        )
        await ctx.send_message(output)


class ProcessorExecutor(Executor):
    """Processes facts for E/M compliance."""
    
    def __init__(self, id: str = "processor"):
        super().__init__(id=id)
        credential = DefaultAzureCredential()
        self._client = AzureOpenAIChatClient(
            credential=credential,
            endpoint=config.azure_openai.endpoint,
            deployment_name=config.azure_openai.reasoning_deployment,
            api_version=config.azure_openai.api_version
        )
    
    @handler
    async def process(self, extraction: ExtractionOutput, ctx: WorkflowContext[ProcessingOutput]) -> None:
        """Process extracted facts."""
        from agent_framework import ChatAgent
        
        agent = ChatAgent(
            chat_client=self._client,
            name="Processor",
            instructions=NOTE_PROCESSING_SYSTEM_PROMPT
        )
        
        prompt = f"""Process these extracted facts for E/M compliance.

EXTRACTED FACTS:
{extraction.extracted_facts}

Return JSON with: billed_codes, scope_applied, supported_method, supported_em_level_by_mdm,
discrepancy_flag, evidence, reasoning_summary, confidence, coder_actions"""
        
        result = await agent.run(prompt)
        response = str(result.messages[-1].content) if result.messages else ""
        
        # Parse discrepancy
        discrepancy = "unknown"
        for flag in ["undercoded", "overcoded", "matched"]:
            if flag in response.lower():
                discrepancy = flag
                break
        
        output = ProcessingOutput(
            processing_result=response,
            discrepancy=discrepancy,
            confidence=0.75
        )
        await ctx.send_message(output)


class ReviewerExecutor(Executor):
    """Reviews quality of analysis."""
    
    def __init__(self, id: str = "reviewer"):
        super().__init__(id=id)
        credential = DefaultAzureCredential()
        self._client = AzureOpenAIChatClient(
            credential=credential,
            endpoint=config.azure_openai.endpoint,
            deployment_name=config.azure_openai.reasoning_deployment,
            api_version=config.azure_openai.api_version
        )
    
    @handler
    async def review(self, processing: ProcessingOutput, ctx: WorkflowContext[ReviewOutput]) -> None:
        """Review processing quality."""
        from agent_framework import ChatAgent
        
        agent = ChatAgent(
            chat_client=self._client,
            name="Reviewer",
            instructions=REVIEWER_SYSTEM_PROMPT
        )
        
        prompt = f"""Review this CPT coding analysis quality.

PROCESSING RESULT:
{processing.processing_result}

Return JSON with: quality_score (1-10), reasoning, gaps_identified, suggestions, decision"""
        
        result = await agent.run(prompt)
        response = str(result.messages[-1].content) if result.messages else ""
        
        # Parse score
        import re
        score = 7.0
        match = re.search(r'"quality_score":\s*([\d.]+)', response)
        if match:
            try:
                score = float(match.group(1))
            except:
                pass
        
        decision = "accept" if score >= 7.0 else "needs_revision"
        
        output = ReviewOutput(
            review_result=response,
            quality_score=score,
            decision=decision
        )
        await ctx.send_message(output)


class FinalExecutor(Executor):
    """Generates final output."""
    
    def __init__(self, id: str = "final"):
        super().__init__(id=id)
    
    @handler
    async def finalize(self, review: ReviewOutput, ctx: WorkflowContext[Never, FinalResult]) -> None:
        """Generate final result."""
        output = FinalResult(
            status="completed",
            discrepancy_flag="See processing result",
            quality_score=review.quality_score,
            summary=f"Analysis completed with quality score {review.quality_score:.1f}. Decision: {review.decision}"
        )
        await ctx.yield_output(output)


# ============================================================================
# Build Workflow
# ============================================================================

def create_workflow():
    """Create the CPT coding workflow."""
    extractor = ExtractorExecutor(id="note_extractor")
    processor = ProcessorExecutor(id="note_processing")
    reviewer = ReviewerExecutor(id="reviewer")
    final = FinalExecutor(id="final_output")
    
    return (
        WorkflowBuilder(
            name="CPT-Code-Analyzer",
            description="Analyzes clinical notes for CPT coding compliance: Extraction → Processing → Review"
        )
        .set_start_executor(extractor)
        .add_edge(extractor, processor)
        .add_edge(processor, reviewer)
        .add_edge(reviewer, final)
        .build()
    )


# Export for DevUI discovery
workflow = create_workflow()
