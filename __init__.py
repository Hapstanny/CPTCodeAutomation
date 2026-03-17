"""
CPT Code Automation - AI-powered clinical note analysis for E/M coding compliance.

This package provides an agentic solution using Microsoft Agent Framework SDK
to parse clinical notes, extract coding-relevant facts, and detect potential
undercoding or overcoding issues.

Agents:
    - NoteExtractor: Extracts coding-relevant facts from clinical notes
    - NoteProcessing: Determines E/M coding compliance
    - Reviewer: Reviews quality and provides feedback

Usage:
    from cpt_automation import CPTCodingWorkflow
    from cpt_automation.models import BilledInfo
    
    workflow = CPTCodingWorkflow()
    result = await workflow.run(clinical_note, BilledInfo(billed_cpt=["99213"]))
"""

__version__ = "0.1.0"
__author__ = "CPT Code Automation Team"

from .workflow import CPTCodingWorkflow, WorkflowEvent
from .models import (
    WorkflowState,
    ExtractedFacts,
    ProcessingResult,
    ReviewResult,
    BilledInfo,
    PolicyContext
)

__all__ = [
    "CPTCodingWorkflow",
    "WorkflowEvent",
    "WorkflowState",
    "ExtractedFacts",
    "ProcessingResult",
    "ReviewResult",
    "BilledInfo",
    "PolicyContext"
]
