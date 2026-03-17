"""
Pydantic models for CPT Code Automation system.
Defines all data structures used across agents.
"""
from typing import List, Optional, Literal
from pydantic import BaseModel, Field
from enum import Enum


# ============================================================================
# Enums
# ============================================================================

class EncounterType(str, Enum):
    OFFICE_OUTPATIENT = "office_outpatient"
    INPATIENT = "inpatient"
    ED = "ed"
    TELEHEALTH = "telehealth"
    OBSERVATION = "observation"
    UNKNOWN = "unknown"


class PatientStatus(str, Enum):
    NEW = "new"
    ESTABLISHED = "established"
    UNKNOWN = "unknown"


class ProblemAcuity(str, Enum):
    ACUTE = "acute"
    CHRONIC = "chronic"
    ACUTE_ON_CHRONIC = "acute_on_chronic"
    UNKNOWN = "unknown"


class ProblemStatus(str, Enum):
    NEW_PROBLEM = "new_problem"
    STABLE = "stable"
    WORSENING = "worsening"
    IMPROVING = "improving"
    EXACERBATION = "exacerbation"
    UNKNOWN = "unknown"


class DataCategory(str, Enum):
    TEST_ORDERED = "test_ordered"
    TEST_REVIEWED = "test_reviewed"
    EXTERNAL_NOTE_REVIEW = "external_note_review"
    INDEPENDENT_HISTORIAN = "independent_historian"
    INTERPRETATION = "interpretation"
    DISCUSSION = "discussion"
    UNKNOWN = "unknown"


class RiskFactor(str, Enum):
    RX_MANAGEMENT = "rx_management"
    SURGERY_DECISION = "surgery_decision"
    HOSPITALIZATION = "hospitalization"
    DRUG_MONITORING = "drug_monitoring"
    SOCIAL_DETERMINANTS = "social_determinants"
    OTHER = "other"


class MDMComplexity(str, Enum):
    STRAIGHTFORWARD = "straightforward"
    LOW = "low"
    MODERATE = "moderate"
    HIGH = "high"
    UNABLE_TO_DETERMINE = "unable_to_determine"


class DiscrepancyFlag(str, Enum):
    UNDERCODED = "undercoded"
    MATCHED = "matched"
    OVERCODED = "overcoded"
    UNABLE_TO_DETERMINE = "unable_to_determine"


class CodingReview(str, Enum):
    """Coding review outcome indicating if claim is properly coded."""
    UNDERCODED = "undercoded"  # Documentation supports higher level code
    PROPERLY_CODED = "properly_coded"  # Billed code matches documentation
    OVERCODED = "overcoded"  # Documentation does not support billed code
    UNABLE_TO_DETERMINE = "unable_to_determine"  # Insufficient information


class ReviewerDecision(str, Enum):
    ACCEPT = "accept"
    NEEDS_REVISION = "needs_revision"
    ESCALATE_TO_HUMAN = "escalate_to_human"


# ============================================================================
# Extraction Models (NoteExtractor Agent Output)
# ============================================================================

class ProblemAddressed(BaseModel):
    """A problem/diagnosis addressed during the encounter."""
    problem: str = Field(..., description="Name or description of the problem")
    acuity: ProblemAcuity = Field(default=ProblemAcuity.UNKNOWN, description="Acute, chronic, or unknown")
    status: ProblemStatus = Field(default=ProblemStatus.UNKNOWN, description="Status of the problem")
    evidence_quotes: List[str] = Field(default_factory=list, description="Direct quotes from the note")


class DataReviewed(BaseModel):
    """Data/information reviewed during the encounter."""
    item: str = Field(..., description="Description of the data item")
    category: DataCategory = Field(default=DataCategory.UNKNOWN, description="Category of data")
    evidence_quotes: List[str] = Field(default_factory=list, description="Direct quotes from the note")


class ManagementRisk(BaseModel):
    """Risk factors in management decisions."""
    risk_factor: RiskFactor = Field(..., description="Type of risk factor")
    evidence_quotes: List[str] = Field(default_factory=list, description="Direct quotes from the note")


class ProcedurePerformed(BaseModel):
    """Procedure performed during the encounter."""
    procedure_text: str = Field(..., description="Description of the procedure")
    key_elements: List[str] = Field(default_factory=list, description="Key procedural elements")
    evidence_quotes: List[str] = Field(default_factory=list, description="Direct quotes from the note")


class TimeDocumentation(BaseModel):
    """Time documentation for the encounter."""
    total_minutes: int = Field(default=0, description="Total time in minutes")
    time_basis: str = Field(default="unknown", description="Basis for time (total_time_date_of_encounter, face_to_face, etc.)")
    evidence_quotes: List[str] = Field(default_factory=list, description="Direct quotes from the note")


class ExtractedFacts(BaseModel):
    """Complete extracted facts from a clinical note."""
    encounter_type: EncounterType = Field(default=EncounterType.UNKNOWN, description="Type of encounter")
    patient_status: PatientStatus = Field(default=PatientStatus.UNKNOWN, description="New or established patient")
    problems_addressed: List[ProblemAddressed] = Field(default_factory=list, description="Problems addressed")
    data_reviewed: List[DataReviewed] = Field(default_factory=list, description="Data reviewed/analyzed")
    management_risk: List[ManagementRisk] = Field(default_factory=list, description="Risk factors in management")
    procedures: List[ProcedurePerformed] = Field(default_factory=list, description="Procedures performed")
    time: TimeDocumentation = Field(default_factory=TimeDocumentation, description="Time documentation")
    missing_information: List[str] = Field(default_factory=list, description="Information missing from the note")
    red_flags_for_coder_review: List[str] = Field(default_factory=list, description="Items requiring coder attention")


# ============================================================================
# Billing Information Models
# ============================================================================

class BilledInfo(BaseModel):
    """Information about the billed codes."""
    billed_cpt: List[str] = Field(default_factory=list, description="List of billed CPT codes")
    place_of_service: str = Field(default="11", description="Place of service code")
    date_of_service: str = Field(default="", description="Date of service (YYYY-MM-DD)")
    modifiers: List[str] = Field(default_factory=list, description="Modifiers applied")
    diagnosis_codes: List[str] = Field(default_factory=list, description="ICD-10 diagnosis codes")
    provider_role: str = Field(default="unknown", description="Provider role (physician, NP, PA, etc.)")


class PolicyContext(BaseModel):
    """Policy context for coding decisions."""
    scope: str = Field(default="office_outpatient_99202_99215", description="Scope of E/M codes")
    em_version: str = Field(default="2021+", description="E/M guidelines version")
    payer: str = Field(default="unknown", description="Payer name")
    internal_rules_text: str = Field(default="", description="Internal policy rules")


class OutputConfig(BaseModel):
    """Configuration for output generation."""
    require_evidence_quotes: bool = Field(default=True, description="Require evidence quotes")
    confidence_threshold_for_flag: float = Field(default=0.7, description="Confidence threshold for flagging")
    return_json_only: bool = Field(default=True, description="Return JSON only")


# ============================================================================
# Processing Models (NoteProcessing Agent Output)
# ============================================================================

class EvidenceItem(BaseModel):
    """Evidence item with summary and quotes."""
    summary: str = Field(..., description="Summary of the evidence")
    quotes: List[str] = Field(default_factory=list, description="Supporting quotes")


class ProcessingEvidence(BaseModel):
    """Evidence gathered during processing."""
    problems: List[EvidenceItem] = Field(default_factory=list)
    data: List[EvidenceItem] = Field(default_factory=list)
    risk: List[EvidenceItem] = Field(default_factory=list)
    time: List[EvidenceItem] = Field(default_factory=list)


class SuggestedCPTCode(BaseModel):
    """A suggested CPT code with supporting rationale."""
    code: str = Field(..., description="CPT code (e.g., '99214')")
    description: str = Field(default="", description="Brief description of the code")
    rationale: str = Field(..., description="Why this code is suggested based on documentation")
    confidence: float = Field(default=0.0, ge=0.0, le=1.0, description="Confidence in this suggestion")
    evidence_summary: str = Field(default="", description="Summary of evidence supporting this code")


class ProcessingResult(BaseModel):
    """Result from the NoteProcessing agent."""
    billed_codes: List[str] = Field(default_factory=list, description="Billed CPT codes")
    scope_applied: str = Field(default="office_outpatient_99202_99215", description="Scope applied")
    supported_method: Literal["mdm", "time", "both", "neither"] = Field(default="neither")
    supported_em_family: Literal["new_patient", "established_patient", "unknown"] = Field(default="unknown")
    supported_em_level_by_mdm: MDMComplexity = Field(default=MDMComplexity.UNABLE_TO_DETERMINE)
    supported_em_level_by_time: str = Field(default="unable_to_determine")
    discrepancy_flag: DiscrepancyFlag = Field(default=DiscrepancyFlag.UNABLE_TO_DETERMINE)
    
    # Coding Review Outcome
    coding_review: CodingReview = Field(
        default=CodingReview.UNABLE_TO_DETERMINE,
        description="Final coding review outcome: undercoded, properly_coded, overcoded, or unable_to_determine"
    )
    coding_review_rationale: str = Field(
        default="",
        description="Explanation of why the claim is undercoded, properly coded, or overcoded"
    )
    
    # Suggested CPT Codes
    suggested_cpt_codes: List[SuggestedCPTCode] = Field(
        default_factory=list,
        description="Suggested CPT codes based on documentation analysis"
    )
    
    evidence: ProcessingEvidence = Field(default_factory=ProcessingEvidence)
    reasoning_summary: str = Field(default="", description="Coder-friendly explanation")
    missing_information_preventing_higher_level: List[str] = Field(default_factory=list)
    risk_or_compliance_notes: List[str] = Field(default_factory=list)
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    coder_actions: List[str] = Field(default_factory=list)


# ============================================================================
# Review Models (Reviewer Agent Output)
# ============================================================================

class AgentFeedback(BaseModel):
    """Feedback for a specific agent."""
    agent_name: str = Field(..., description="Name of the agent being reviewed")
    issues_found: List[str] = Field(default_factory=list, description="Issues identified")
    suggestions: List[str] = Field(default_factory=list, description="Suggestions for improvement")
    requires_revision: bool = Field(default=False, description="Whether revision is needed")


class ReviewResult(BaseModel):
    """Result from the Reviewer agent."""
    quality_score: float = Field(..., ge=1.0, le=10.0, description="Quality score from 1-10")
    reasoning: str = Field(..., description="Reasoning for the score")
    gaps_identified: List[str] = Field(default_factory=list, description="Gaps in prior processing")
    suggestions: List[str] = Field(default_factory=list, description="Suggestions for improvement")
    extraction_feedback: AgentFeedback = Field(default_factory=lambda: AgentFeedback(agent_name="NoteExtractor"))
    processing_feedback: AgentFeedback = Field(default_factory=lambda: AgentFeedback(agent_name="NoteProcessing"))
    decision: ReviewerDecision = Field(default=ReviewerDecision.ACCEPT)
    requires_human_approval: bool = Field(default=False)


# ============================================================================
# Workflow State Models
# ============================================================================

class HumanApprovalRequest(BaseModel):
    """Request for human approval."""
    iteration: int = Field(..., description="Current iteration number")
    reviewer_score: float = Field(..., description="Reviewer's quality score")
    reviewer_feedback: str = Field(..., description="Reviewer's feedback summary")
    extraction_result: ExtractedFacts
    processing_result: ProcessingResult
    options: List[str] = Field(default=["accept", "reject_and_retry"], description="Available options")


class HumanApprovalResponse(BaseModel):
    """Human's response to approval request."""
    decision: Literal["accept", "reject_and_retry"] = Field(..., description="Human's decision")
    comments: str = Field(default="", description="Additional comments")


class WorkflowState(BaseModel):
    """State of the entire workflow."""
    clinical_note: str = Field(..., description="Original clinical note")
    billed_info: BilledInfo = Field(default_factory=BilledInfo)
    policy_context: PolicyContext = Field(default_factory=PolicyContext)
    
    # Agent outputs
    extraction_result: Optional[ExtractedFacts] = None
    processing_result: Optional[ProcessingResult] = None
    review_result: Optional[ReviewResult] = None
    
    # Workflow control
    iteration: int = Field(default=0, description="Current iteration number")
    workflow_status: Literal["in_progress", "awaiting_human_approval", "completed", "failed"] = "in_progress"
    human_approval_pending: bool = False
    
    # History
    iteration_history: List[dict] = Field(default_factory=list, description="History of iterations")
    final_decision: Optional[str] = None
    final_comments: str = ""


# ============================================================================
# Input Models
# ============================================================================

class ProcessingInput(BaseModel):
    """Input for the NoteProcessing agent."""
    extracted_facts: ExtractedFacts
    billed: BilledInfo
    policy_context: PolicyContext = Field(default_factory=PolicyContext)
    output_config: OutputConfig = Field(default_factory=OutputConfig)


class ReviewInput(BaseModel):
    """Input for the Reviewer agent."""
    clinical_note: str
    extracted_facts: ExtractedFacts
    processing_result: ProcessingResult
    iteration: int
    previous_feedback: Optional[List[str]] = None
