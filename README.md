# Autonomous CI/CD Healing Agent

A local web application prototype for scanning a GitHub repository's Python files, asking a local LLM for fixes, and pushing successful changes to a new branch.

> **Prototype and safety notice:** This project executes Python files from the repository you submit and may install that repository's dependencies into the active Python environment. Only use repositories you own or trust. Until execution is isolated, test with a disposable repository and a container/VM; do not point it at production or sensitive repositories.

## What the project does final

The browser UI accepts a GitHub HTTPS URL and submits it to the local Python server. The server starts a background job and streams log/status events to the UI. The current workflow is:

1. Clone the repository into `backend/repo/<repository-name>`; if that directory already exists, attempt to pull `origin/main`.
2. Find a likely Python entry file and scan Python files for syntax errors and runtime failures.
3. For files reported with errors, request a complete replacement file from the configured LLM and try up to five fixes per file.
4. Build a basic Python import-dependency graph, derive an execution order, and run Python files to check for runtime errors.
5. If the final execution check succeeds, create a timestamped `ai-fix-*` branch, commit the repository changes, and push that branch to `origin`. It does **not** create a pull request.

The scan and execution checks are heuristic. A successful run is not proof that the repository's tests pass or that a generated fix is correct.

## Current stack and graph implementation

- **Backend:** Python standard-library HTTP server, GitPython, `python-dotenv`, and `requests`.
- **Frontend:** Static HTML, CSS, and JavaScript served by the Python server. There is no separate Node/npm build or frontend server.
- **LLM:** Ollama's local HTTP API at `http://localhost:11434/api/chat`; the model name `llama3` is hard-coded in `backend/services/ai_service.py`.
- **Repository graph:** `backend/agents/execution_agent.py` extracts Python imports and uses a depth-first traversal to produce an approximate execution order. This is a basic dependency graph, **not** a LangGraph workflow or a general-purpose project/build graph.

The `GROQ_API_KEY` environment variable is not used by the current LLM service. `GITHUB_TOKEN` is read by the clone agent for private-repository cloning; pushing also requires working GitHub write credentials for the target repository.

## Project layout

```text
.
├── README.md
├── frontend/
│   ├── index.html          # UI markup
│   ├── app.js              # UI behavior, API calls, live job stream
│   ├── styles.css          # UI styles
│   └── robot.json          # UI telemetry/animation data
└── backend/
    ├── main.py             # Local HTTP server, API, static file serving, job stream
    ├── autonomous_agent.py # Clone → scan/fix → run → branch/commit/push workflow
    ├── agents/
    │   ├── repo_agent.py
    │   ├── scanner_agent.py
    │   ├── ai_fix_agent.py
    │   ├── patch_agent.py
    │   ├── execution_agent.py
    │   ├── commit_agent.py
    │   └── report_agent.py
    ├── services/
    │   └── ai_service.py   # Ollama request
    └── repo/               # Local clone destination, created/used at runtime
```

## Run locally on Windows

### Prerequisites

- Git for Windows
- Python 3 (Python 3.10 or newer is a practical choice; the project does not pin or declare a supported version)
- Ollama, with the `llama3` model available
- A GitHub account and write access to the target repository if you want to push a branch

### 1. Set up Python dependencies

Open PowerShell at the project root:

```powershell
cd .\backend
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install GitPython python-dotenv requests
```

If PowerShell prevents virtual-environment activation, use the Python executable directly instead:

```powershell
.\.venv\Scripts\python.exe -m pip install GitPython python-dotenv requests
```

There is currently no `requirements.txt` or pinned dependency lock file. The commands above install the direct third-party imports used by the backend.

### 2. Start Ollama

Make sure Ollama is running and the configured model is downloaded:

```powershell
ollama pull llama3
ollama run llama3
```

Keep Ollama running. If Ollama is already running as a background service on your machine, downloading the model is sufficient. The backend currently has no configurable Ollama URL, model, or request timeout.

### 3. Start the application

In another PowerShell window, from the project root:

```powershell
cd .\backend
.\.venv\Scripts\Activate.ps1
python main.py
```

Open **http://127.0.0.1:8000** in your browser. The backend serves both the UI and API, so do not open `frontend/index.html` directly or start a separate frontend dev server.

To analyze a private repository, make `GITHUB_TOKEN` available to the backend process. For example, set it in that PowerShell window before starting the server:

```powershell
$env:GITHUB_TOKEN = "your-token"
python main.py
```

Use a narrowly scoped token and do not commit it. The token is for private cloning; verify Git push credentials and repository write access before expecting a branch push to succeed.

### Stop the application

Press `Ctrl+C` in the window running `python main.py`. Stop Ollama separately if you started it interactively.

## Run the workflow without the web UI

With the Python dependencies, Ollama, and GitHub access configured, run this from the backend directory:

```powershell
cd .\backend
.\.venv\Scripts\python.exe .\autonomous_agent.py https://github.com/owner/repository
```

The input must be a GitHub HTTPS repository URL. This command uses the same clone, code execution, fix, and push behavior as the web job.

## Local API

The frontend uses these endpoints on the same origin:

| Method | Path | Purpose |
|---|---|---|
| `POST` | `/api/analyze` | Start a job. JSON body: `{"repo_url":"https://github.com/owner/repository"}`. Returns a `job_id`. |
| `GET` | `/api/jobs/{job_id}` | Get the job status and log count. |
| `GET` | `/api/jobs/{job_id}/stream` | Receive log and status events using Server-Sent Events. |

Jobs and logs are held in process memory, so they are lost when the server exits. This server binds to `127.0.0.1:8000` and is intended for local development, not public deployment.

## Current readiness and limitations

**Assessment: an early-stage local prototype / demo, not ready for untrusted repositories or production use.** The main user-facing flow exists, but several important reliability and safety pieces are missing:

- The scanner supports Python files only. It compiles and executes files individually; importing a module can trigger side effects, and some valid projects cannot be checked this way.
- Repository code is executed directly on the host. A `requirements.txt` in the submitted repository may be installed into the active environment; dependency installation errors are not reliably treated as fatal.
- The LLM can replace whole files. The workflow does not provide a robust test suite, diff review, approval gate, rollback, or proof that a fix preserves intended behavior.
- A successful check automatically commits all repository changes and attempts to push. It does not open a PR or ask for approval first.
- The dependency graph is a simple Python import approximation, not a workflow orchestrator, and it does not model non-Python build/test dependencies.
- There is no declared dependency manifest, automated test suite, CI configuration, Dockerfile, Compose setup, persistent job store, or deployment/authentication layer for the web API.
- The LLM endpoint and model are hard-coded, and the backend has no configured timeouts/retries for LLM calls.
- The repository currently tracks a local virtual environment and generated bytecode. `.gitignore` now prevents adding these and local `.env` files as new untracked files, but ignore rules do not remove files already tracked; those need a separate, deliberate repository cleanup.

## Suggested next steps toward Docker and LLM readiness

1. **Make the workflow testable:** add a dependency manifest, unit tests for the scanner/graph/patch/branch logic, and CI checks.
2. **Isolate execution first:** run repository code and dependency installation in short-lived, resource-limited containers with no host mounts or credentials. Pass only the minimum required network access.
3. **Add review and write controls:** show a diff, require explicit approval before commit/push, use a dedicated least-privilege GitHub credential, and create a PR rather than pushing automatically.
4. **Harden orchestration:** define explicit scan, test, repair, validation, and approval stages; bound retries/timeouts; persist job state; and validate patches against the repository's own test/lint commands.
5. **Make the LLM configurable:** use environment-based provider/model/endpoint settings, validate structured output, limit prompt size, handle unavailable providers, and keep secrets out of logs and Git.
6. **Containerize the app:** add backend and frontend/runtime Docker configuration, a Compose setup for the app and Ollama (or a remote provider), health checks, and documented secret handling. Keep analyzed repositories in disposable isolated storage rather than the application image.

These are recommendations, not features currently implemented.
