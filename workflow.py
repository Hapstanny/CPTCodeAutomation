"""
Workflow orchestration for CPT Code Automation.
Implements sequential workflow with human-in-loop and iterative feedback.
"""
import asyncio
import logging
from typing import Optional, Callable, Awaitable
from dataclasses import dataclass, field
from datetime import datetime

from agent_framework import WorkflowBuilder, Executor, handler, WorkflowContext

from models import (
    WorkflowState, BilledInfo, PolicyContext,
    HumanApprovalRequest, HumanApprovalResponse,
    ReviewerDecision
)
from agents import (
    create_note_extractor_agent,
    create_note_processing_agent,
    create_reviewer_agent
)
from config import config

logger = logging.getLogger(__name__)


@dataclass
class WorkflowEvent:
    """Event emitted during workflow execution."""
    timestamp: datetime = field(default_factory=datetime.now)
    event_type: str = ""
    agent_name: str = ""
    iteration: int = 0
    message: str = ""
    data: dict = field(default_factory=dict)


class CPTCodingWorkflow:
    """
    Orchestrates the CPT coding analysis workflow with three agents:
    1. NoteExtractor - Extracts coding-relevant facts
    2. NoteProcessing - Determines E/M coding compliance
    3. Reviewer - Reviews quality and provides feedback
    
    Supports:
    - Sequential agent execution
    - Iterative feedback loops
    - Human-in-loop approval
    - Event callbacks for GUI visualization
    """
    
    def __init__(
        self,
        on_event: Optional[Callable[[WorkflowEvent], Awaitable[None]]] = None,
        on_human_approval_needed: Optional[Callable[[HumanApprovalRequest], Awaitable[HumanApprovalResponse]]] = None
    ):
        """
        Initialize the workflow.
        
        Args:
            on_event: Callback for workflow events (for GUI updates)
            on_human_approval_needed: Callback when human approval is required
        """
        self.on_event = on_event
        self.on_human_approval_needed = on_human_approval_needed
        
        # Initialize agents
        self.extractor = create_note_extractor_agent()
        self.processor = create_note_processing_agent()
        self.reviewer = create_reviewer_agent()
        
        logger.info("CPTCodingWorkflow initialized")
    
    async def _emit_event(
        self,
        event_type: str,
        agent_name: str,
        iteration: int,
        message: str,
        data: Optional[dict] = None
    ) -> None:
        """Emit a workflow event."""
        event = WorkflowEvent(
            event_type=event_type,
            agent_name=agent_name,
            iteration=iteration,
            message=message,
            data=data or {}
        )
        
        logger.info(f"[{event_type}] {agent_name}: {message}")
        
        if self.on_event:
            await self.on_event(event)
    
    async def _request_human_approval(self, state: WorkflowState) -> HumanApprovalResponse:
        """Request human approval for the current state."""
        if not self.on_human_approval_needed:
            # Default to accept if no callback provided
            logger.warning("No human approval callback provided, auto-accepting")
            return HumanApprovalResponse(decision="accept", comments="Auto-accepted (no callback)")
        
        request = HumanApprovalRequest(
            iteration=state.iteration,
            reviewer_score=state.review_result.quality_score if state.review_result else 0,
            reviewer_feedback=state.review_result.reasoning if state.review_result else "",
            extraction_result=state.extraction_result,
            processing_result=state.processing_result
        )
        
        await self._emit_event(
            "human_approval_requested",
            "Workflow",
            state.iteration,
            f"Human approval requested (score: {request.reviewer_score:.1f})",
            {"request": request.model_dump()}
        )
        
        return await self.on_human_approval_needed(request)
    
    async def run(
        self,
        clinical_note: str,
        billed_info: Optional[BilledInfo] = None,
        policy_context: Optional[PolicyContext] = None
    ) -> WorkflowState:
        """
        Run the complete CPT coding workflow.
        
        Args:
            clinical_note: The clinical note to analyze
            billed_info: Information about billed codes
            policy_context: Policy context for coding decisions
            
        Returns:
            Final WorkflowState with all results
        """
        # Initialize state
        state = WorkflowState(
            clinical_note=clinical_note,
            billed_info=billed_info or BilledInfo(),
            policy_context=policy_context or PolicyContext(),
            iteration=0
        )
        
        await self._emit_event(
            "workflow_started",
            "Workflow",
            0,
            "Starting CPT coding analysis workflow",
            {"note_length": len(clinical_note)}
        )
        
        max_iterations = config.workflow.max_iterations
        
        while state.iteration < max_iterations:
            state.iteration += 1
            
            await self._emit_event(
                "iteration_started",
                "Workflow",
                state.iteration,
                f"Starting iteration {state.iteration}/{max_iterations}"
            )
            
            # Step 1: Extraction
            await self._emit_event(
                "agent_started",
                "NoteExtractor",
                state.iteration,
                "Extracting coding-relevant facts from clinical note"
            )
            
            revision_feedback = None
            if state.review_result and state.review_result.extraction_feedback.requires_revision:
                revision_feedback = "\n".join(
                    state.review_result.extraction_feedback.issues_found +
                    state.review_result.extraction_feedback.suggestions
                )
            
            state.extraction_result = await self.extractor.extract(
                clinical_note=state.clinical_note,
                revision_feedback=revision_feedback,
                previous_extraction=state.extraction_result
            )
            
            await self._emit_event(
                "agent_completed",
                "NoteExtractor",
                state.iteration,
                f"Extracted {len(state.extraction_result.problems_addressed)} problems, "
                f"{len(state.extraction_result.data_reviewed)} data items",
                {"extraction": state.extraction_result.model_dump()}
            )
            
            # Step 2: Processing
            await self._emit_event(
                "agent_started",
                "NoteProcessing",
                state.iteration,
                "Processing extracted facts for E/M compliance"
            )
            
            revision_feedback = None
            if state.review_result and state.review_result.processing_feedback.requires_revision:
                revision_feedback = "\n".join(
                    state.review_result.processing_feedback.issues_found +
                    state.review_result.processing_feedback.suggestions
                )
            
            state.processing_result = await self.processor.process_facts(
                extracted_facts=state.extraction_result,
                billed_info=state.billed_info,
                policy_context=state.policy_context,
                revision_feedback=revision_feedback,
                previous_processing=state.processing_result
            )
            
            await self._emit_event(
                "agent_completed",
                "NoteProcessing",
                state.iteration,
                f"Discrepancy: {state.processing_result.discrepancy_flag.value}, "
                f"Confidence: {state.processing_result.confidence:.2f}",
                {"processing": state.processing_result.model_dump()}
            )
            
            # Step 3: Review
            await self._emit_event(
                "agent_started",
                "Reviewer",
                state.iteration,
                "Reviewing extraction and processing quality"
            )
            
            previous_feedback = None
            if state.iteration_history:
                last_iter = state.iteration_history[-1]
                if "review_result" in last_iter:
                    prev = last_iter["review_result"]
                    previous_feedback = prev.get("gaps_identified", []) + prev.get("suggestions", [])
            
            state.review_result = await self.reviewer.review(
                clinical_note=state.clinical_note,
                extraction_result=state.extraction_result,
                processing_result=state.processing_result,
                iteration=state.iteration,
                previous_feedback=previous_feedback
            )
            
            await self._emit_event(
                "agent_completed",
                "Reviewer",
                state.iteration,
                f"Quality score: {state.review_result.quality_score:.1f}, "
                f"Decision: {state.review_result.decision.value}",
                {"review": state.review_result.model_dump()}
            )
            
            # Store iteration history
            state.iteration_history.append({
                "iteration": state.iteration,
                "extraction_result": state.extraction_result.model_dump(),
                "processing_result": state.processing_result.model_dump(),
                "review_result": state.review_result.model_dump()
            })
            
            # Check review decision
            if state.review_result.decision == ReviewerDecision.ACCEPT:
                state.workflow_status = "completed"
                state.final_decision = "accepted"
                
                await self._emit_event(
                    "workflow_completed",
                    "Workflow",
                    state.iteration,
                    "Workflow completed successfully",
                    {"final_state": state.model_dump()}
                )
                break
            
            elif state.review_result.decision == ReviewerDecision.ESCALATE_TO_HUMAN:
                # Need human approval
                await self._emit_event(
                    "human_approval_needed",
                    "Workflow",
                    state.iteration,
                    f"Human approval needed (iteration {state.iteration}, score {state.review_result.quality_score:.1f})"
                )
                
                human_response = await self._request_human_approval(state)
                
                if human_response.decision == "accept":
                    state.workflow_status = "completed"
                    state.final_decision = "human_accepted"
                    state.final_comments = human_response.comments
                    
                    await self._emit_event(
                        "workflow_completed",
                        "Workflow",
                        state.iteration,
                        f"Workflow completed with human acceptance: {human_response.comments}",
                        {"final_state": state.model_dump()}
                    )
                    break
                else:
                    # Human rejected, continue iteration
                    await self._emit_event(
                        "human_rejected",
                        "Workflow",
                        state.iteration,
                        f"Human rejected, continuing: {human_response.comments}"
                    )
                    state.final_comments = human_response.comments
                    continue
            
            else:  # NEEDS_REVISION
                # First iteration can auto-retry
                if state.iteration >= config.workflow.human_approval_after_iteration + 1:
                    # Need human approval before continuing
                    await self._emit_event(
                        "human_approval_needed",
                        "Workflow",
                        state.iteration,
                        f"Human approval needed before iteration {state.iteration + 1}"
                    )
                    
                    human_response = await self._request_human_approval(state)
                    
                    if human_response.decision == "accept":
                        state.workflow_status = "completed"
                        state.final_decision = "human_accepted"
                        state.final_comments = human_response.comments
                        
                        await self._emit_event(
                            "workflow_completed",
                            "Workflow",
                            state.iteration,
                            f"Workflow completed with human acceptance: {human_response.comments}",
                            {"final_state": state.model_dump()}
                        )
                        break
                
                await self._emit_event(
                    "iteration_retry",
                    "Workflow",
                    state.iteration,
                    f"Quality score {state.review_result.quality_score:.1f} < {config.workflow.quality_threshold}, retrying"
                )
        
        # Max iterations reached
        if state.workflow_status != "completed":
            state.workflow_status = "failed"
            state.final_decision = "max_iterations_reached"
            
            await self._emit_event(
                "workflow_failed",
                "Workflow",
                state.iteration,
                f"Max iterations ({max_iterations}) reached without acceptance",
                {"final_state": state.model_dump()}
            )
        
        return state


async def run_workflow_cli(clinical_note: str, billed_cpt: list[str]) -> WorkflowState:
    """
    Run the workflow from command line with simple human approval via input().
    
    Args:
        clinical_note: The clinical note text
        billed_cpt: List of billed CPT codes
        
    Returns:
        Final workflow state
    """
    async def print_event(event: WorkflowEvent):
        print(f"\n[{event.timestamp.strftime('%H:%M:%S')}] {event.event_type.upper()}")
        print(f"  Agent: {event.agent_name}")
        print(f"  Iteration: {event.iteration}")
        print(f"  Message: {event.message}")
    
    async def get_human_approval(request: HumanApprovalRequest) -> HumanApprovalResponse:
        print("\n" + "="*60)
        print("HUMAN APPROVAL REQUIRED")
        print("="*60)
        print(f"Iteration: {request.iteration}")
        print(f"Reviewer Score: {request.reviewer_score:.1f}")
        print(f"Reviewer Feedback: {request.reviewer_feedback}")
        print("\nOptions: [a]ccept / [r]eject and retry")
        
        while True:
            choice = input("Your decision: ").strip().lower()
            if choice in ['a', 'accept']:
                comments = input("Comments (optional): ").strip()
                return HumanApprovalResponse(decision="accept", comments=comments)
            elif choice in ['r', 'reject']:
                comments = input("Comments for agents: ").strip()
                return HumanApprovalResponse(decision="reject_and_retry", comments=comments)
            print("Invalid choice. Enter 'a' for accept or 'r' for reject.")
    
    billed_info = BilledInfo(billed_cpt=billed_cpt)
    
    workflow = CPTCodingWorkflow(
        on_event=print_event,
        on_human_approval_needed=get_human_approval
    )
    
    return await workflow.run(clinical_note=clinical_note, billed_info=billed_info)


# Example usage
if __name__ == "__main__":
    import sys
    
    # Sample clinical note
    sample_note = """
    CHIEF COMPLAINT: Chest tightness with exertion
    
    HISTORY OF PRESENT ILLNESS:
    45-year-old male presents with 3 days of intermittent chest tightness with exertion 
    and mild shortness of breath. Patient reports symptoms occur when climbing stairs 
    and resolve with rest. No radiation, no diaphoresis, no nausea. 
    Concern for possible angina. Discussed ED precautions with patient.
    
    PAST MEDICAL HISTORY:
    - Type 2 diabetes mellitus on metformin
    - Hyperlipidemia
    
    REVIEW OF SYSTEMS:
    Constitutional: No fever, no weight loss
    Cardiovascular: As above
    Respiratory: Mild SOB with exertion
    
    PHYSICAL EXAM:
    Vitals: BP 138/88, HR 78, RR 16, O2 sat 98% RA
    General: Alert, no acute distress
    Heart: RRR, no murmurs
    Lungs: Clear bilaterally
    
    DATA REVIEWED:
    - Reviewed outside urgent care note from yesterday
    - Independent historian: spouse confirms exertional symptoms
    
    ASSESSMENT & PLAN:
    1. Chest tightness - concern for angina
       - Ordered EKG today and troponin, CMP, CBC
       - Start atorvastatin 40mg daily
       - Refer to cardiology
       - ED precautions discussed
    
    2. Type 2 diabetes mellitus - stable
       - Continue metformin
    
    Total time: 34 minutes (reviewed records, evaluated patient, ordered tests, documented)
    """
    
    billed = ["99213"]
    
    logging.basicConfig(level=logging.INFO)
    
    result = asyncio.run(run_workflow_cli(sample_note, billed))
    
    print("\n" + "="*60)
    print("FINAL RESULT")
    print("="*60)
    print(f"Status: {result.workflow_status}")
    print(f"Decision: {result.final_decision}")
    if result.processing_result:
        print(f"Discrepancy: {result.processing_result.discrepancy_flag.value}")
        print(f"Confidence: {result.processing_result.confidence:.2f}")
        print(f"Reasoning: {result.processing_result.reasoning_summary}")
