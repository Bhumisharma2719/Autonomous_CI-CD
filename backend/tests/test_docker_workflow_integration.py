"""Real-daemon tests for the production scanner and execution-agent entry points."""

from pathlib import Path
import subprocess
import uuid

import pytest

from agents.execution_agent import run_python_project
from agents.scanner_agent import scan_repo
from services.docker_execution_config import DockerExecutionConfig
from services.docker_execution_service import DockerExecutionService, DockerUnavailableError


pytestmark = pytest.mark.docker_integration


def _docker(args, timeout=15):
    config = DockerExecutionConfig.from_env()
    return subprocess.run(
        [config.docker_binary, *args],
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


@pytest.fixture
def real_docker(tmp_path):
    service = DockerExecutionService()
    try:
        service.check_docker_available()
    except DockerUnavailableError as exc:
        pytest.skip(f"real Docker workflow test requires a reachable Linux Docker daemon: {exc}")

    config = DockerExecutionConfig.from_env()
    image = _docker(["image", "inspect", config.image])
    if image.returncode != 0:
        pytest.skip(
            f"real Docker workflow test requires local image {config.image!r}; "
            "build backend/docker/Dockerfile.execution first"
        )

    yield service

    containers = _docker(
        ["ps", "-a", "--filter", "name=ci-healer-exec-", "--format", "{{.Names}}"]
    )
    assert containers.returncode == 0, containers.stderr
    remaining = [name for name in containers.stdout.splitlines() if name.strip()]
    assert remaining == [], f"Docker execution containers remain after test: {remaining}"


def _write_repo(root, sources):
    for relative, source in sources.items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(source, encoding="utf-8")


def test_real_workflow_scans_and_executes_dependency_ordered_repository(
    real_docker, tmp_path, capsys
):
    repo = tmp_path / "repository"
    repo.mkdir()
    _write_repo(
        repo,
        {
            "main.py": (
                "from pkg.calculator import add\n"
                "if __name__ == '__main__':\n"
                "    print('REAL_DOCKER_RESULT=' + str(add(20, 22)))\n"
            ),
            "pkg/__init__.py": "",
            "pkg/calculator.py": (
                "from typing import TYPE_CHECKING\n"
                "if TYPE_CHECKING:\n"
                "    from .helper import OFFSET\n"
                "def add(left, right): return left + right\n"
            ),
            "pkg/helper.py": "OFFSET = 0\n",
        },
    )

    scan_results = scan_repo(str(repo))
    assert len(scan_results) == 4
    assert set(scan_results.values()) == {"OK"}

    result = run_python_project(str(repo))
    output = capsys.readouterr().out
    assert result == "No errors"
    assert "REAL_DOCKER_RESULT=42" in output
    helper_position = output.index("Running: pkg/helper.py")
    calculator_position = output.index("Running: pkg/calculator.py")
    main_position = output.index("Running: main.py")
    assert helper_position < calculator_position < main_position


def test_real_scanner_reports_syntax_error_from_container(real_docker, tmp_path):
    repo = tmp_path / "syntax-repository"
    repo.mkdir()
    (repo / "broken.py").write_text("if True\n    print('broken')\n", encoding="utf-8")

    results = scan_repo(str(repo))
    assert len(results) == 1
    assert "SyntaxError" in next(iter(results.values()))


def test_real_execution_reports_runtime_failure_and_removes_container(
    real_docker, tmp_path
):
    repo = tmp_path / "runtime-repository"
    repo.mkdir()
    (repo / "main.py").write_text(
        "raise RuntimeError('REAL_DOCKER_RUNTIME_FAILURE')\n", encoding="utf-8"
    )

    result = run_python_project(str(repo))
    assert result.startswith("File: main.py\n")
    assert "REAL_DOCKER_RUNTIME_FAILURE" in result


def test_real_execution_reports_unavailable_external_dependency(real_docker, tmp_path, capsys):
    repo = tmp_path / "dependency-repository"
    repo.mkdir()
    (repo / "main.py").write_text(
        "import ci_healer_missing_dependency_" + uuid.uuid4().hex + "\n",
        encoding="utf-8",
    )

    result = run_python_project(str(repo))
    assert result.startswith("File: main.py\n")
    assert "ModuleNotFoundError" in result
    assert "No package was installed" in capsys.readouterr().out


def test_real_container_hides_host_environment_and_isolates_writes(
    real_docker, tmp_path, monkeypatch, capsys
):
    repo = tmp_path / "isolation-repository"
    repo.mkdir()
    token = uuid.uuid4().hex
    canary_name = f"CI_HEALER_HOST_CANARY_{token.upper()}"
    host_write_marker = tmp_path / f"host-write-{token}.txt"
    container_tmp_name = f"docker-workflow-tmp-{token}.txt"
    monkeypatch.setenv(canary_name, f"SECRET_{token}")

    source = (
        "import os\n"
        "from pathlib import Path\n"
        f"print('CANARY=' + os.getenv({canary_name!r}, 'ABSENT'))\n"
        f"Path('/tmp/{container_tmp_name}').write_text('container-only', encoding='utf-8')\n"
        "try:\n"
        f"    Path('/etc/{token}').write_text('blocked', encoding='utf-8')\n"
        "except OSError:\n"
        "    print('OUTSIDE_WORKSPACE_WRITE_BLOCKED')\n"
        f"Path({str(host_write_marker)!r}).write_text('host-write', encoding='utf-8')\n"
    )
    (repo / "main.py").write_text(source, encoding="utf-8")

    result = run_python_project(str(repo))
    assert result == "No errors"
    assert not host_write_marker.exists()
    output = capsys.readouterr().out
    assert "CANARY=ABSENT" in output
    assert "OUTSIDE_WORKSPACE_WRITE_BLOCKED" in output

    # Run through the scanner too; it must use the same isolated execution service.
    assert scan_repo(str(repo)) == {str(repo / "main.py"): "OK"}


def test_real_container_has_no_outbound_network(real_docker, tmp_path, capsys):
    repo = tmp_path / "network-repository"
    repo.mkdir()
    source = (
        "import socket\n"
        "try:\n"
        "    connection = socket.create_connection(('1.1.1.1', 443), timeout=2)\n"
        "except OSError:\n"
        "    print('REAL_DOCKER_NETWORK_BLOCKED')\n"
        "else:\n"
        "    connection.close()\n"
        "    print('REAL_DOCKER_NETWORK_CONNECTED')\n"
    )
    (repo / "main.py").write_text(source, encoding="utf-8")

    result = run_python_project(str(repo))
    assert result == "No errors"
    output = capsys.readouterr().out
    assert "REAL_DOCKER_NETWORK_BLOCKED" in output
    assert "REAL_DOCKER_NETWORK_CONNECTED" not in output


def test_real_timeout_returns_failure_and_cleans_container(real_docker, tmp_path, monkeypatch):
    repo = tmp_path / "timeout-repository"
    repo.mkdir()
    (repo / "main.py").write_text("import time\ntime.sleep(30)\n", encoding="utf-8")
    monkeypatch.setenv("DOCKER_EXECUTION_TIMEOUT_SECONDS", "0.5")

    result = run_python_project(str(repo))
    assert result == "TimeoutError: main.py stuck."


def test_unavailable_docker_fails_closed_without_host_execution(tmp_path, monkeypatch):
    repo = tmp_path / "unavailable-repository"
    repo.mkdir()
    token = uuid.uuid4().hex
    host_marker = tmp_path / f"must-not-run-on-host-{token}.txt"
    source = f"from pathlib import Path\nPath({str(host_marker)!r}).write_text('ran')\n"
    (repo / "main.py").write_text(source, encoding="utf-8")
    monkeypatch.setenv("DOCKER_EXECUTION_BINARY", f"missing-docker-{token}")

    scan_result = scan_repo(str(repo))
    assert "Docker execution failed" in scan_result[str(repo / "main.py")]
    assert "not found on PATH" in scan_result[str(repo / "main.py")]

    execution_result = run_python_project(str(repo))
    assert execution_result.startswith("Docker execution failed for main.py:")
    assert "not found on PATH" in execution_result
    assert not host_marker.exists()
