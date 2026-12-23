# Autonomous CI/CD Healing Agent

A local Python application that scans Python repositories, requests targeted repairs from Groq Cloud, validates and applies proposed changes, runs the project files, and pushes successful changes to a new Git branch.

> **Safety:** This project executes code from repositories you submit. It may also install a repository's dependencies into the active Python environment. Use repositories you own or trust, and test with disposable repositories. Execution is not isolated in Docker or another sandbox; do not use this application with untrusted or sensitive code.

## Contents hd

- [Architecture and workflow](#architecture-and-workflow)
- [Implemented capabilities](#implemented-capabilities)
- [Dependency analysis](#dependency-analysis)
- [Project layout](#project-layout)
- [Setup](#setup)
- [Run the application](#run-the-application)
- [Run tests](#run-tests)
- [Current limitations](#current-limitations)
- [Planned roadmap](#planned-roadmap)

## Architecture and workflow

The backend is Python. The command-line workflow is in `backend/autonomous_agent.py`; the optional browser interface is served by the standard-library HTTP server in `backend/main.py`. Both start the same repository-processing workflow.

```mermaid
flowchart TD
    CLI[CLI: autonomous_agent.py] --> Workflow[Autonomous repair workflow]
    Browser[Browser UI] --> API[backend/main.py HTTP API]
    API --> Jobs[In-memory job and background thread]
    Jobs --> Workflow
    Workflow --> Clone[Clone or update repository]
    Clone --> Scan[Syntax and per-file runtime scan]
    Scan --> Fix[Construct repair prompt]
    Fix --> Groq[Groq Cloud chat completions API]
    Groq --> Validate[Validate candidate repair]
    Validate --> Apply[Atomic write and post-write validation]
    Apply --> Analyze[AST dependency analysis and execution ordering]
    Analyze --> Execute[Execute Python files]
    Execute -->|Successful| Git[Create branch, commit, push]
    Execute -->|Errors remain| Stop[Skip push]
```

The CLI flow clones a repository through `backend/agents/repo_agent.py`, scans Python source with `backend/agents/scanner_agent.py`, and asks `backend/agents/ai_fix_agent.py` for a complete proposed replacement of each file that reports an error. The AI provider is implemented in `backend/services/ai_service.py` using the OpenAI Python SDK with Groq's compatible endpoint. The default model is `openai/gpt-oss-120b`; set `GROQ_MODEL` to override it. The service reads `GROQ_API_KEY` from the process environment or `backend/.env`.

`backend/agents/patch_agent.py` validates each candidate through `backend/agents/repair_validation.py` before writing it. Accepted files are written atomically, then checked again; if post-write checks fail, the original bytes are restored. The workflow allows up to five AI attempts per file and stops early when an identical response repeats.

After repairs, `backend/agents/execution_agent.py` installs dependencies if the submitted repository has a `requirements.txt`, analyzes Python imports, orders files, and executes them. If execution succeeds, `backend/agents/commit_agent.py` creates a timestamped `ai-fix-*` branch, stages all repository changes, commits them, and pushes the branch to `origin`. It does not open a pull request or ask for approval before pushing.

### Web interface

The static files in `frontend/` are served by `backend/main.py`; no separate Node build or frontend server is required. The server binds to `127.0.0.1:8000`. A `POST /api/analyze` request starts a daemon thread and returns a job ID. The UI receives log and status events through Server-Sent Events and can query job status. Job state and logs are held in process memory and disappear when the server exits.

The web API accepts GitHub HTTPS repository URLs. The CLI accepts a repository URL passed to GitPython and is not restricted by the web API's GitHub URL check.

## Implemented capabilities

### AI repair safeguards

The repair prompt requests the smallest targeted edit and asks the model to preserve imports, dynamic imports, signatures, comments, configuration reads, input calls, module boundaries, and unrelated behavior. The validator checks for suspicious changes including:

- Removed or added import relationships, unless the reported error supports the change.
- Changed function signatures, unless the error indicates that a signature change is needed.
- Removed `input()` calls or hardcoded replacements of values read from input or environment configuration.
- New duplicate top-level functions or classes across Python modules.
- Added fallback implementations around imports and removed comments.
- Changes to Python files outside the target repair scope.

These are static safeguards, not a proof of semantic equivalence. They do not detect every behavior change or guarantee that a repair is correct. A candidate that passes validation is still subject to project execution, which itself is not a substitute for the repository's own test suite.

### Dependency analysis

`backend/agents/execution_agent.py` parses Python files with the standard-library `ast` module and builds a repository-local graph with edges directed from a file to its dependencies. It recognizes:

- Absolute imports, including `import` and `from ... import ...` forms.
- Relative imports using the import level and package path.
- Aliased imports.
- Literal dynamic module names passed to `importlib.import_module()` and `__import__()`, including supported aliases.
- Package `__init__.py` files, nested packages, and namespace-package directories.

The graph keeps static and literal dynamic edges separately in its analysis result, reports unresolved repository-local imports and external imports, and avoids treating external libraries as local graph nodes unless their source files are present in the repository. A deterministic depth-first traversal places dependencies before importers and raises a dependency-cycle error when it finds a cycle. The entry file is selected heuristically and moved to the end of the execution list when identified. The module mapper accounts for namespace-package directories, but the current tests do not include a dedicated namespace-package regression case.

This is static import analysis. It cannot resolve variable-based or runtime-generated imports, and it does not model every Python import hook, plugin loader, build system, or non-Python dependency.

## Project layout

```text
.
+-- README.md
+-- frontend/
|   +-- index.html
|   +-- app.js
|   +-- styles.css
|   `-- robot.json
`-- backend/
    +-- main.py                  # Local HTTP server, API, static files, jobs, SSE
    +-- autonomous_agent.py      # CLI workflow entry point
    +-- config.py
    +-- requirements.txt         # Runtime dependencies
    +-- requirements-dev.txt     # Runtime dependencies plus pytest
    +-- agents/
    |   +-- repo_agent.py
    |   +-- scanner_agent.py
    |   +-- ai_fix_agent.py
    |   +-- repair_validation.py
    |   +-- patch_agent.py
    |   +-- execution_agent.py
    |   +-- commit_agent.py
    |   `-- report_agent.py
    +-- services/
    |   `-- ai_service.py        # Groq Cloud client
    `-- tests/
        +-- test_ai_service.py
        +-- test_execution_dependencies.py
        +-- test_repair_intelligence.py
        `-- test_end_to_end_workflow.py
```

At runtime, the repository agent uses a `repo/` directory relative to the backend process's working directory. The normal commands below run from `backend/`, so clones are stored under `backend/repo/`.

## Setup

### Prerequisites

- Git installed and available on `PATH`.
- Python 3. The active project environment was verified with Python 3.12.5; the repository does not declare a formal supported-version range.
- A Groq API key for live AI repairs. Automated tests mock provider responses and do not require a key.
- Git credentials with permission to push to the selected repository if you run a workflow that reaches the commit-and-push stage.

### Create an environment and install dependencies

From the project root, in PowerShell:

```powershell
Set-Location .\backend
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements-dev.txt GitPython
```

`backend/requirements.txt` declares `openai` and `python-dotenv`. `backend/requirements-dev.txt` includes those runtime requirements and `pytest`. The source also imports GitPython (`git`), but neither manifest declares it, so the install command includes `GitPython` explicitly.

### Configure Groq

Create `backend/.env` or set these variables in the process environment. Do not commit the key or paste it into source code.

```dotenv
GROQ_API_KEY=<your Groq API key>
# Optional; the source default is openai/gpt-oss-120b.
GROQ_MODEL=openai/gpt-oss-120b
```

`backend/services/ai_service.py` loads `backend/.env` by a path relative to its own source file, so this file is found whether the application is started from the project root or from `backend/`. A `GROQ_MODEL` environment variable overrides the default model.

The repository's `.gitignore` excludes `.env` files. There is no checked-in `.env.example`; create the local file using the variable names above and keep its secret values private.

## Run the application

### Web interface

From the project root:

```powershell
Set-Location .\backend
.\.venv\Scripts\python.exe .\main.py
```

Open [http://127.0.0.1:8000](http://127.0.0.1:8000). Stop the server with `Ctrl+C`.

The browser sends `POST /api/analyze` with JSON such as:

```json
{"repo_url":"https://github.com/owner/repository"}
```

The response contains a `job_id`. The UI uses `GET /api/jobs/{job_id}` for status and `GET /api/jobs/{job_id}/stream` for Server-Sent Events carrying log and status updates.

### CLI workflow

From the project root:

```powershell
Set-Location .\backend
.\.venv\Scripts\python.exe .\autonomous_agent.py https://github.com/owner/repository.git
```

The CLI runs the same clone, scan, repair, validation, execution, and conditional push workflow without the web UI. The repository agent reads `GITHUB_TOKEN` for its private HTTPS clone fallback. The push uses the configured Git remote and credentials available to Git on the machine; a token used for clone fallback does not by itself establish that push credentials are configured.

## Run tests

From the project root, in PowerShell:

```powershell
Set-Location .\backend
.\.venv\Scripts\python.exe -m pytest -q
```

The suite covers the Groq client with mocked API responses, AST dependency analysis, AI repair validation, and end-to-end workflow integration. The latest recorded result is **46 passed in 52.06 seconds**.

The integration tests create temporary local Git repositories and local bare remotes. They verify cloning, mocked repair generation, patch validation, project execution, commit and push, harmful-patch rejection, skipped pushes for unsuccessful repairs, and push-failure handling. They do not call Groq or GitHub. A verified push to a temporary local bare remote is not a test of GitHub authentication, permissions, or remote behavior, and the mocked AI tests are not a live Groq end-to-end test.

## Current limitations

- Python source files only; other languages and mixed-language build workflows are not supported as repair targets.
- Python files are compiled and executed individually. Import-time side effects, interactive input, process-global setup, and application entry-point assumptions can make this check misleading or disruptive.
- Execution and dependency installation run on the host environment. The scanner gives each file's runtime check a five-second timeout, and the dependency-ordered execution gives each file a 20-second timeout. Dependency installation runs without a timeout and may install packages into the active environment; it is not isolated. There are no configured CPU, memory, filesystem, or network restrictions.
- The dependency graph is based on statically visible imports. Runtime-generated imports and framework-specific discovery are not reliably represented.
- Validation detects selected structural and behavior-risk patterns but cannot prove semantic preservation or replace project-specific tests.
- A successful execution check automatically stages all repository changes, commits them, and attempts to push. There is no approval gate, diff review, or pull-request creation.
- Web jobs, logs, and status are process-local and in-memory. The local HTTP server has no user authentication or persistent job store and is not intended for public deployment.
- Framework-aware test discovery, production-grade job management, and observability are not implemented.

## Planned roadmap

The following items are future work and are **not implemented**:

1. Docker-based isolated execution.
2. CPU, memory, time, filesystem, and network restrictions for analyzed code.
3. Framework-aware test and project-type detection.
4. Regression intelligence beyond the current repair validation checks.
5. LangGraph orchestration.
6. GitHub Pull Request automation and review controls.
7. Persistent production job management and observability.
8. Multi-language analysis and repair.
