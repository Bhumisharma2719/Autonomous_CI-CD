"""Mocked lifecycle tests plus one explicitly daemon-backed Docker integration test."""

import os
from pathlib import Path
import shutil
import subprocess
import sys
from unittest.mock import patch

import pytest

from services.docker_execution_config import (
    DEFAULT_EXECUTION_IMAGE,
    DockerExecutionConfig,
    DockerExecutionConfigurationError,
)
from services.docker_execution_service import (
    CONTAINER_USER,
    DockerCleanupError,
    DockerExecutionError,
    DockerExecutionService,
    DockerImageUnavailableError,
    DockerUnavailableError,
    PythonExecutionResult,
    RepositorySnapshotError,
    _copy_filtered_snapshot,
)


CONTAINER_ID = "a" * 64


def config(**overrides):
    values = {"image": "test-python-runtime:unit"}
    values.update(overrides)
    return DockerExecutionConfig(**values)


def write_files(root, files):
    for relative, content in files.items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))


def docker_mock(*, runtime=None, copy_returncode=0, start_returncode=0, cleanup_failure=False):
    calls = []
    create_name = None
    running = False
    removed = False

    def run(command, **kwargs):
        nonlocal create_name, running, removed
        args = command[1:]
        calls.append((list(command), kwargs))
        if args[:2] == ["info", "--format"]:
            return subprocess.CompletedProcess(command, 0, stdout="linux|29.7.2", stderr="")
        if args and args[0] == "create":
            create_name = args[args.index("--name") + 1]
            return subprocess.CompletedProcess(command, 0, stdout=CONTAINER_ID + "\n", stderr="")
        if args and args[0] == "start":
            running = start_returncode == 0
            return subprocess.CompletedProcess(command, start_returncode, stdout="", stderr="start failed")
        if args[:2] == ["exec", "-i"]:
            return subprocess.CompletedProcess(command, copy_returncode, stdout=b"", stderr=b"copy failed")
        if args and args[0] == "exec":
            if isinstance(runtime, BaseException):
                raise runtime
            if runtime is None:
                return subprocess.CompletedProcess(command, 0, stdout="container output\n", stderr="")
            return runtime
        if args and args[0] == "inspect":
            format_value = args[args.index("--format") + 1] if "--format" in args else ""
            if cleanup_failure:
                if format_value == "{{.State.Running}}":
                    return subprocess.CompletedProcess(command, 0, stdout="true\n", stderr="")
                return subprocess.CompletedProcess(command, 0, stdout=CONTAINER_ID + "\n", stderr="")
            if removed:
                return subprocess.CompletedProcess(command, 1, stdout="", stderr="Error: No such container")
            if format_value == "{{.State.Running}}":
                return subprocess.CompletedProcess(command, 0, stdout=f"{str(running).lower()}\n", stderr="")
            return subprocess.CompletedProcess(command, 0, stdout=CONTAINER_ID + "\n", stderr="")
        if args and args[0] in {"stop", "kill", "wait", "rm"}:
            if args[0] in {"stop", "kill"}:
                running = False
            if args[0] == "wait":
                running = False
                return subprocess.CompletedProcess(command, 0, stdout="0\n", stderr="")
            if cleanup_failure and args[0] == "rm":
                return subprocess.CompletedProcess(command, 1, stdout="", stderr="permission denied")
            if args[0] == "rm":
                removed = True
            return subprocess.CompletedProcess(command, 0, stdout="", stderr="")
        raise AssertionError(f"Unexpected Docker command: {command}")

    return run, calls


def _fake_execution_popen(runtime):
    original_popen = subprocess.Popen

    def spawn(command, **kwargs):
        if isinstance(runtime, BaseException) and not isinstance(
            runtime, subprocess.TimeoutExpired
        ):
            raise runtime
        if isinstance(runtime, str):
            source = runtime
        elif isinstance(runtime, subprocess.TimeoutExpired):
            source = (
                "import sys, time\n"
                "sys.stdout.write('partial output'); sys.stdout.flush()\n"
                "sys.stderr.write('partial stderr'); sys.stderr.flush()\n"
                "time.sleep(30)\n"
            )
        else:
            value = runtime or subprocess.CompletedProcess(
                command, 0, stdout="container output\n", stderr=""
            )
            stdout = value.stdout or ""
            stderr = value.stderr or ""
            stdout = stdout.encode() if isinstance(stdout, str) else stdout
            stderr = stderr.encode() if isinstance(stderr, str) else stderr
            source = (
                "import sys\n"
                f"sys.stdout.buffer.write({stdout!r}); sys.stdout.flush()\n"
                f"sys.stderr.buffer.write({stderr!r}); sys.stderr.flush()\n"
                f"sys.exit({value.returncode})\n"
            )
        return original_popen([sys.executable, "-c", source], **kwargs)

    return spawn


def run_service(monkeypatch, tmp_path, *, mock_kwargs=None, service_config=None):
    write_files(tmp_path, {"main.py": "print('hello')\n", "lib/value.txt": "value"})
    runner, calls = docker_mock(**(mock_kwargs or {}))
    monkeypatch.setattr(subprocess, "run", runner)
    monkeypatch.setattr(
        subprocess, "Popen", _fake_execution_popen((mock_kwargs or {}).get("runtime"))
    )
    service = DockerExecutionService(service_config or config())
    result = service.execute_python_file(tmp_path, "main.py")
    return result, calls


def test_docker_config_has_conservative_defaults_and_environment_overrides(monkeypatch):
    defaults = DockerExecutionConfig()
    assert defaults.image == DEFAULT_EXECUTION_IMAGE
    assert defaults.cpus == 1.0
    assert defaults.memory_limit == "512m"
    assert defaults.memory_swap_limit == "512m"
    assert defaults.pids_limit == 64
    assert defaults.max_output_bytes == 1024 * 1024
    assert defaults.max_file_count == 5000
    assert defaults.max_file_size_bytes == 10 * 1024 * 1024
    assert defaults.max_snapshot_size_bytes == 100 * 1024 * 1024

    monkeypatch.setenv("DOCKER_EXECUTION_CPUS", "1.5")
    monkeypatch.setenv("DOCKER_EXECUTION_TIMEOUT_SECONDS", "8")
    monkeypatch.setenv("DOCKER_EXECUTION_MAX_FILES", "20")
    monkeypatch.setenv("DOCKER_EXECUTION_MAX_OUTPUT_BYTES", "2048")
    loaded = DockerExecutionConfig.from_env()
    assert loaded.cpus == 1.5
    assert loaded.execution_timeout_seconds == 8
    assert loaded.max_file_count == 20
    assert loaded.max_output_bytes == 2048


@pytest.mark.parametrize(
    "overrides",
    [
        {"cpus": 0},
        {"memory_limit": "unbounded"},
        {"pids_limit": 0},
        {"max_output_bytes": 32},
        {"execution_timeout_seconds": float("inf")},
        {"max_file_size_bytes": 2048, "max_snapshot_size_bytes": 1024},
        {"max_snapshot_size_bytes": 1024, "workspace_tmpfs_size_bytes": 512},
    ],
)
def test_invalid_configuration_is_rejected(overrides):
    with pytest.raises(DockerExecutionConfigurationError):
        config(**overrides)


def test_docker_unavailable_fails_without_creating_a_container(monkeypatch):
    def missing_docker(*args, **kwargs):
        raise FileNotFoundError("docker")

    monkeypatch.setattr(subprocess, "run", missing_docker)
    with pytest.raises(DockerUnavailableError, match="not found on PATH"):
        DockerExecutionService(config()).execute_python_file(Path("."), "main.py")


def test_non_linux_engine_is_rejected(monkeypatch):
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda command, **kwargs: subprocess.CompletedProcess(
            command, 0, stdout="windows|29.7.2", stderr=""
        ),
    )
    with pytest.raises(DockerUnavailableError, match="Linux Docker Engine"):
        DockerExecutionService(config()).check_docker_available()


def test_successful_container_has_required_security_flags_and_no_host_secrets(
    monkeypatch, tmp_path
):
    monkeypatch.setenv("GROQ_API_KEY", "do-not-forward-groq")
    monkeypatch.setenv("GITHUB_TOKEN", "do-not-forward-git")
    result, calls = run_service(monkeypatch, tmp_path)

    create = next(command for command, _ in calls if command[1:2] == ["create"])
    assert result == PythonExecutionResult(
        container_id=CONTAINER_ID,
        return_code=0,
        stdout="container output\n",
        stderr="",
        timed_out=False,
        duration_seconds=result.duration_seconds,
        snapshot_file_count=2,
        snapshot_size_bytes=len("print('hello')\nvalue"),
        container_removed=True,
    )
    assert result.succeeded
    assert "--network=none" in create
    assert "--read-only" in create
    assert "--cap-drop=ALL" in create
    assert "--security-opt=no-new-privileges=true" in create
    assert "--privileged=false" in create
    assert "--cpus" in create and create[create.index("--cpus") + 1] == "1.0"
    assert "--memory" in create and create[create.index("--memory") + 1] == "512m"
    assert "--memory-swap" in create and create[create.index("--memory-swap") + 1] == "512m"
    assert "--pids-limit" in create and create[create.index("--pids-limit") + 1] == "64"
    assert "--user" in create and create[create.index("--user") + 1] == CONTAINER_USER
    assert not any("docker.sock" in argument.casefold() for argument in create)
    assert "--mount" not in create and "-v" not in create
    assert "do-not-forward-groq" not in create
    assert "do-not-forward-git" not in create
    assert "GROQ_API_KEY" not in create
    assert "GITHUB_TOKEN" not in create
    assert ["PYTHONPATH=/workspace", "PYTHONDONTWRITEBYTECODE=1", "PYTHONUNBUFFERED=1"] == [
        create[index + 1]
        for index, argument in enumerate(create[:-1])
        if argument == "--env"
    ]
    copy_call = next(call for call in calls if call[0][1:3] == ["exec", "-i"])
    assert copy_call[1]["text"] is False
    assert copy_call[1]["stdin"].name.endswith("snapshot.tar")


def test_snapshot_filters_generated_secret_and_repository_metadata(tmp_path):
    write_files(
        tmp_path,
        {
            "main.py": "print('ok')\n",
            ".git/config": "credential helper",
            ".aws/credentials": "cloud credentials",
            ".ssh/id_ed25519": "private key",
            ".gnupg/private-keys-v1.d/key": "private key",
            ".kube/config": "cluster credentials",
            ".docker/config.json": "registry credentials",
            ".env": "GROQ_API_KEY=secret",
            ".env.production": "secret",
            "keys/private.pem": "private key",
            "credentials.json": "secret",
            ".venv/lib/site.py": "generated",
            "venv/site.py": "generated",
            "__pycache__/main.pyc": b"bytecode",
            ".pytest_cache/v/cache": "cache",
            "node_modules/package/index.js": "generated",
            ".mypy_cache/db": "cache",
            ".ruff_cache/db": "cache",
            "dist/package.py": "generated",
            "build/package.py": "generated",
            "coverage/report.txt": "generated",
            "src/module.py": "value = 4\n",
        },
    )
    destination = tmp_path.parent / f"filtered-{tmp_path.name}"
    destination.mkdir()
    try:
        count, size = _copy_filtered_snapshot(
            tmp_path,
            destination,
            config(),
        )
        copied = {path.relative_to(destination).as_posix() for path in destination.rglob("*") if path.is_file()}
        assert copied == {"main.py", "src/module.py"}
        assert count == 2
        assert size == len("print('ok')\nvalue = 4\n")
    finally:
        shutil.rmtree(destination, ignore_errors=True)


def test_snapshot_rejects_symlinks_without_following_them(tmp_path):
    outside = tmp_path.parent / f"outside-{tmp_path.name}.txt"
    outside.write_text("host sentinel", encoding="utf-8")
    link = tmp_path / "host-secret.py"
    try:
        os.symlink(outside, link)
    except (OSError, NotImplementedError) as exc:
        pytest.skip(f"Windows symlink creation is unavailable: {exc}")

    destination = tmp_path.parent / f"symlink-snapshot-{tmp_path.name}"
    destination.mkdir()
    try:
        with pytest.raises(RepositorySnapshotError, match="symlink"):
            _copy_filtered_snapshot(tmp_path, destination, config())
        assert not (destination / "host-secret.py").exists()
        assert outside.read_text(encoding="utf-8") == "host sentinel"
    finally:
        shutil.rmtree(destination, ignore_errors=True)
        outside.unlink(missing_ok=True)


def test_snapshot_file_count_individual_and_total_size_limits(tmp_path):
    write_files(tmp_path, {"main.py": "xx", "second.txt": "y"})
    destination = tmp_path.parent / f"limit-snapshot-{tmp_path.name}"
    destination.mkdir()
    try:
        with pytest.raises(RepositorySnapshotError, match="file-count"):
            _copy_filtered_snapshot(tmp_path, destination, config(max_file_count=1))
        with pytest.raises(RepositorySnapshotError, match="file exceeds size"):
            _copy_filtered_snapshot(tmp_path, destination, config(max_file_size_bytes=1))
        with pytest.raises(RepositorySnapshotError, match="snapshot-size"):
            _copy_filtered_snapshot(
                tmp_path,
                destination,
                config(max_file_size_bytes=2, max_snapshot_size_bytes=2, workspace_tmpfs_size_bytes=2),
            )
    finally:
        shutil.rmtree(destination, ignore_errors=True)


def test_runtime_failure_is_returned_with_stdout_and_stderr(monkeypatch, tmp_path):
    runtime = subprocess.CompletedProcess(
        ["docker", "exec"], 3, stdout="before failure\n", stderr="Traceback: bad\n"
    )
    result, _ = run_service(monkeypatch, tmp_path, mock_kwargs={"runtime": runtime})
    assert result.return_code == 3
    assert result.stdout == "before failure\n"
    assert result.stderr == "Traceback: bad\n"
    assert not result.succeeded


def test_execution_timeout_kills_waits_for_and_removes_container(monkeypatch, tmp_path):
    timeout = subprocess.TimeoutExpired(
        ["docker", "exec"], 10, output=b"partial output", stderr=b"partial stderr"
    )
    result, calls = run_service(
        monkeypatch,
        tmp_path,
        mock_kwargs={"runtime": timeout},
        service_config=config(execution_timeout_seconds=0.2),
    )
    cleanup_args = [command[1:] for command, _ in calls]
    assert result.timed_out
    assert result.return_code is None
    assert result.stdout == "partial output"
    assert "partial stderr" in result.stderr
    assert "0.2-second timeout" in result.stderr
    assert ["kill", CONTAINER_ID] in cleanup_args
    assert ["wait", CONTAINER_ID] in cleanup_args
    assert ["rm", CONTAINER_ID] in cleanup_args
    assert result.container_removed


def test_large_stdout_is_truncated_within_combined_budget(monkeypatch, tmp_path):
    result, _ = run_service(
        monkeypatch,
        tmp_path,
        mock_kwargs={"runtime": "import sys; sys.stdout.buffer.write(b'O' * 2000000)"},
        service_config=config(max_output_bytes=1024),
    )
    assert result.return_code == 0
    assert "...[output truncated]..." in result.stdout
    assert result.stderr == ""
    assert len(result.stdout.encode()) + len(result.stderr.encode()) <= 1024


def test_large_stderr_is_truncated_within_combined_budget(monkeypatch, tmp_path):
    result, _ = run_service(
        monkeypatch,
        tmp_path,
        mock_kwargs={"runtime": "import sys; sys.stderr.buffer.write(b'E' * 2000000)"},
        service_config=config(max_output_bytes=1024),
    )
    assert result.return_code == 0
    assert "...[output truncated]..." in result.stderr
    assert result.stdout == ""
    assert len(result.stdout.encode()) + len(result.stderr.encode()) <= 1024


def test_simultaneous_continuous_output_is_drained_without_deadlock(monkeypatch, tmp_path):
    source = (
        "import sys, threading\n"
        "def write(stream, char):\n"
        "    for _ in range(2000):\n"
        "        stream.buffer.write(char * 4096); stream.flush()\n"
        "threads = [threading.Thread(target=write, args=(sys.stdout, b'O')), "
        "threading.Thread(target=write, args=(sys.stderr, b'E'))]\n"
        "[thread.start() for thread in threads]\n"
        "[thread.join() for thread in threads]\n"
    )
    result, _ = run_service(
        monkeypatch,
        tmp_path,
        mock_kwargs={"runtime": source},
        service_config=config(max_output_bytes=4096, execution_timeout_seconds=3),
    )
    assert result.return_code == 0
    assert result.stdout.startswith("O")
    assert result.stderr.startswith("E")
    assert "...[output truncated]..." in result.stdout + result.stderr
    assert len(result.stdout.encode()) + len(result.stderr.encode()) <= 4096


def test_output_capture_failure_terminates_cli_and_cleans_container(
    monkeypatch, tmp_path
):
    runner, calls = docker_mock()
    monkeypatch.setattr(subprocess, "run", runner)
    original_popen = subprocess.Popen

    class BrokenStdout:
        def __init__(self, wrapped):
            self.wrapped = wrapped

        def read(self, size):
            raise OSError("simulated pipe read failure")

        def close(self):
            self.wrapped.close()

    def broken_popen(command, **kwargs):
        process = original_popen(
            [sys.executable, "-c", "import time; time.sleep(30)"], **kwargs
        )
        process.stdout = BrokenStdout(process.stdout)
        return process

    monkeypatch.setattr(subprocess, "Popen", broken_popen)
    write_files(tmp_path, {"main.py": "pass\n"})
    with pytest.raises(DockerExecutionError, match="Could not capture Docker execution output"):
        DockerExecutionService(config(execution_timeout_seconds=5)).execute_python_file(
            tmp_path, "main.py"
        )
    commands = [command[1:] for command, _ in calls]
    assert ["kill", CONTAINER_ID] in commands or ["stop", "--time", "1", CONTAINER_ID] in commands
    assert ["rm", CONTAINER_ID] in commands


def test_container_creation_failure_does_not_attempt_host_fallback(monkeypatch, tmp_path):
    write_files(tmp_path, {"main.py": "raise RuntimeError('host execution')\n"})
    calls = []

    def run(command, **kwargs):
        calls.append(command[1:])
        if command[1:3] == ["info", "--format"]:
            return subprocess.CompletedProcess(command, 0, stdout="linux|29.7.2", stderr="")
        if command[1:2] == ["create"]:
            return subprocess.CompletedProcess(command, 125, stdout="", stderr="No such image")
        if command[1:2] == ["inspect"]:
            return subprocess.CompletedProcess(command, 1, stdout="", stderr="No such container")
        raise AssertionError(f"unexpected command: {command}")

    monkeypatch.setattr(subprocess, "run", run)
    with pytest.raises(DockerImageUnavailableError, match="unavailable locally"):
        DockerExecutionService(config()).execute_python_file(tmp_path, "main.py")
    assert not any(command[:1] == ["python"] for command in calls)


@pytest.mark.parametrize("failed_stage", ["start", "copy"])
def test_startup_and_copy_failures_remove_the_created_container(
    monkeypatch, tmp_path, failed_stage
):
    kwargs = {"start_returncode": 1} if failed_stage == "start" else {"copy_returncode": 1}
    write_files(tmp_path, {"main.py": "print('unreached')\n"})
    runner, calls = docker_mock(**kwargs)
    monkeypatch.setattr(subprocess, "run", runner)

    with pytest.raises(DockerExecutionError):
        DockerExecutionService(config()).execute_python_file(tmp_path, "main.py")

    args = [command[1:] for command, _ in calls]
    assert ["rm", CONTAINER_ID] in args
    assert any(command[0] == "inspect" for command in args)


def test_container_removal_failure_is_reported(monkeypatch, tmp_path):
    write_files(tmp_path, {"main.py": "pass\n"})
    runner, _ = docker_mock(cleanup_failure=True)
    monkeypatch.setattr(subprocess, "run", runner)
    with pytest.raises(DockerCleanupError, match="Could not clean up Docker container") as caught:
        DockerExecutionService(config()).execute_python_file(tmp_path, "main.py")
    assert caught.value.container_id == CONTAINER_ID
    assert caught.value.failures


def test_target_must_be_a_python_file_inside_the_snapshot(monkeypatch, tmp_path):
    write_files(tmp_path, {"main.py": "pass\n"})
    runner, _ = docker_mock()
    monkeypatch.setattr(subprocess, "run", runner)
    service = DockerExecutionService(config())
    for target in ("../outside.py", "main.txt", "missing.py"):
        with pytest.raises(RepositorySnapshotError):
            service.execute_python_file(tmp_path, target)


def test_real_docker_execution_copies_snapshot_writes_only_in_container_and_cleans_up(
    tmp_path,
):
    """Runs only when Docker and the pinned local runtime image are available."""
    config_value = DockerExecutionConfig.from_env()
    service = DockerExecutionService(config_value)
    try:
        service.check_docker_available()
    except DockerUnavailableError as exc:
        pytest.skip(f"Docker integration test requires a reachable Linux Docker Engine: {exc}")

    image_check = subprocess.run(
        [config_value.docker_binary, "image", "inspect", config_value.image],
        capture_output=True,
        text=True,
        timeout=config_value.docker_command_timeout_seconds,
        check=False,
    )
    if image_check.returncode != 0:
        pytest.skip(
            f"Docker integration image {config_value.image!r} is missing; build "
            "backend/docker/Dockerfile.execution first."
        )

    repository = tmp_path / "source"
    repository.mkdir()
    output_file = repository / "main.py"
    output_file.write_text(
        "from pathlib import Path\n"
        "import os\n"
        "Path('/workspace/container-output.txt').write_text('isolated', encoding='utf-8')\n"
        "Path('/tmp/container-scratch.txt').write_text('temporary', encoding='utf-8')\n"
        "print('DOCKER_STAGE1_OK', os.getuid())\n",
        encoding="utf-8",
    )

    result = service.execute_python_file(repository, "main.py")

    assert result.succeeded
    assert "DOCKER_STAGE1_OK 10001" in result.stdout
    assert result.container_removed
    assert not (repository / "container-output.txt").exists()
    inspect = subprocess.run(
        [config_value.docker_binary, "inspect", result.container_id],
        capture_output=True,
        text=True,
        timeout=config_value.docker_command_timeout_seconds,
        check=False,
    )
    assert inspect.returncode != 0
