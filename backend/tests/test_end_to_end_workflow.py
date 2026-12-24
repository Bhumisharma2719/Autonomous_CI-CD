import sys
import ast
import re
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from git import Repo
from git.exc import GitCommandError
import pytest

import autonomous_agent
from agents import execution_agent
from agents import patch_agent
from agents import scanner_agent


BROKEN_MAIN = (
    "from utils.calculator import add\n"
    "import importlib\n"
    "helper_module = importlib.import_module('utils.helper')\n"
    "if __name__ == '__main__'\n"
    "    print('RESULT=' + str(add(2, 3)))\n"
)

FIXED_MAIN = (
    "from utils.calculator import add\n"
    "import importlib\n"
    "helper_module = importlib.import_module('utils.helper')\n"
    "if __name__ == '__main__':\n"
    "    print('RESULT=' + str(add(2, 3)))\n"
)

OTHER_FILES = {
    # Keep the fixture package independent from third-party packages named utils.
    "utils/__init__.py": "",
    "utils/calculator.py": (
        "from utils.helper import bias\n"
        "def add(left, right):\n"
        "    return left + right + bias\n"
    ),
    "utils/helper.py": "bias = 1\n",
    ".gitignore": "__pycache__/\n*.py[cod]\n",
}


def _mock_execution(return_code=0, stdout="", stderr="", timed_out=False):
    return SimpleNamespace(
        return_code=return_code,
        stdout=stdout,
        stderr=stderr,
        timed_out=timed_out,
        succeeded=return_code == 0 and not timed_out,
    )


class FakeDockerExecutionService:
    """Mock the isolation boundary; fixtures are inspected, never host-executed."""

    def execute_python_file(self, repo_path, python_file):
        source = (Path(repo_path) / python_file).read_text(encoding="utf-8")
        try:
            ast.parse(source, filename=python_file)
        except SyntaxError as exc:
            return _mock_execution(1, stderr=f"SyntaxError: {exc.msg}")

        if "unknown_external_module_for_test" in source:
            return _mock_execution(
                1,
                stderr="ModuleNotFoundError: No module named 'unknown_external_module_for_test'",
            )
        if "raise RuntimeError(" in source:
            match = re.search(r"raise RuntimeError\(['\"](.+?)['\"]\)", source)
            message = match.group(1) if match else "fixture runtime failure"
            return _mock_execution(1, stderr=f"RuntimeError: {message}")
        output = "RESULT=6\n" if "RESULT=" in source else ""
        return _mock_execution(stdout=output)


def create_local_git_remote(tmp_path, main_source=BROKEN_MAIN):
    remote_path = tmp_path / "origin.git"
    bare_repo = Repo.init(str(remote_path), bare=True)
    source_path = tmp_path / "seed"
    source_repo = Repo.init(str(source_path))
    source_repo.git.checkout("-b", "main")

    sources = {"main.py": main_source, **OTHER_FILES}
    for relative_path, content in sources.items():
        file_path = source_path / relative_path
        file_path.parent.mkdir(parents=True, exist_ok=True)
        file_path.write_text(content, encoding="utf-8")
    source_repo.index.add(list(sources))
    source_commit = source_repo.index.commit("Seed broken repair fixture")
    try:
        source_repo.create_remote("origin", remote_path.as_uri()).push("main:main")
    finally:
        source_repo.close()
    bare_repo.git.symbolic_ref("HEAD", "refs/heads/main")
    return remote_path, bare_repo, source_commit


@pytest.fixture
def local_git_remote(tmp_path):
    repositories = []

    def create_remote(main_source=BROKEN_MAIN):
        result = create_local_git_remote(tmp_path, main_source)
        repositories.append(result[1])
        return result

    yield create_remote

    for repository in repositories:
        repository.close()


def run_workflow(monkeypatch, tmp_path, remote_path, fix_responses):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        sys,
        "argv",
        ["autonomous_agent.py", remote_path.as_uri()],
    )
    monkeypatch.setenv("GIT_AUTHOR_NAME", "Integration Test")
    monkeypatch.setenv("GIT_AUTHOR_EMAIL", "integration@example.invalid")
    monkeypatch.setenv("GIT_COMMITTER_NAME", "Integration Test")
    monkeypatch.setenv("GIT_COMMITTER_EMAIL", "integration@example.invalid")
    mocked_fix = Mock(side_effect=fix_responses)
    monkeypatch.setattr(autonomous_agent, "get_fix", mocked_fix)
    monkeypatch.setattr(execution_agent, "DockerExecutionService", FakeDockerExecutionService)
    monkeypatch.setattr(scanner_agent, "DockerExecutionService", FakeDockerExecutionService)
    autonomous_agent.run()
    return tmp_path / "repo" / "origin", mocked_fix


def remote_repair_branches(bare_repo):
    return sorted(
        ref.name
        for ref in bare_repo.refs
        if ref.name.startswith("ai-fix-")
    )


def test_full_repair_flow_clones_repairs_executes_commits_and_pushes(
    tmp_path, monkeypatch, capsys, local_git_remote
):
    remote_path, bare_repo, source_commit = local_git_remote()
    analyses = []
    original_analyze = execution_agent.analyze_dependencies

    def record_analysis(repo_path, python_files):
        result = original_analyze(repo_path, python_files)
        analyses.append(result)
        return result

    monkeypatch.setattr(execution_agent, "analyze_dependencies", record_analysis)
    clone_path, mocked_fix = run_workflow(monkeypatch, tmp_path, remote_path, [FIXED_MAIN])

    output = capsys.readouterr().out
    assert "Cloning repository" in output
    assert "main.py -> ['utils/__init__.py', 'utils/calculator.py', 'utils/helper.py']" in output
    assert "utils/calculator.py -> ['utils/__init__.py', 'utils/helper.py']" in output
    assert "RESULT=6" in output
    assert "Project executed successfully" in output
    assert mocked_fix.call_count == 1
    assert analyses

    clone_repo = Repo(str(clone_path))
    assert (clone_path / "main.py").read_text(encoding="utf-8") == FIXED_MAIN
    assert all(result == "OK" for result in scanner_agent.scan_repo(str(clone_path)).values())
    repair_branches = remote_repair_branches(bare_repo)
    assert len(repair_branches) == 1
    pushed_commit = bare_repo.commit(f"refs/heads/{repair_branches[0]}")
    assert pushed_commit.message.startswith("🤖 AI Auto Fix Applied")
    assert pushed_commit.parents[0].hexsha == source_commit.hexsha
    pushed_source = pushed_commit.tree / "main.py"
    assert pushed_source.data_stream.read().decode("utf-8") == FIXED_MAIN
    assert clone_repo.active_branch.name == repair_branches[0]
    clone_repo.close()


def test_invalid_python_ai_response_is_rejected_and_not_pushed(
    tmp_path, monkeypatch, capsys, local_git_remote
):
    remote_path, bare_repo, _ = local_git_remote()
    clone_path, mocked_fix = run_workflow(
        monkeypatch,
        tmp_path,
        remote_path,
        ["def broken(:\n    pass\n", "def broken(:\n    pass\n"],
    )

    output = capsys.readouterr().out
    assert "Patch rejected: AI response is not a complete valid Python file" in output
    assert (clone_path / "main.py").read_text(encoding="utf-8") == BROKEN_MAIN
    assert mocked_fix.call_count == 2
    assert remote_repair_branches(bare_repo) == []


def test_harmful_import_removal_is_rejected_without_file_change_or_push(
    tmp_path, monkeypatch, capsys, local_git_remote
):
    remote_path, bare_repo, _ = local_git_remote()
    harmful_fix = (
        "def add(left, right):\n"
        "    return left + right + 1\n"
        "if __name__ == '__main__':\n"
        "    print('RESULT=' + str(add(2, 3)))\n"
    )
    clone_path, mocked_fix = run_workflow(
        monkeypatch, tmp_path, remote_path, [harmful_fix, harmful_fix]
    )

    output = capsys.readouterr().out
    assert "Removed import/dependency relationship" in output
    assert (clone_path / "main.py").read_text(encoding="utf-8") == BROKEN_MAIN
    assert mocked_fix.call_count == 2
    assert remote_repair_branches(bare_repo) == []


def test_repair_validation_rejection_leaves_clone_unchanged(
    tmp_path, monkeypatch, capsys, local_git_remote
):
    remote_path, bare_repo, _ = local_git_remote()
    clone_path, _ = run_workflow(
        monkeypatch,
        tmp_path,
        remote_path,
        [
            FIXED_MAIN.replace("importlib.import_module('utils.helper')", "None"),
            FIXED_MAIN.replace("importlib.import_module('utils.helper')", "None"),
        ],
    )
    assert "Removed import/dependency relationship" in capsys.readouterr().out
    assert (clone_path / "main.py").read_text(encoding="utf-8") == BROKEN_MAIN
    assert remote_repair_branches(bare_repo) == []


def test_repair_that_still_fails_execution_is_not_pushed(
    tmp_path, monkeypatch, capsys, local_git_remote
):
    remote_path, bare_repo, _ = local_git_remote()
    still_broken = FIXED_MAIN.replace(
        "print('RESULT=' + str(add(2, 3)))",
        "print('RESULT=' + str(add(2, 3)))\n    raise RuntimeError('still broken')",
    )
    still_broken_again = still_broken.replace("still broken", "still broken again")
    clone_path, mocked_fix = run_workflow(
        monkeypatch,
        tmp_path,
        remote_path,
        [still_broken, still_broken_again, still_broken_again],
    )

    output = capsys.readouterr().out
    assert "RuntimeError: still broken again" in output
    assert "Push skipped because project still has errors" in output
    assert mocked_fix.call_count == 3
    assert (clone_path / "main.py").read_text(encoding="utf-8") == still_broken_again
    assert remote_repair_branches(bare_repo) == []


def test_repeated_ineffective_ai_response_is_not_reapplied(
    tmp_path, monkeypatch, capsys, local_git_remote
):
    repeated_runtime_failure = (
        "if __name__ == '__main__':\n"
        "    raise RuntimeError('still failing')\n"
    )
    remote_path, bare_repo, _ = local_git_remote(
        main_source="raise RuntimeError('initial failure')\n"
    )
    clone_path, mocked_fix = run_workflow(
        monkeypatch,
        tmp_path,
        remote_path,
        [repeated_runtime_failure, repeated_runtime_failure],
    )

    output = capsys.readouterr().out
    assert "Repeated identical AI patch" in output
    assert mocked_fix.call_count == 2
    assert (clone_path / "main.py").read_text(encoding="utf-8") == repeated_runtime_failure
    assert remote_repair_branches(bare_repo) == []


def test_real_push_failure_propagates_after_local_repair_commit(
    tmp_path, monkeypatch, local_git_remote
):
    remote_path, bare_repo, source_commit = local_git_remote()
    real_apply_patch = autonomous_agent.apply_patch

    def redirect_origin_to_missing_local_remote(*args, **kwargs):
        applied = real_apply_patch(*args, **kwargs)
        if applied:
            with Repo(str(tmp_path / "repo" / "origin")) as cloned_repo:
                cloned_repo.remote("origin").set_url((tmp_path / "missing.git").as_uri())
        return applied

    monkeypatch.setattr(
        autonomous_agent, "apply_patch", redirect_origin_to_missing_local_remote
    )

    with pytest.raises(GitCommandError):
        run_workflow(monkeypatch, tmp_path, remote_path, [FIXED_MAIN])

    with Repo(str(tmp_path / "repo" / "origin")) as local_repo:
        repair_branches = [
            branch.name for branch in local_repo.branches if branch.name.startswith("ai-fix-")
        ]
        assert len(repair_branches) == 1
        local_commit = local_repo.commit(repair_branches[0])
        assert local_commit.parents[0].hexsha == source_commit.hexsha
        assert (local_commit.tree / "main.py").data_stream.read().decode("utf-8") == FIXED_MAIN
        assert remote_repair_branches(bare_repo) == []


def test_unresolved_import_failure_does_not_install_or_push(
    tmp_path, monkeypatch, capsys, local_git_remote
):
    remote_path, bare_repo, _ = local_git_remote(
        main_source="import unknown_external_module_for_test\n"
    )
    monkeypatch.setattr(
        autonomous_agent,
        "scan_repo",
        lambda repository: {
            str(Path(repository) / "main.py"): "OK",
            str(Path(repository) / "utils" / "calculator.py"): "OK",
            str(Path(repository) / "utils" / "helper.py"): "OK",
            str(Path(repository) / "utils" / "__init__.py"): "OK",
        },
    )
    clone_path, mocked_fix = run_workflow(monkeypatch, tmp_path, remote_path, [])

    output = capsys.readouterr().out
    assert "No package was installed" in output
    assert "Push skipped because project still has errors" in output
    assert mocked_fix.call_count == 0
    assert remote_repair_branches(bare_repo) == []
    assert (clone_path / "main.py").read_text(encoding="utf-8") == (
        "import unknown_external_module_for_test\n"
    )
