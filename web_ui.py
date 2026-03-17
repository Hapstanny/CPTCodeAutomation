"""
Web-based UI for CPT Code Automation workflow visualization.
Uses FastAPI + simple HTML/JS for workflow visualization without complex DevUI dependencies.
"""
import asyncio
import json
import os
from datetime import datetime
from typing import Optional
from contextlib import asynccontextmanager

from dotenv import load_dotenv
load_dotenv()

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse
from pydantic import BaseModel
import uvicorn

# Lazy import to avoid import conflicts
workflow_module = None
models_module = None

def get_workflow_module():
    global workflow_module
    if workflow_module is None:
        from workflow import CPTCodingWorkflow, WorkflowEvent
        workflow_module = type('Module', (), {'CPTCodingWorkflow': CPTCodingWorkflow, 'WorkflowEvent': WorkflowEvent})
    return workflow_module

def get_models_module():
    global models_module
    if models_module is None:
        from models import WorkflowState, BilledInfo, ReviewerDecision, HumanApprovalResponse
        models_module = type('Module', (), {
            'WorkflowState': WorkflowState, 
            'BilledInfo': BilledInfo, 
            'ReviewerDecision': ReviewerDecision, 
            'HumanApprovalResponse': HumanApprovalResponse
        })
    return models_module


# ============================================================================
# WebSocket Manager for real-time updates
# ============================================================================

class ConnectionManager:
    """Manages WebSocket connections for real-time updates."""
    
    def __init__(self):
        self.active_connections: list[WebSocket] = []
    
    async def connect(self, websocket: WebSocket):
        await websocket.accept()
        self.active_connections.append(websocket)
    
    def disconnect(self, websocket: WebSocket):
        if websocket in self.active_connections:
            self.active_connections.remove(websocket)
    
    async def broadcast(self, message: dict):
        for connection in self.active_connections:
            try:
                await connection.send_json(message)
            except:
                pass


manager = ConnectionManager()
current_workflow = None  # Will be CPTCodingWorkflow instance
workflow_task: Optional[asyncio.Task] = None
pending_approval: Optional[dict] = None
approval_event: Optional[asyncio.Event] = None
approval_response = None  # Will be HumanApprovalResponse instance


# ============================================================================
# FastAPI Application
# ============================================================================

@asynccontextmanager
async def lifespan(app: FastAPI):
    """Lifespan context manager."""
    yield

app = FastAPI(
    title="CPT Code Automation",
    description="AI-powered clinical note analysis for E/M coding compliance",
    version="1.0.0",
    lifespan=lifespan
)


# ============================================================================
# API Models
# ============================================================================

class WorkflowInput(BaseModel):
    clinical_note: str
    billed_cpt_codes: list[str]
    date_of_service: str = ""


class ApprovalInput(BaseModel):
    decision: str  # "accept" or "reject_and_retry"
    comments: str = ""


# ============================================================================
# HTML Template for UI
# ============================================================================

HTML_TEMPLATE = """
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>CPT Code Automation</title>
    <script src="https://cdn.tailwindcss.com"></script>
    <style>
        .agent-node {
            transition: all 0.3s ease;
        }
        .agent-node.active {
            transform: scale(1.05);
            box-shadow: 0 0 20px rgba(59, 130, 246, 0.5);
        }
        .agent-node.completed {
            border-color: #10b981;
            background-color: #d1fae5;
        }
        .event-log {
            max-height: 300px;
            overflow-y: auto;
        }
        .pulse {
            animation: pulse 2s infinite;
        }
        @keyframes pulse {
            0%, 100% { opacity: 1; }
            50% { opacity: 0.5; }
        }
    </style>
</head>
<body class="bg-gray-100 min-h-screen">
    <div class="container mx-auto px-4 py-8">
        <!-- Header -->
        <div class="text-center mb-8">
            <h1 class="text-4xl font-bold text-gray-800">🏥 CPT Code Automation</h1>
            <p class="text-gray-600 mt-2">AI-powered clinical note analysis for E/M coding compliance</p>
        </div>

        <div class="grid grid-cols-1 lg:grid-cols-3 gap-6">
            <!-- Left Column: Input -->
            <div class="lg:col-span-1">
                <div class="bg-white rounded-lg shadow-lg p-6">
                    <h2 class="text-xl font-semibold mb-4">📝 Input</h2>
                    
                    <div class="space-y-4">
                        <div>
                            <label class="block text-sm font-medium text-gray-700 mb-1">Clinical Note</label>
                            <textarea id="clinical-note" rows="10" 
                                class="w-full border rounded-lg p-3 text-sm"
                                placeholder="Paste clinical note here..."></textarea>
                        </div>
                        
                        <div>
                            <label class="block text-sm font-medium text-gray-700 mb-1">Billed CPT Code(s)</label>
                            <input type="text" id="billed-codes" 
                                class="w-full border rounded-lg p-2"
                                placeholder="e.g., 99213, 99214" value="99213">
                        </div>
                        
                        <button id="analyze-btn" onclick="startAnalysis()"
                            class="w-full bg-blue-600 text-white py-3 rounded-lg font-semibold hover:bg-blue-700 transition">
                            🚀 Analyze Note
                        </button>
                    </div>
                </div>

                <!-- Human Approval Panel (hidden by default) -->
                <div id="approval-panel" class="bg-yellow-50 border-2 border-yellow-400 rounded-lg shadow-lg p-6 mt-4 hidden">
                    <h2 class="text-xl font-semibold text-yellow-800 mb-4">⚠️ Human Approval Required</h2>
                    <div id="approval-info" class="text-sm text-gray-700 mb-4"></div>
                    <div class="space-y-3">
                        <textarea id="approval-comments" rows="2" 
                            class="w-full border rounded-lg p-2 text-sm"
                            placeholder="Comments (optional)"></textarea>
                        <div class="flex gap-3">
                            <button onclick="submitApproval('accept')"
                                class="flex-1 bg-green-600 text-white py-2 rounded-lg font-semibold hover:bg-green-700">
                                ✅ Accept
                            </button>
                            <button onclick="submitApproval('reject_and_retry')"
                                class="flex-1 bg-red-600 text-white py-2 rounded-lg font-semibold hover:bg-red-700">
                                ❌ Reject & Retry
                            </button>
                        </div>
                    </div>
                </div>
            </div>

            <!-- Middle Column: Workflow Visualization -->
            <div class="lg:col-span-1">
                <div class="bg-white rounded-lg shadow-lg p-6">
                    <h2 class="text-xl font-semibold mb-4">🔄 Workflow</h2>
                    
                    <!-- Workflow Graph -->
                    <div class="space-y-4">
                        <!-- Start -->
                        <div class="flex justify-center">
                            <div id="node-start" class="agent-node w-16 h-16 bg-green-100 border-2 border-green-500 rounded-full flex items-center justify-center">
                                <span class="text-2xl">▶️</span>
                            </div>
                        </div>
                        <div class="flex justify-center"><span class="text-gray-400">↓</span></div>
                        
                        <!-- Note Extractor -->
                        <div class="flex justify-center">
                            <div id="node-extractor" class="agent-node bg-blue-50 border-2 border-blue-300 rounded-lg p-4 w-48 text-center">
                                <div class="text-2xl mb-1">📋</div>
                                <div class="font-semibold text-blue-800">NoteExtractor</div>
                                <div class="text-xs text-gray-500">Extract facts</div>
                            </div>
                        </div>
                        <div class="flex justify-center"><span class="text-gray-400">↓</span></div>
                        
                        <!-- Note Processing -->
                        <div class="flex justify-center">
                            <div id="node-processing" class="agent-node bg-orange-50 border-2 border-orange-300 rounded-lg p-4 w-48 text-center">
                                <div class="text-2xl mb-1">⚙️</div>
                                <div class="font-semibold text-orange-800">NoteProcessing</div>
                                <div class="text-xs text-gray-500">E/M compliance</div>
                            </div>
                        </div>
                        <div class="flex justify-center"><span class="text-gray-400">↓</span></div>
                        
                        <!-- Reviewer -->
                        <div class="flex justify-center">
                            <div id="node-reviewer" class="agent-node bg-purple-50 border-2 border-purple-300 rounded-lg p-4 w-48 text-center">
                                <div class="text-2xl mb-1">✅</div>
                                <div class="font-semibold text-purple-800">Reviewer</div>
                                <div class="text-xs text-gray-500">Quality check</div>
                            </div>
                        </div>
                        <div class="flex justify-center"><span class="text-gray-400">↓</span></div>
                        
                        <!-- End -->
                        <div class="flex justify-center">
                            <div id="node-end" class="agent-node w-16 h-16 bg-gray-100 border-2 border-gray-400 rounded-full flex items-center justify-center">
                                <span class="text-2xl">🏁</span>
                            </div>
                        </div>
                    </div>
                    
                    <!-- Iteration Counter -->
                    <div class="mt-6 text-center">
                        <span class="text-sm text-gray-500">Iteration: </span>
                        <span id="iteration-count" class="font-bold text-lg">0</span>
                        <span class="text-sm text-gray-500"> / 3</span>
                    </div>
                    
                    <!-- Quality Score -->
                    <div class="mt-4">
                        <div class="flex justify-between text-sm mb-1">
                            <span>Quality Score</span>
                            <span id="quality-score">0.0</span>
                        </div>
                        <div class="w-full bg-gray-200 rounded-full h-3">
                            <div id="quality-bar" class="bg-blue-600 h-3 rounded-full transition-all" style="width: 0%"></div>
                        </div>
                    </div>
                </div>
                
                <!-- Event Log -->
                <div class="bg-white rounded-lg shadow-lg p-6 mt-4">
                    <h2 class="text-xl font-semibold mb-4">📜 Event Log</h2>
                    <div id="event-log" class="event-log font-mono text-xs space-y-1 bg-gray-900 text-green-400 p-3 rounded-lg">
                        <div class="text-gray-500">Waiting for workflow to start...</div>
                    </div>
                </div>
            </div>

            <!-- Right Column: Results -->
            <div class="lg:col-span-1">
                <div class="bg-white rounded-lg shadow-lg p-6">
                    <h2 class="text-xl font-semibold mb-4">📊 Results</h2>
                    
                    <!-- Status Badge -->
                    <div id="status-badge" class="mb-4 p-3 rounded-lg bg-gray-100 text-center">
                        <span class="text-gray-500">Ready to analyze</span>
                    </div>
                    
                    <!-- Tabs -->
                    <div class="border-b border-gray-200 mb-4">
                        <nav class="flex space-x-4">
                            <button onclick="showTab('extraction')" class="tab-btn px-3 py-2 text-sm font-medium text-blue-600 border-b-2 border-blue-600">
                                Extraction
                            </button>
                            <button onclick="showTab('processing')" class="tab-btn px-3 py-2 text-sm font-medium text-gray-500 hover:text-gray-700">
                                Processing
                            </button>
                            <button onclick="showTab('review')" class="tab-btn px-3 py-2 text-sm font-medium text-gray-500 hover:text-gray-700">
                                Review
                            </button>
                        </nav>
                    </div>
                    
                    <!-- Tab Content -->
                    <div id="tab-extraction" class="tab-content">
                        <pre id="extraction-result" class="bg-gray-50 p-3 rounded-lg text-xs overflow-auto max-h-96">
No extraction results yet
                        </pre>
                    </div>
                    <div id="tab-processing" class="tab-content hidden">
                        <pre id="processing-result" class="bg-gray-50 p-3 rounded-lg text-xs overflow-auto max-h-96">
No processing results yet
                        </pre>
                    </div>
                    <div id="tab-review" class="tab-content hidden">
                        <pre id="review-result" class="bg-gray-50 p-3 rounded-lg text-xs overflow-auto max-h-96">
No review results yet
                        </pre>
                    </div>
                </div>
            </div>
        </div>
    </div>

    <script>
        let ws = null;
        
        function connectWebSocket() {
            ws = new WebSocket(`ws://${window.location.host}/ws`);
            
            ws.onopen = () => {
                addLog('Connected to server', 'info');
            };
            
            ws.onmessage = (event) => {
                const data = JSON.parse(event.data);
                handleEvent(data);
            };
            
            ws.onclose = () => {
                addLog('Disconnected from server', 'error');
                setTimeout(connectWebSocket, 3000);
            };
        }
        
        function handleEvent(data) {
            const type = data.type;
            const payload = data.payload || {};
            
            addLog(`${type}: ${payload.message || ''}`, type.includes('error') ? 'error' : 'info');
            
            // Update workflow visualization
            if (type === 'agent_started') {
                setActiveNode(payload.agent_name);
            } else if (type === 'agent_completed') {
                setCompletedNode(payload.agent_name);
                updateResults(payload);
            } else if (type === 'iteration_started') {
                document.getElementById('iteration-count').textContent = payload.iteration || 0;
                resetNodes();
            } else if (type === 'workflow_completed') {
                setCompletedNode('end');
                updateStatus('completed', 'Completed');
            } else if (type === 'workflow_failed') {
                updateStatus('failed', 'Failed');
            } else if (type === 'human_approval_needed') {
                showApprovalPanel(payload);
            } else if (type === 'quality_update') {
                updateQualityScore(payload.score || 0);
            }
        }
        
        function setActiveNode(agentName) {
            const nodeMap = {
                'NoteExtractor': 'node-extractor',
                'NoteProcessing': 'node-processing',
                'Reviewer': 'node-reviewer',
                'Workflow': 'node-start'
            };
            const nodeId = nodeMap[agentName];
            if (nodeId) {
                document.getElementById(nodeId).classList.add('active', 'pulse');
            }
        }
        
        function setCompletedNode(agentName) {
            const nodeMap = {
                'NoteExtractor': 'node-extractor',
                'NoteProcessing': 'node-processing',
                'Reviewer': 'node-reviewer',
                'end': 'node-end'
            };
            const nodeId = nodeMap[agentName];
            if (nodeId) {
                const node = document.getElementById(nodeId);
                node.classList.remove('active', 'pulse');
                node.classList.add('completed');
            }
        }
        
        function resetNodes() {
            ['node-extractor', 'node-processing', 'node-reviewer', 'node-end'].forEach(id => {
                const node = document.getElementById(id);
                node.classList.remove('active', 'completed', 'pulse');
            });
        }
        
        function updateQualityScore(score) {
            document.getElementById('quality-score').textContent = score.toFixed(1);
            document.getElementById('quality-bar').style.width = (score * 10) + '%';
            
            const bar = document.getElementById('quality-bar');
            if (score >= 7) {
                bar.className = 'bg-green-500 h-3 rounded-full transition-all';
            } else if (score >= 5) {
                bar.className = 'bg-yellow-500 h-3 rounded-full transition-all';
            } else {
                bar.className = 'bg-red-500 h-3 rounded-full transition-all';
            }
        }
        
        function updateStatus(status, text) {
            const badge = document.getElementById('status-badge');
            const colors = {
                'running': 'bg-blue-100 text-blue-800',
                'completed': 'bg-green-100 text-green-800',
                'failed': 'bg-red-100 text-red-800',
                'pending': 'bg-yellow-100 text-yellow-800'
            };
            badge.className = `mb-4 p-3 rounded-lg text-center ${colors[status] || 'bg-gray-100'}`;
            badge.innerHTML = `<span class="font-semibold">${text}</span>`;
        }
        
        function updateResults(payload) {
            if (payload.agent_name === 'NoteExtractor' && payload.data?.extraction) {
                document.getElementById('extraction-result').textContent = 
                    JSON.stringify(payload.data.extraction, null, 2);
            } else if (payload.agent_name === 'NoteProcessing' && payload.data?.processing) {
                document.getElementById('processing-result').textContent = 
                    JSON.stringify(payload.data.processing, null, 2);
            } else if (payload.agent_name === 'Reviewer' && payload.data?.review) {
                document.getElementById('review-result').textContent = 
                    JSON.stringify(payload.data.review, null, 2);
                if (payload.data.review.quality_score) {
                    updateQualityScore(payload.data.review.quality_score);
                }
            }
        }
        
        function showApprovalPanel(payload) {
            const panel = document.getElementById('approval-panel');
            const info = document.getElementById('approval-info');
            info.innerHTML = `
                <p><strong>Iteration:</strong> ${payload.iteration || 'N/A'}</p>
                <p><strong>Quality Score:</strong> ${payload.reviewer_score?.toFixed(1) || 'N/A'}</p>
                <p><strong>Feedback:</strong> ${payload.reviewer_feedback || 'Review needed'}</p>
            `;
            panel.classList.remove('hidden');
            updateStatus('pending', 'Awaiting Human Approval');
        }
        
        function hideApprovalPanel() {
            document.getElementById('approval-panel').classList.add('hidden');
        }
        
        function addLog(message, type = 'info') {
            const log = document.getElementById('event-log');
            const time = new Date().toLocaleTimeString();
            const color = type === 'error' ? 'text-red-400' : type === 'success' ? 'text-green-400' : 'text-green-400';
            log.innerHTML += `<div class="${color}">[${time}] ${message}</div>`;
            log.scrollTop = log.scrollHeight;
        }
        
        function showTab(tabName) {
            document.querySelectorAll('.tab-content').forEach(t => t.classList.add('hidden'));
            document.querySelectorAll('.tab-btn').forEach(b => {
                b.classList.remove('text-blue-600', 'border-b-2', 'border-blue-600');
                b.classList.add('text-gray-500');
            });
            document.getElementById(`tab-${tabName}`).classList.remove('hidden');
            event.target.classList.add('text-blue-600', 'border-b-2', 'border-blue-600');
            event.target.classList.remove('text-gray-500');
        }
        
        async function startAnalysis() {
            const note = document.getElementById('clinical-note').value;
            const codes = document.getElementById('billed-codes').value;
            
            if (!note.trim()) {
                alert('Please enter a clinical note');
                return;
            }
            
            resetNodes();
            document.getElementById('event-log').innerHTML = '';
            updateStatus('running', 'Running...');
            addLog('Starting analysis...', 'info');
            
            try {
                const response = await fetch('/api/analyze', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        clinical_note: note,
                        billed_cpt_codes: codes.split(',').map(c => c.trim()),
                        date_of_service: ''
                    })
                });
                
                if (!response.ok) {
                    throw new Error('Analysis failed');
                }
                
                addLog('Analysis started successfully', 'success');
            } catch (error) {
                addLog(`Error: ${error.message}`, 'error');
                updateStatus('failed', 'Failed');
            }
        }
        
        async function submitApproval(decision) {
            const comments = document.getElementById('approval-comments').value;
            
            try {
                const response = await fetch('/api/approve', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ decision, comments })
                });
                
                if (response.ok) {
                    hideApprovalPanel();
                    addLog(`Human decision: ${decision}`, 'info');
                    updateStatus('running', 'Continuing...');
                }
            } catch (error) {
                addLog(`Approval error: ${error.message}`, 'error');
            }
        }
        
        // Initialize
        connectWebSocket();
    </script>
</body>
</html>
"""


# ============================================================================
# API Routes
# ============================================================================

@app.get("/", response_class=HTMLResponse)
async def get_ui():
    """Serve the UI."""
    return HTML_TEMPLATE


@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    """WebSocket endpoint for real-time updates."""
    await manager.connect(websocket)
    try:
        while True:
            data = await websocket.receive_text()
            # Handle any client messages if needed
    except WebSocketDisconnect:
        manager.disconnect(websocket)


@app.post("/api/analyze")
async def start_analysis(input_data: WorkflowInput):
    """Start the CPT coding analysis workflow."""
    global current_workflow, workflow_task, pending_approval, approval_event, approval_response
    
    # Lazy import
    wf = get_workflow_module()
    models = get_models_module()
    
    # Reset approval state
    pending_approval = None
    approval_event = asyncio.Event()
    approval_response = None
    
    async def on_event(event):
        """Handle workflow events."""
        global pending_approval
        
        message = {
            "type": event.event_type,
            "payload": {
                "agent_name": event.agent_name,
                "iteration": event.iteration,
                "message": event.message,
                "data": event.data
            }
        }
        await manager.broadcast(message)
        
        # Update quality score
        if event.event_type == "agent_completed" and event.agent_name == "Reviewer":
            if "review" in event.data:
                score = event.data["review"].get("quality_score", 0)
                await manager.broadcast({
                    "type": "quality_update",
                    "payload": {"score": score}
                })
    
    async def on_human_approval(request):
        """Handle human approval requests."""
        global pending_approval, approval_event, approval_response
        
        pending_approval = request.model_dump()
        await manager.broadcast({
            "type": "human_approval_needed",
            "payload": pending_approval
        })
        
        # Wait for human response
        approval_event.clear()
        await approval_event.wait()
        
        response = approval_response
        approval_response = None
        pending_approval = None
        
        return response
    
    # Create and run workflow
    current_workflow = wf.CPTCodingWorkflow(
        on_event=on_event,
        on_human_approval_needed=on_human_approval
    )
    
    async def run_workflow():
        billed = models.BilledInfo(billed_cpt=input_data.billed_cpt_codes)
        return await current_workflow.run(
            clinical_note=input_data.clinical_note,
            billed_info=billed
        )
    
    workflow_task = asyncio.create_task(run_workflow())
    
    return {"status": "started", "message": "Workflow started"}


@app.post("/api/approve")
async def submit_approval(input_data: ApprovalInput):
    """Submit human approval decision."""
    global approval_event, approval_response
    
    models = get_models_module()
    
    approval_response = models.HumanApprovalResponse(
        decision=input_data.decision,
        comments=input_data.comments
    )
    approval_event.set()
    
    return {"status": "submitted", "decision": input_data.decision}


@app.get("/api/status")
async def get_status():
    """Get current workflow status."""
    return {
        "is_running": workflow_task is not None and not workflow_task.done(),
        "pending_approval": pending_approval is not None
    }


# ============================================================================
# Main
# ============================================================================

if __name__ == "__main__":
    import argparse
    
    parser = argparse.ArgumentParser(description="CPT Code Automation Web UI")
    parser.add_argument("--port", "-p", type=int, default=8090, help="Port to run the server on (default: 8090)")
    parser.add_argument("--host", type=str, default="0.0.0.0", help="Host to bind to (default: 0.0.0.0)")
    args = parser.parse_args()
    
    print("=" * 60)
    print("🏥 CPT Code Automation - Web UI")
    print("=" * 60)
    print(f"Starting server at http://localhost:{args.port}")
    print("Open your browser to access the workflow visualization")
    print("=" * 60)
    
    uvicorn.run(app, host=args.host, port=args.port)
