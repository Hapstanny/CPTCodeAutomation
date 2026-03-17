"""
Streamlit GUI for CPT Code Automation workflow visualization.
Provides interactive interface for running and monitoring the agentic workflow.
"""
import asyncio
import json
import streamlit as st
from streamlit_agraph import agraph, Node, Edge, Config
from datetime import datetime
from typing import Optional
import plotly.graph_objects as go
import plotly.express as px

from models import (
    WorkflowState, BilledInfo, PolicyContext,
    HumanApprovalRequest, HumanApprovalResponse,
    DiscrepancyFlag, MDMComplexity
)
from workflow import CPTCodingWorkflow, WorkflowEvent
from config import config

# Page configuration
st.set_page_config(
    page_title="CPT Code Automation",
    page_icon="🏥",
    layout="wide",
    initial_sidebar_state="expanded"
)

# Custom CSS
st.markdown("""
<style>
    .agent-card {
        padding: 1rem;
        border-radius: 0.5rem;
        margin: 0.5rem 0;
    }
    .agent-extractor { background-color: #e3f2fd; border-left: 4px solid #2196f3; }
    .agent-processing { background-color: #fff3e0; border-left: 4px solid #ff9800; }
    .agent-reviewer { background-color: #f3e5f5; border-left: 4px solid #9c27b0; }
    .status-success { color: #4caf50; }
    .status-warning { color: #ff9800; }
    .status-error { color: #f44336; }
    .metric-card {
        background-color: #f5f5f5;
        padding: 1rem;
        border-radius: 0.5rem;
        text-align: center;
    }
    .event-log {
        max-height: 400px;
        overflow-y: auto;
        padding: 1rem;
        background-color: #fafafa;
        border-radius: 0.5rem;
        font-family: monospace;
        font-size: 0.85rem;
    }
</style>
""", unsafe_allow_html=True)


def init_session_state():
    """Initialize session state variables."""
    if "workflow_events" not in st.session_state:
        st.session_state.workflow_events = []
    if "workflow_state" not in st.session_state:
        st.session_state.workflow_state = None
    if "is_running" not in st.session_state:
        st.session_state.is_running = False
    if "human_approval_pending" not in st.session_state:
        st.session_state.human_approval_pending = False
    if "approval_request" not in st.session_state:
        st.session_state.approval_request = None
    if "approval_response" not in st.session_state:
        st.session_state.approval_response = None


def render_workflow_graph(current_agent: str = "", iteration: int = 0):
    """Render the workflow graph visualization."""
    nodes = [
        Node(
            id="start",
            label="Start",
            size=20,
            color="#4caf50" if current_agent else "#9e9e9e",
            shape="dot"
        ),
        Node(
            id="extractor",
            label=f"NoteExtractor\n(Iteration {iteration})" if iteration else "NoteExtractor",
            size=35,
            color="#2196f3" if current_agent == "NoteExtractor" else ("#90caf9" if current_agent else "#bbdefb"),
            shape="box"
        ),
        Node(
            id="processing",
            label=f"NoteProcessing\n(Iteration {iteration})" if iteration else "NoteProcessing",
            size=35,
            color="#ff9800" if current_agent == "NoteProcessing" else ("#ffcc80" if current_agent else "#ffe0b2"),
            shape="box"
        ),
        Node(
            id="reviewer",
            label=f"Reviewer\n(Iteration {iteration})" if iteration else "Reviewer",
            size=35,
            color="#9c27b0" if current_agent == "Reviewer" else ("#ce93d8" if current_agent else "#e1bee7"),
            shape="box"
        ),
        Node(
            id="human",
            label="Human Review",
            size=30,
            color="#f44336" if current_agent == "Human" else "#ffcdd2",
            shape="diamond"
        ),
        Node(
            id="end",
            label="End",
            size=20,
            color="#4caf50" if current_agent == "End" else "#9e9e9e",
            shape="dot"
        )
    ]
    
    edges = [
        Edge(source="start", target="extractor", label="clinical note"),
        Edge(source="extractor", target="processing", label="extracted facts"),
        Edge(source="processing", target="reviewer", label="processing result"),
        Edge(source="reviewer", target="extractor", label="revision feedback", color="#ff9800", dashes=True),
        Edge(source="reviewer", target="human", label="escalate", color="#f44336"),
        Edge(source="reviewer", target="end", label="accept", color="#4caf50"),
        Edge(source="human", target="extractor", label="reject", color="#ff9800", dashes=True),
        Edge(source="human", target="end", label="accept", color="#4caf50")
    ]
    
    config = Config(
        width=700,
        height=400,
        directed=True,
        physics=False,
        hierarchical=True,
        nodeHighlightBehavior=True,
        highlightColor="#f1c40f"
    )
    
    return agraph(nodes=nodes, edges=edges, config=config)


def render_quality_gauge(score: float):
    """Render a gauge chart for quality score."""
    fig = go.Figure(go.Indicator(
        mode="gauge+number",
        value=score,
        domain={'x': [0, 1], 'y': [0, 1]},
        title={'text': "Quality Score"},
        gauge={
            'axis': {'range': [0, 10], 'tickwidth': 1},
            'bar': {'color': "darkblue"},
            'steps': [
                {'range': [0, 4], 'color': "#ffcdd2"},
                {'range': [4, 7], 'color': "#fff9c4"},
                {'range': [7, 10], 'color': "#c8e6c9"}
            ],
            'threshold': {
                'line': {'color': "red", 'width': 4},
                'thickness': 0.75,
                'value': config.workflow.quality_threshold
            }
        }
    ))
    fig.update_layout(height=250, margin=dict(l=20, r=20, t=50, b=20))
    return fig


def render_iteration_history(history: list):
    """Render iteration history as a timeline chart."""
    if not history:
        return None
    
    scores = [h["review_result"]["quality_score"] for h in history]
    iterations = [h["iteration"] for h in history]
    
    fig = px.line(
        x=iterations,
        y=scores,
        markers=True,
        title="Quality Score by Iteration"
    )
    fig.add_hline(y=config.workflow.quality_threshold, line_dash="dash", line_color="red",
                  annotation_text=f"Threshold ({config.workflow.quality_threshold})")
    fig.update_layout(
        xaxis_title="Iteration",
        yaxis_title="Quality Score",
        yaxis_range=[0, 10],
        height=250
    )
    return fig


def render_event_log(events: list):
    """Render the event log."""
    st.markdown('<div class="event-log">', unsafe_allow_html=True)
    for event in reversed(events[-50:]):  # Show last 50 events
        timestamp = event.timestamp.strftime("%H:%M:%S")
        color = {
            "workflow_started": "#4caf50",
            "workflow_completed": "#4caf50",
            "workflow_failed": "#f44336",
            "agent_started": "#2196f3",
            "agent_completed": "#2196f3",
            "iteration_started": "#9c27b0",
            "human_approval_needed": "#ff9800",
            "human_approval_requested": "#ff9800"
        }.get(event.event_type, "#757575")
        
        st.markdown(
            f'<span style="color: {color}">[{timestamp}] {event.event_type.upper()}</span> '
            f'<span style="color: #424242">{event.agent_name}: {event.message}</span>',
            unsafe_allow_html=True
        )
    st.markdown('</div>', unsafe_allow_html=True)


def render_extraction_result(extraction):
    """Render extraction results."""
    if not extraction:
        st.info("No extraction results yet")
        return
    
    col1, col2 = st.columns(2)
    
    with col1:
        st.markdown("**Encounter Details**")
        st.write(f"- Type: {extraction.encounter_type.value}")
        st.write(f"- Patient Status: {extraction.patient_status.value}")
        
        st.markdown("**Problems Addressed**")
        for p in extraction.problems_addressed:
            with st.expander(f"📋 {p.problem}"):
                st.write(f"Acuity: {p.acuity.value}")
                st.write(f"Status: {p.status.value}")
                st.write("Evidence:")
                for q in p.evidence_quotes:
                    st.markdown(f"> {q}")
    
    with col2:
        st.markdown("**Data Reviewed**")
        for d in extraction.data_reviewed:
            with st.expander(f"📊 {d.item}"):
                st.write(f"Category: {d.category.value}")
                for q in d.evidence_quotes:
                    st.markdown(f"> {q}")
        
        st.markdown("**Time Documentation**")
        if extraction.time.total_minutes > 0:
            st.write(f"- Total: {extraction.time.total_minutes} minutes")
            st.write(f"- Basis: {extraction.time.time_basis}")
        else:
            st.write("No time documented")
    
    if extraction.missing_information:
        st.warning("**Missing Information:**")
        for item in extraction.missing_information:
            st.write(f"- {item}")
    
    if extraction.red_flags_for_coder_review:
        st.error("**Red Flags:**")
        for flag in extraction.red_flags_for_coder_review:
            st.write(f"- {flag}")


def render_processing_result(processing):
    """Render processing results."""
    if not processing:
        st.info("No processing results yet")
        return
    
    # Discrepancy status
    flag = processing.discrepancy_flag
    if flag == DiscrepancyFlag.UNDERCODED:
        st.error(f"⚠️ **UNDERCODED** - Documentation may support higher level")
    elif flag == DiscrepancyFlag.OVERCODED:
        st.warning(f"⚠️ **OVERCODED** - Documentation may not support billed level")
    elif flag == DiscrepancyFlag.MATCHED:
        st.success(f"✅ **MATCHED** - Billed code appears appropriate")
    else:
        st.info(f"❓ **UNABLE TO DETERMINE** - Insufficient information")
    
    col1, col2, col3 = st.columns(3)
    with col1:
        st.metric("Method", processing.supported_method)
    with col2:
        st.metric("MDM Level", processing.supported_em_level_by_mdm.value)
    with col3:
        st.metric("Confidence", f"{processing.confidence:.0%}")
    
    st.markdown("**Reasoning**")
    st.write(processing.reasoning_summary)
    
    if processing.evidence:
        with st.expander("📋 Evidence Details"):
            for category, items in [
                ("Problems", processing.evidence.problems),
                ("Data", processing.evidence.data),
                ("Risk", processing.evidence.risk),
                ("Time", processing.evidence.time)
            ]:
                if items:
                    st.markdown(f"**{category}:**")
                    for item in items:
                        st.write(f"- {item.summary}")
                        for q in item.quotes:
                            st.markdown(f"  > {q}")
    
    if processing.coder_actions:
        st.markdown("**Coder Actions:**")
        for action in processing.coder_actions:
            st.write(f"- {action}")


def render_review_result(review):
    """Render review results."""
    if not review:
        st.info("No review results yet")
        return
    
    col1, col2 = st.columns([1, 2])
    
    with col1:
        st.plotly_chart(render_quality_gauge(review.quality_score), use_container_width=True)
    
    with col2:
        st.markdown(f"**Decision:** `{review.decision.value}`")
        st.markdown(f"**Reasoning:** {review.reasoning}")
        
        if review.requires_human_approval:
            st.warning("⚠️ Human approval required")
    
    if review.gaps_identified:
        with st.expander("🔍 Gaps Identified"):
            for gap in review.gaps_identified:
                st.write(f"- {gap}")
    
    if review.suggestions:
        with st.expander("💡 Suggestions"):
            for suggestion in review.suggestions:
                st.write(f"- {suggestion}")
    
    col1, col2 = st.columns(2)
    with col1:
        if review.extraction_feedback.issues_found:
            st.markdown("**Extraction Feedback:**")
            for issue in review.extraction_feedback.issues_found:
                st.write(f"- {issue}")
    
    with col2:
        if review.processing_feedback.issues_found:
            st.markdown("**Processing Feedback:**")
            for issue in review.processing_feedback.issues_found:
                st.write(f"- {issue}")


async def run_workflow_async(clinical_note: str, billed_cpt: list, event_callback):
    """Run the workflow asynchronously."""
    async def on_event(event: WorkflowEvent):
        st.session_state.workflow_events.append(event)
        await event_callback(event)
    
    async def on_human_approval(request: HumanApprovalRequest) -> HumanApprovalResponse:
        st.session_state.human_approval_pending = True
        st.session_state.approval_request = request
        
        # Wait for user response
        while st.session_state.approval_response is None:
            await asyncio.sleep(0.5)
        
        response = st.session_state.approval_response
        st.session_state.approval_response = None
        st.session_state.human_approval_pending = False
        return response
    
    billed_info = BilledInfo(billed_cpt=billed_cpt)
    
    workflow = CPTCodingWorkflow(
        on_event=on_event,
        on_human_approval_needed=on_human_approval
    )
    
    state = await workflow.run(clinical_note=clinical_note, billed_info=billed_info)
    st.session_state.workflow_state = state
    st.session_state.is_running = False
    return state


def main():
    """Main application."""
    init_session_state()
    
    # Header
    st.title("🏥 CPT Code Automation")
    st.markdown("AI-powered clinical note analysis for E/M coding compliance")
    
    # Sidebar
    with st.sidebar:
        st.header("Configuration")
        
        st.subheader("Workflow Settings")
        max_iter = st.slider("Max Iterations", 1, 5, config.workflow.max_iterations)
        quality_threshold = st.slider("Quality Threshold", 1.0, 10.0, config.workflow.quality_threshold, 0.5)
        
        st.subheader("Model Settings")
        st.text_input("Chat Model", value=config.azure_openai.chat_deployment, disabled=True)
        st.text_input("Reasoning Model", value=config.azure_openai.reasoning_deployment, disabled=True)
        
        st.divider()
        
        if st.button("🔄 Reset Workflow"):
            st.session_state.workflow_events = []
            st.session_state.workflow_state = None
            st.session_state.is_running = False
            st.session_state.human_approval_pending = False
            st.rerun()
    
    # Main content
    tab1, tab2, tab3, tab4 = st.tabs(["📝 Input", "📊 Results", "🔄 Workflow", "📋 Event Log"])
    
    with tab1:
        st.subheader("Clinical Note Input")
        
        clinical_note = st.text_area(
            "Enter Clinical Note",
            height=300,
            placeholder="Paste the clinical note here...",
            help="Enter the full clinical note to analyze"
        )
        
        col1, col2 = st.columns(2)
        with col1:
            billed_codes = st.text_input(
                "Billed CPT Code(s)",
                placeholder="e.g., 99213, 99214",
                help="Enter comma-separated CPT codes"
            )
        
        with col2:
            date_of_service = st.date_input("Date of Service")
        
        if st.button("🚀 Analyze Note", type="primary", disabled=st.session_state.is_running):
            if not clinical_note.strip():
                st.error("Please enter a clinical note")
            elif not billed_codes.strip():
                st.error("Please enter at least one billed CPT code")
            else:
                st.session_state.is_running = True
                st.session_state.workflow_events = []
                codes = [c.strip() for c in billed_codes.split(",")]
                
                async def event_callback(event):
                    pass  # Events are stored in session state
                
                # Note: In production, use proper async handling
                st.info("Starting workflow... (In production, this would run asynchronously)")
                
                # For demo, show the workflow structure
                st.session_state.is_running = False
    
    with tab2:
        st.subheader("Analysis Results")
        
        state = st.session_state.workflow_state
        
        if state:
            # Summary metrics
            col1, col2, col3, col4 = st.columns(4)
            with col1:
                st.metric("Status", state.workflow_status)
            with col2:
                st.metric("Iterations", state.iteration)
            with col3:
                if state.review_result:
                    st.metric("Quality Score", f"{state.review_result.quality_score:.1f}")
            with col4:
                if state.processing_result:
                    st.metric("Confidence", f"{state.processing_result.confidence:.0%}")
            
            # Detailed results
            result_tab1, result_tab2, result_tab3 = st.tabs([
                "📋 Extraction", "⚙️ Processing", "✅ Review"
            ])
            
            with result_tab1:
                render_extraction_result(state.extraction_result)
            
            with result_tab2:
                render_processing_result(state.processing_result)
            
            with result_tab3:
                render_review_result(state.review_result)
        else:
            st.info("Run an analysis to see results")
    
    with tab3:
        st.subheader("Workflow Visualization")
        
        current_agent = ""
        iteration = 0
        
        if st.session_state.workflow_events:
            last_event = st.session_state.workflow_events[-1]
            current_agent = last_event.agent_name
            iteration = last_event.iteration
        
        render_workflow_graph(current_agent, iteration)
        
        # Iteration history
        if st.session_state.workflow_state and st.session_state.workflow_state.iteration_history:
            fig = render_iteration_history(st.session_state.workflow_state.iteration_history)
            if fig:
                st.plotly_chart(fig, use_container_width=True)
        
        # Human approval section
        if st.session_state.human_approval_pending and st.session_state.approval_request:
            st.warning("⚠️ Human Approval Required")
            
            request = st.session_state.approval_request
            st.write(f"**Iteration:** {request.iteration}")
            st.write(f"**Reviewer Score:** {request.reviewer_score:.1f}")
            st.write(f"**Feedback:** {request.reviewer_feedback}")
            
            col1, col2 = st.columns(2)
            with col1:
                if st.button("✅ Accept", type="primary"):
                    comments = st.text_input("Comments (optional)")
                    st.session_state.approval_response = HumanApprovalResponse(
                        decision="accept",
                        comments=comments
                    )
            with col2:
                if st.button("❌ Reject & Retry"):
                    comments = st.text_input("Feedback for agents")
                    st.session_state.approval_response = HumanApprovalResponse(
                        decision="reject_and_retry",
                        comments=comments
                    )
    
    with tab4:
        st.subheader("Event Log")
        
        if st.session_state.workflow_events:
            render_event_log(st.session_state.workflow_events)
        else:
            st.info("No events recorded yet")
        
        # Export option
        if st.session_state.workflow_events:
            events_json = json.dumps(
                [{"timestamp": e.timestamp.isoformat(), "type": e.event_type, 
                  "agent": e.agent_name, "message": e.message} 
                 for e in st.session_state.workflow_events],
                indent=2
            )
            st.download_button(
                "📥 Export Event Log",
                events_json,
                "workflow_events.json",
                "application/json"
            )


if __name__ == "__main__":
    main()
