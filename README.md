# CPT Code Automation - Agentic Solution

An AI-powered agentic solution for parsing clinical notes, extracting CPT coding-relevant facts, and detecting potential undercoding or overcoding issues. Built using the **Microsoft Agent Framework SDK**.

## 🏗️ Architecture

This solution implements a multi-agent workflow with three specialized agents:

```
┌─────────────────────────────────────────────────────────────────────────┐
│                         CPT Code Automation Workflow                      │
├─────────────────────────────────────────────────────────────────────────┤
│                                                                          │
│   ┌─────────────┐      ┌─────────────┐      ┌─────────────┐            │
│   │  Clinical   │      │  Extracted  │      │  Processing │            │
│   │    Note     │─────▶│    Facts    │─────▶│   Result    │            │
│   └─────────────┘      └─────────────┘      └─────────────┘            │
│         │                    │                    │                     │
│         ▼                    ▼                    ▼                     │
│   ┌─────────────┐      ┌─────────────┐      ┌─────────────┐            │
│   │    Note     │      │    Note     │      │  Reviewer   │            │
│   │  Extractor  │      │ Processing  │      │    Agent    │            │
│   │   (GPT-4o)  │      │ (o1-preview)│      │ (o1-preview)│            │
│   └─────────────┘      └─────────────┘      └─────────────┘            │
│                                                    │                    │
│                              ┌────────────────────┼────────────────┐   │
│                              ▼                    ▼                ▼   │
│                         ┌────────┐          ┌─────────┐      ┌──────┐ │
│                         │ Accept │          │ Needs   │      │Escala│ │
│                         │        │          │Revision │      │  te  │ │
│                         └────────┘          └────┬────┘      └──┬───┘ │
│                              │                   │               │     │
│                              ▼                   ▼               ▼     │
│                         ┌────────┐          ┌─────────┐    ┌────────┐ │
│                         │  END   │◀─────────│Loop Back│    │ Human  │ │
│                         │        │          │         │    │ Review │ │
│                         └────────┘          └─────────┘    └────────┘ │
│                                                                        │
└─────────────────────────────────────────────────────────────────────────┘
```

### Agents

1. **NoteExtractor Agent** (`agents/note_extractor.py`)
   - Uses GPT-4o (chat completion model) for efficient extraction
   - Extracts coding-relevant facts: problems, data reviewed, risk factors, procedures, time
   - Provides evidence quotes from the clinical note
   - Identifies missing information and red flags

2. **NoteProcessing Agent** (`agents/note_processing.py`)
   - Uses o1-preview (reasoning model) for accurate compliance assessment
   - Applies 2021+ E/M coding guidelines
   - Determines MDM complexity level
   - Evaluates time-based leveling (if documented)
   - Flags potential undercoding/overcoding

3. **Reviewer Agent** (`agents/reviewer.py`)
   - Uses o1-preview (reasoning model) for thorough quality assessment
   - Evaluates extraction completeness and processing accuracy
   - Assigns quality score (1-10)
   - Provides actionable feedback for revision
   - Decides: Accept / Needs Revision / Escalate to Human

## 🔄 Workflow Logic

1. **First Iteration**: Agents can auto-loop if quality score < 7
2. **Subsequent Iterations**: Require human approval before continuing
3. **Escalation**: If score remains low after iteration, escalate to human
4. **Human Decision**: Accept (complete workflow) or Reject (continue iteration)

## 📁 Project Structure

```
CPTCodeAutomation/
├── agents/
│   ├── __init__.py
│   ├── note_extractor.py      # Extraction agent
│   ├── note_processing.py     # Processing agent
│   └── reviewer.py            # Reviewer agent
├── app.py                     # Streamlit GUI
├── config.py                  # Configuration settings
├── models.py                  # Pydantic data models
├── prompts.py                 # Agent prompts
├── workflow.py                # Workflow orchestration
├── requirements.txt           # Dependencies
├── .env.example              # Environment variables template
└── README.md                 # This file
```

## 🚀 Getting Started

### Prerequisites

- Python 3.10+
- Azure OpenAI deployment with:
  - GPT-4o (or similar chat model)
  - o1-preview (or similar reasoning model)
- Azure CLI (for authentication)

### Installation

1. **Clone and navigate to the project**:
   ```bash
   cd CPTCodeAutomation
   ```

2. **Create virtual environment**:
   ```bash
   python -m venv .venv
   .venv\Scripts\activate  # Windows
   # or
   source .venv/bin/activate  # Linux/Mac
   ```

3. **Install dependencies**:
   ```bash
   pip install -r requirements.txt
   ```

4. **Configure environment**:
   ```bash
   copy .env.example .env
   # Edit .env with your Azure OpenAI credentials
   ```

### Running the Application

**Option 1: Web-based Workflow UI (Recommended)**
```bash
python web_ui.py
```
This launches a web-based UI at http://localhost:8090 with:
- Interactive workflow graph visualization
- Real-time execution monitoring  
- Human-in-the-loop approval interface
- WebSocket-based live updates

**Option 2: Custom Streamlit GUI**
```bash
streamlit run app.py
```

**Option 3: Command Line**
```bash
python workflow.py
```

**Option 4: Agent Framework DevUI (if compatible)**
```bash
devui ./devui_agents --port 8090
```
Note: DevUI requires compatible package versions. If you encounter import errors, use Option 1 or 2 instead.

## 🔧 Configuration

Edit `config.py` or set environment variables:

| Variable | Description | Default |
|----------|-------------|---------|
| `AZURE_OPENAI_ENDPOINT` | Azure OpenAI endpoint URL | Required |
| `AZURE_OPENAI_API_KEY` | API key (or use Azure CLI auth) | Optional |
| `AZURE_OPENAI_CHAT_DEPLOYMENT` | Chat model deployment name | `gpt-4o` |
| `AZURE_OPENAI_REASONING_DEPLOYMENT` | Reasoning model deployment | `o1-preview` |

### Workflow Settings

```python
workflow:
  max_iterations: 3          # Maximum iteration attempts
  quality_threshold: 7.0     # Score needed for auto-acceptance
  human_approval_after_iteration: 1  # Require human after this iteration
```

## 📊 GUI Features

The Streamlit application provides:

- **Input Tab**: Enter clinical note and billed CPT codes
- **Results Tab**: View extraction, processing, and review results
- **Workflow Tab**: Interactive workflow visualization with iteration history
- **Event Log Tab**: Real-time event stream with export capability

### Workflow Visualization

The GUI displays:
- Agent execution flow with current agent highlighting
- Quality score gauge with threshold indicator
- Iteration history chart showing score progression
- Human approval interface when escalation occurs

## 🧪 Testing

Run the included sample in workflow.py:

```bash
python workflow.py
```

This processes a sample clinical note demonstrating:
- Chest tightness with exertion (acute concern)
- Type 2 diabetes (chronic, stable)
- Multiple data elements (external note, independent historian)
- Time documentation (34 minutes)

## 📝 Sample Output

```json
{
  "discrepancy_flag": "undercoded",
  "supported_em_level_by_mdm": "moderate",
  "supported_em_level_by_time": "30-39 min established range",
  "confidence": 0.82,
  "reasoning_summary": "Documentation supports moderate decision complexity...",
  "coder_actions": [
    "Confirm encounter qualifies as established office/outpatient visit",
    "Validate time documentation compliance",
    "Apply internal MDM rubric to confirm moderate level"
  ]
}
```

## 🔐 Security Considerations

- Use Azure Managed Identity in production
- Never commit `.env` files with credentials
- Follow HIPAA guidelines for clinical data handling
- Implement proper audit logging for compliance

## 📚 References

- [Microsoft Agent Framework SDK](https://github.com/microsoft/agent-framework)
- [2021 E/M Guidelines (CMS)](https://www.cms.gov/Medicare/Medicare-Fee-for-Service-Payment/PhysicianFeeSched/Evaluation-and-Management-Visits)
- [CPT Coding Guidelines (AMA)](https://www.ama-assn.org/practice-management/cpt)

## 📄 License

This project is provided for educational and demonstration purposes.

---

Built with ❤️ using Microsoft Agent Framework SDK
