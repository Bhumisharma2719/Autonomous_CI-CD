import sys
from pathlib import Path
from unittest.mock import Mock

import pytest

import autonomous_agent
from agents import patch_agent
from agents import ai_fix_agent
from agents.patch_agent import apply_patch
from agents.repair_validation import validate_repair


def write_repo(tmp_path, files):
    for relative, content in files.items():
        path = tmp_path / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    return tmp_path


def test_missing_colon_repair_preserves_relative_import(tmp_path):
    repo = write_repo(
        tmp_path,
        {
            "main.py": (
                "from .helper import log\n"
                "def run():\n"
                "    if True\n"
                "        log('ready')\n"
            ),
            "helper.py": "def log(value): pass\n",
        },
    )
    target = repo / "main.py"
    repaired = (
        "from .helper import log\n"
        "def run():\n"
        "    if True:\n"
        "        log('ready')\n"
    )
    assert apply_patch(target, repaired, repo_path=repo, error_message="SyntaxError: invalid syntax")
    assert "from .helper import log" in target.read_text(encoding="utf-8")


def test_int_string_comparison_repair_keeps_unrelated_imports(tmp_path):
    repo = write_repo(
        tmp_path,
        {
            "main.py": "from utils.helper import log\nresult = 2 < '3'\n",
            "utils/helper.py": "def log(value): pass\n",
        },
    )
    target = repo / "main.py"
    repaired = "from utils.helper import log\nresult = 2 < int('3')\n"
    assert apply_patch(target, repaired, repo_path=repo, error_message="TypeError: '<' not supported")
    assert "from utils.helper import log" in target.read_text(encoding="utf-8")


def test_dynamic_import_removal_is_rejected(tmp_path):
    repo = write_repo(
        tmp_path,
        {
            "main.py": "import importlib\nhelper = importlib.import_module('utils.helper')\n",
            "utils/helper.py": "pass\n",
        },
    )
    original = (repo / "main.py").read_text(encoding="utf-8")
    candidate = "import importlib\nhelper = None\n"
    findings = validate_repair(repo, repo / "main.py", original, candidate, "RuntimeError")
    assert any("dynamic" in finding for finding in findings)
    assert not apply_patch(repo / "main.py", candidate, repo_path=repo, error_message="RuntimeError")


def test_dynamic_import_is_preserved_during_unrelated_repair(tmp_path):
    repo = write_repo(
        tmp_path,
        {
            "main.py": (
                "import importlib\n"
                "helper = importlib.import_module('utils.helper')\n"
                "value = 2 < '3'\n"
            ),
            "utils/helper.py": "def log(value): pass\n",
        },
    )
    target = repo / "main.py"
    candidate = (
        "import importlib\n"
        "helper = importlib.import_module('utils.helper')\n"
        "value = 2 < int('3')\n"
    )
    assert apply_patch(target, candidate, repo_path=repo, error_message="TypeError comparing values")
    assert "importlib.import_module('utils.helper')" in target.read_text(encoding="utf-8")


def test_new_function_duplicate_from_another_module_is_rejected(tmp_path):
    repo = write_repo(
        tmp_path,
        {
            "main.py": "from utils.calculator import add\nresult = add(1, 2)\n",
            "utils/calculator.py": "def add(left, right): return left + right\n",
        },
    )
    original = (repo / "main.py").read_text(encoding="utf-8")
    candidate = original + "\ndef add(left, right): return left + right\n"
    findings = validate_repair(repo, repo / "main.py", original, candidate, "SyntaxError")
    assert any("duplicate top-level definition" in finding for finding in findings)


def test_input_is_not_replaced_with_a_hardcoded_value(tmp_path):
    repo = write_repo(tmp_path, {"main.py": "name = input('Name: ')\nprint(name)\n"})
    original = (repo / "main.py").read_text(encoding="utf-8")
    candidate = "name = 'Test User'\nprint(name)\n"
    assert any(
        "Removed input() behavior" in finding
        for finding in validate_repair(repo, repo / "main.py", original, candidate)
    )
    assert not apply_patch(repo / "main.py", candidate, repo_path=repo)


def test_environment_configuration_is_not_replaced_with_a_constant(tmp_path):
    repo = write_repo(tmp_path, {"main.py": "import os\nendpoint = os.getenv('SERVICE_URL')\n"})
    original = (repo / "main.py").read_text(encoding="utf-8")
    candidate = "endpoint = 'https://example.invalid'\n"
    assert any(
        "environment configuration read" in finding
        for finding in validate_repair(repo, repo / "main.py", original, candidate)
    )


def test_unrelated_comments_must_be_preserved(tmp_path):
    repo = write_repo(tmp_path, {"main.py": "# deployment note\nvalue = 1\n"})
    original = (repo / "main.py").read_text(encoding="utf-8")
    candidate = "value = 2\n"
    assert any(
        "Removed existing comment" in finding
        for finding in validate_repair(repo, repo / "main.py", original, candidate)
    )


def test_function_signature_change_is_rejected_without_matching_error(tmp_path):
    repo = write_repo(tmp_path, {"main.py": "def render(value):\n    return value\n"})
    original = (repo / "main.py").read_text(encoding="utf-8")
    candidate = "def render(value, label=None):\n    return value\n"
    assert any(
        "Changed function signature: render" in finding
        for finding in validate_repair(repo, repo / "main.py", original, candidate, "SyntaxError")
    )


def test_signature_change_is_allowed_when_reported_typeerror_identifies_it(tmp_path):
    repo = write_repo(tmp_path, {"main.py": "def render(value):\n    return value\n"})
    original = (repo / "main.py").read_text(encoding="utf-8")
    candidate = "def render(value, label=None):\n    return value\n"
    error = "TypeError: render() missing required positional argument: label"
    assert validate_repair(repo, repo / "main.py", original, candidate, error) == []


def test_necessary_import_change_is_allowed_when_error_names_module(tmp_path):
    repo = write_repo(tmp_path, {"main.py": "import missing_package\nvalue = 1\n"})
    original = (repo / "main.py").read_text(encoding="utf-8")
    candidate = "value = 1\n"
    error = "ModuleNotFoundError: No module named 'missing_package'"
    assert validate_repair(repo, repo / "main.py", original, candidate, error) == []


def test_added_import_fallback_is_rejected(tmp_path):
    repo = write_repo(
        tmp_path,
        {
            "main.py": "from .helper import log\nlog('ready')\n",
            "helper.py": "def log(value): pass\n",
        },
    )
    original = (repo / "main.py").read_text(encoding="utf-8")
    candidate = (
        "try:\n"
        "    from .helper import log\n"
        "except ImportError:\n"
        "    def log(value):\n"
        "        pass\n"
        "log('ready')\n"
    )
    assert any(
        "fallback implementation" in finding
        for finding in validate_repair(repo, repo / "main.py", original, candidate)
    )


def test_valid_minimal_repair_is_accepted(tmp_path):
    repo = write_repo(tmp_path, {"main.py": "# keep this note\nresult = 2 < '3'\n"})
    target = repo / "main.py"
    candidate = "# keep this note\nresult = 2 < int('3')\n"
    assert apply_patch(target, candidate, repo_path=repo, error_message="TypeError in compare")
    assert target.read_text(encoding="utf-8") == candidate


def test_mocked_ai_response_uses_minimal_repair_prompt_and_applies(tmp_path, monkeypatch):
    repo = write_repo(
        tmp_path,
        {"main.py": "from .helper import log\nresult = 2 < '3'\n"},
    )
    target = repo / "main.py"
    candidate = "from .helper import log\nresult = 2 < int('3')\n"
    query = Mock(return_value=f"```python\n{candidate}```\n")
    monkeypatch.setattr(ai_fix_agent, "query_model", query)

    repaired = ai_fix_agent.get_fix("TypeError comparing int and str", target.read_text())

    assert "smallest targeted change" in query.call_args.args[0]
    assert "Do not replace input()" in query.call_args.args[0]
    assert "Preserve existing imports" in query.call_args.args[0]
    assert "from .helper import log" in repaired
    assert apply_patch(target, repaired, repo_path=repo, error_message="TypeError comparing int and str")
    query.assert_called_once()


def test_post_write_regression_rolls_back_to_original(tmp_path, monkeypatch):
    repo = write_repo(tmp_path, {"main.py": "value = 1\n"})
    target = repo / "main.py"
    original = target.read_bytes()
    validations = iter([[], ["simulated post-write regression"]])
    monkeypatch.setattr(patch_agent, "validate_repair", lambda *args, **kwargs: next(validations))

    assert not apply_patch(target, "value = 2\n", repo_path=repo)
    assert target.read_bytes() == original


def test_python_change_outside_target_scope_is_rejected_and_target_restored(tmp_path, monkeypatch):
    repo = write_repo(tmp_path, {"main.py": "value = 1\n", "utils.py": "helper = True\n"})
    target = repo / "main.py"
    original = target.read_bytes()
    real_atomic_write = patch_agent._atomic_write

    def write_candidate_and_touch_other_file(path, content, mode):
        real_atomic_write(path, content, mode)
        if Path(path) == target and content != original:
            (repo / "utils.py").write_text("helper = False\n", encoding="utf-8")

    monkeypatch.setattr(patch_agent, "_atomic_write", write_candidate_and_touch_other_file)
    assert not apply_patch(target, "value = 2\n", repo_path=repo)
    assert target.read_bytes() == original


def test_repeated_ineffective_ai_patch_stops_retry_loop(tmp_path, monkeypatch):
    repo = write_repo(tmp_path, {"main.py": "value = 1\n"})
    target = repo / "main.py"
    scan = Mock(return_value={str(target): "RuntimeError: still failing"})
    get_fix = Mock(return_value="value = 2\n")
    apply = Mock(wraps=autonomous_agent.apply_patch)
    monkeypatch.setattr(autonomous_agent, "clone_or_pull_repo", lambda _: str(repo))
    monkeypatch.setattr(autonomous_agent, "scan_repo", scan)
    monkeypatch.setattr(autonomous_agent, "get_fix", get_fix)
    monkeypatch.setattr(autonomous_agent, "apply_patch", apply)
    monkeypatch.setattr(autonomous_agent, "run_python_project", lambda *args: "No errors")
    monkeypatch.setattr(autonomous_agent, "commit_and_push", lambda *_: None)
    monkeypatch.setattr(autonomous_agent, "generate_report", lambda *_: None)
    monkeypatch.setattr(sys, "argv", ["autonomous_agent.py", "https://github.com/example/repo"])

    autonomous_agent.run()

    assert get_fix.call_count == 2
    assert apply.call_count == 1
    assert target.read_text(encoding="utf-8") == "value = 2\n"
