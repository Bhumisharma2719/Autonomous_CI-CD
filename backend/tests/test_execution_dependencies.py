from pathlib import Path
from types import SimpleNamespace

import pytest

from agents.execution_agent import (
    DependencyCycleError,
    analyze_dependencies,
    get_all_python_files,
    get_execution_order,
)
from agents import execution_agent, scanner_agent


def make_repo(tmp_path, sources):
    for relative_path, content in sources.items():
        file_path = tmp_path / relative_path
        file_path.parent.mkdir(parents=True, exist_ok=True)
        file_path.write_text(content, encoding="utf-8")
    files = get_all_python_files(tmp_path, include_init=True)
    return analyze_dependencies(tmp_path, files)


def deps(analysis, path):
    return set(analysis["graph"][Path(path).as_posix()])


def test_absolute_imports_and_nested_clone_root(tmp_path):
    analysis = make_repo(
        tmp_path,
        {
            "Testing_Repo/main_file.py": (
                "from utils.calculator import add\n"
                "import utils.helper\n"
            ),
            "Testing_Repo/utils/calculator.py": "def add(a, b): return a + b\n",
            "Testing_Repo/utils/helper.py": "def log(value): pass\n",
        },
    )
    assert deps(analysis, "Testing_Repo/main_file.py") == {
        "Testing_Repo/utils/calculator.py",
        "Testing_Repo/utils/helper.py",
    }


def test_reported_testing_repo_graph_and_order(tmp_path):
    analysis = make_repo(
        tmp_path,
        {
            "Testing_Repo/file_reader.py": "pass\n",
            "Testing_Repo/main_file.py": (
                "from utils.calculator import add, add_numbers, divide_numbers\n"
                "import importlib\n"
                "helper_module = importlib.import_module('utils.helper')\n"
            ),
            "Testing_Repo/random_stats.py": "pass\n",
            "Testing_Repo/utils/calculator.py": (
                "import sklearn\nimport cv2\nimport PIL\n"
                "from .helper import log\n"
            ),
            "Testing_Repo/utils/helper.py": "def log(value): pass\n",
        },
    )
    expected_graph = {
        "Testing_Repo/file_reader.py": [],
        "Testing_Repo/main_file.py": [
            "Testing_Repo/utils/calculator.py",
            "Testing_Repo/utils/helper.py",
        ],
        "Testing_Repo/random_stats.py": [],
        "Testing_Repo/utils/calculator.py": ["Testing_Repo/utils/helper.py"],
        "Testing_Repo/utils/helper.py": [],
    }
    assert analysis["graph"] == expected_graph
    order = get_execution_order(analysis["graph"])
    assert order.index("Testing_Repo/utils/helper.py") < order.index(
        "Testing_Repo/utils/calculator.py"
    ) < order.index("Testing_Repo/main_file.py")
    assert set(analysis["external_imports"]["Testing_Repo/utils/calculator.py"]) == {
        "sklearn",
        "cv2",
        "PIL",
    }
    assert analysis["dynamic_graph"]["Testing_Repo/main_file.py"] == [
        "Testing_Repo/utils/helper.py"
    ]


def test_relative_import_and_levels(tmp_path):
    analysis = make_repo(
        tmp_path,
        {
            "project/pkg/sub/mod.py": "from ..common import utility\n",
            "project/pkg/common.py": "utility = True\n",
            "project/common.py": "utility = False\n",
        },
    )
    assert deps(analysis, "project/pkg/sub/mod.py") == {"project/pkg/common.py"}


def test_aliased_imports(tmp_path):
    analysis = make_repo(
        tmp_path,
        {
            "main.py": "import utils.calculator as calc\nfrom utils.helper import log as write_log\n",
            "utils/calculator.py": "pass\n",
            "utils/helper.py": "pass\n",
        },
    )
    assert deps(analysis, "main.py") == {
        "utils/calculator.py",
        "utils/helper.py",
    }


def test_literal_importlib_and_alias_detection(tmp_path):
    analysis = make_repo(
        tmp_path,
        {
            "main.py": "import importlib as il\nil.import_module('utils.helper')\n",
            "utils/helper.py": "pass\n",
        },
    )
    assert deps(analysis, "main.py") == {"utils/helper.py"}
    assert analysis["dynamic_graph"]["main.py"] == ["utils/helper.py"]


def test_import_module_function_alias_is_detected(tmp_path):
    analysis = make_repo(
        tmp_path,
        {
            "main.py": "from importlib import import_module as load\nload('utils.helper')\n",
            "utils/helper.py": "pass\n",
        },
    )
    assert deps(analysis, "main.py") == {"utils/helper.py"}


def test_literal_dunder_import_detection(tmp_path):
    analysis = make_repo(
        tmp_path,
        {
            "main.py": "__import__('utils.helper')\n",
            "utils/helper.py": "pass\n",
        },
    )
    assert deps(analysis, "main.py") == {"utils/helper.py"}
    assert analysis["dynamic_graph"]["main.py"] == ["utils/helper.py"]


def test_nonliteral_dynamic_import_is_not_resolved(tmp_path):
    analysis = make_repo(
        tmp_path,
        {
            "main.py": "import importlib\nname = get_name()\nimportlib.import_module(name)\n",
            "utils/helper.py": "pass\n",
        },
    )
    assert deps(analysis, "main.py") == set()


def test_init_file_resolves_package_import(tmp_path):
    analysis = make_repo(
        tmp_path,
        {
            "main.py": "import utils\n",
            "utils/__init__.py": "from . import helper\n",
            "utils/helper.py": "pass\n",
        },
    )
    assert deps(analysis, "main.py") == {"utils/__init__.py"}
    assert deps(analysis, "utils/__init__.py") == {"utils/helper.py"}


def test_external_libraries_are_reported_not_graph_nodes(tmp_path):
    analysis = make_repo(
        tmp_path,
        {"utils/calculator.py": "import sklearn, cv2, PIL, pandas, numpy\n"},
    )
    assert deps(analysis, "utils/calculator.py") == set()
    assert set(analysis["external_imports"]["utils/calculator.py"]) == {
        "sklearn",
        "cv2",
        "PIL",
        "pandas",
        "numpy",
    }


def test_similar_module_names_do_not_collide(tmp_path):
    analysis = make_repo(
        tmp_path,
        {
            "main.py": "import utils_extra\n",
            "utils.py": "pass\n",
            "utils_extra.py": "pass\n",
        },
    )
    assert deps(analysis, "main.py") == {"utils_extra.py"}


def test_duplicate_edges_are_removed(tmp_path):
    analysis = make_repo(
        tmp_path,
        {
            "main.py": "import utils.helper\nfrom utils import helper\nimport utils.helper\n",
            "utils/__init__.py": "pass\n",
            "utils/helper.py": "pass\n",
        },
    )
    assert analysis["graph"]["main.py"].count("utils/helper.py") == 1


def test_dependencies_precede_importers_deterministically():
    graph = {
        "main_file.py": ["utils/calculator.py", "utils/helper.py"],
        "utils/calculator.py": ["utils/helper.py"],
        "utils/helper.py": [],
        "file_reader.py": [],
        "random_stats.py": [],
    }
    order = get_execution_order(graph)
    assert order.index("utils/helper.py") < order.index("utils/calculator.py")
    assert order.index("utils/calculator.py") < order.index("main_file.py")
    assert order == get_execution_order(graph)


def test_circular_dependencies_raise_with_cycle_path(tmp_path):
    analysis = make_repo(
        tmp_path,
        {"a.py": "import b\n", "b.py": "import a\n"},
    )
    with pytest.raises(DependencyCycleError, match="a.py -> b.py -> a.py"):
        get_execution_order(analysis["graph"])


def test_missing_internal_module_is_reported(tmp_path):
    analysis = make_repo(
        tmp_path,
        {
            "main.py": "from utils.missing import thing\n",
            "utils/__init__.py": "pass\n",
        },
    )
    # Python initializes the existing parent package before it fails to locate
    # the missing child module.
    assert deps(analysis, "main.py") == {"utils/__init__.py"}
    assert analysis["unresolved_internal"]["main.py"] == ["utils.missing"]


def test_parse_errors_are_reported_instead_of_silently_looking_clean(tmp_path):
    analysis = make_repo(tmp_path, {"broken.py": "import utils\nif True\n"})
    assert analysis["graph"]["broken.py"] == []
    assert "broken.py" in analysis["parse_errors"]


def _write_repo(tmp_path, sources):
    for relative_path, content in sources.items():
        file_path = tmp_path / relative_path
        file_path.parent.mkdir(parents=True, exist_ok=True)
        file_path.write_text(content, encoding="utf-8")


def _execution_result(return_code=0, stdout="", stderr="", timed_out=False):
    return SimpleNamespace(
        return_code=return_code,
        stdout=stdout,
        stderr=stderr,
        timed_out=timed_out,
        succeeded=return_code == 0 and not timed_out,
    )


def test_local_utils_helper_and_calculator_imports_never_trigger_pip(
    tmp_path, monkeypatch
):
    _write_repo(
        tmp_path,
        {
            "main.py": "from utils.calculator import add\nimport utils.helper\n",
            "utils/__init__.py": "",
            "utils/calculator.py": "from utils.helper import bias\ndef add(a, b): return a + b + bias\n",
            "utils/helper.py": "bias = 1\n",
        },
    )
    calls = []

    class DockerMock:
        def execute_python_file(self, repo_path, python_file):
            calls.append((repo_path, python_file))
            return _execution_result()

    monkeypatch.setattr(execution_agent, "DockerExecutionService", DockerMock)
    result = execution_agent.run_python_project(str(tmp_path))
    assert result == "No errors"
    assert {Path(path).as_posix() for _, path in calls} == {
        "main.py",
        "utils/calculator.py",
        "utils/helper.py",
    }


@pytest.mark.parametrize(
    ("source", "expected_message"),
    [
        ("import json\nprint(json.dumps({'ok': True}))\n", None),
        ("import definitely_missing_external_module_for_test\n", "No module named"),
        (
            "from local_pkg.missing_module import value\n",
            "No module named",
        ),
    ],
)
def test_import_failures_and_stdlib_never_trigger_pip(
    tmp_path, monkeypatch, source, expected_message
):
    sources = {"main.py": source}
    if source.startswith("from local_pkg"):
        sources["local_pkg/__init__.py"] = ""

    _write_repo(tmp_path, sources)

    class DockerMock:
        def execute_python_file(self, repo_path, python_file):
            if expected_message:
                return _execution_result(
                    1,
                    stderr=f"ModuleNotFoundError: {expected_message} from {python_file}",
                )
            return _execution_result(stdout="stdlib ok\n")

    monkeypatch.setattr(execution_agent, "DockerExecutionService", DockerMock)
    result = execution_agent.run_python_project(str(tmp_path))
    if expected_message is None:
        assert result == "No errors"
    else:
        assert result.startswith("File: main.py\n")
        assert expected_message in result
        assert result != "No errors"


def test_requirements_file_is_not_installed_into_host_environment(
    tmp_path, monkeypatch, capsys
):
    _write_repo(
        tmp_path,
        {
            "requirements.txt": "untrusted-package-name-that-is-not-installed\n",
            "main.py": "print('safe')\n",
        },
    )

    class DockerMock:
        def execute_python_file(self, repo_path, python_file):
            return _execution_result()

    monkeypatch.setattr(execution_agent, "DockerExecutionService", DockerMock)
    result = execution_agent.run_python_project(str(tmp_path))
    assert result == "No errors"
    assert "Docker runtime does not install" in capsys.readouterr().out


def test_scanner_uses_docker_for_syntax_and_runtime_checks(tmp_path, monkeypatch):
    file_path = tmp_path / "main.py"
    file_path.write_text("print('scanner-fixture')\n", encoding="utf-8")
    calls = []

    class DockerMock:
        def execute_python_file(self, repo_path, python_file):
            calls.append((repo_path, python_file))
            return _execution_result(stdout="scanner-fixture\n")

    monkeypatch.setattr(scanner_agent, "DockerExecutionService", DockerMock)
    assert scanner_agent.scan_repo(str(tmp_path)) == {str(file_path): "OK"}
    assert calls == [(str(tmp_path), "main.py")]


def test_scanner_reports_syntax_failure_from_isolated_execution(tmp_path, monkeypatch):
    file_path = tmp_path / "broken.py"
    file_path.write_text("if True\n    pass\n", encoding="utf-8")

    class DockerMock:
        def execute_python_file(self, repo_path, python_file):
            return _execution_result(1, stderr="SyntaxError: expected ':'")

    monkeypatch.setattr(scanner_agent, "DockerExecutionService", DockerMock)
    result = scanner_agent.scan_repo(str(tmp_path))
    assert result == {str(file_path): "SyntaxError: expected ':'"}


def test_scanner_reports_missing_external_dependency_without_success(
    tmp_path, monkeypatch
):
    file_path = tmp_path / "main.py"
    file_path.write_text("import project_dependency\n", encoding="utf-8")

    class DockerMock:
        def execute_python_file(self, repo_path, python_file):
            return _execution_result(
                1,
                stderr="ModuleNotFoundError: No module named 'project_dependency'",
            )

    monkeypatch.setattr(scanner_agent, "DockerExecutionService", DockerMock)
    result = scanner_agent.scan_repo(str(tmp_path))
    assert result[str(file_path)] != "OK"
    assert "ModuleNotFoundError" in result[str(file_path)]


def test_scanner_fails_closed_when_docker_is_unavailable(tmp_path, monkeypatch):
    file_path = tmp_path / "main.py"
    file_path.write_text("print('should not run on host')\n", encoding="utf-8")

    class DockerMock:
        def execute_python_file(self, repo_path, python_file):
            raise RuntimeError("Docker Engine is unavailable")

    monkeypatch.setattr(scanner_agent, "DockerExecutionService", DockerMock)
    result = scanner_agent.scan_repo(str(tmp_path))
    assert "Docker execution failed" in result[str(file_path)]
    assert "Docker Engine is unavailable" in result[str(file_path)]


def test_execution_agent_does_not_fall_back_to_host_on_docker_failure(
    tmp_path, monkeypatch
):
    _write_repo(tmp_path, {"main.py": "print('no host fallback')\n"})

    class DockerMock:
        def execute_python_file(self, repo_path, python_file):
            raise RuntimeError("execution image unavailable")

    monkeypatch.setattr(execution_agent, "DockerExecutionService", DockerMock)
    result = execution_agent.run_python_project(str(tmp_path))
    assert result.startswith("Docker execution failed for main.py:")
    assert "execution image unavailable" in result


def test_execution_order_and_no_errors_contract_are_preserved(tmp_path, monkeypatch):
    _write_repo(
        tmp_path,
        {
            "main.py": "import utils.calculator\n",
            "utils/__init__.py": "",
            "utils/calculator.py": "from utils import helper\n",
            "utils/helper.py": "value = 1\n",
        },
    )
    calls = []

    class DockerMock:
        def execute_python_file(self, repo_path, python_file):
            calls.append(python_file)
            return _execution_result()

    monkeypatch.setattr(execution_agent, "DockerExecutionService", DockerMock)
    assert execution_agent.run_python_project(str(tmp_path)) == "No errors"
    assert calls.index("utils/helper.py") < calls.index("utils/calculator.py")
    assert calls.index("utils/calculator.py") < calls.index("main.py")
