from pathlib import Path
import subprocess
import sys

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


def _run_project_recording_commands(tmp_path, monkeypatch, sources):
    for relative_path, content in sources.items():
        file_path = tmp_path / relative_path
        file_path.parent.mkdir(parents=True, exist_ok=True)
        file_path.write_text(content, encoding="utf-8")

    original_run = subprocess.run
    commands = []

    def record_run(command, *args, **kwargs):
        commands.append(list(command))
        return original_run(command, *args, **kwargs)

    monkeypatch.setattr(execution_agent.subprocess, "run", record_run)
    result = execution_agent.run_python_project(str(tmp_path))
    return result, commands


def test_local_utils_helper_and_calculator_imports_never_trigger_pip(
    tmp_path, monkeypatch
):
    result, commands = _run_project_recording_commands(
        tmp_path,
        monkeypatch,
        {
            "main.py": (
                "from utils.calculator import add\n"
                "import importlib\n"
                "importlib.import_module('utils.helper')\n"
                "print(add(2, 4))\n"
            ),
            # An explicit package initializer prevents an unrelated installed
            # regular package named utils from shadowing this fixture.
            "utils/__init__.py": "",
            "utils/calculator.py": (
                "from utils.helper import bias\n"
                "def add(left, right): return left + right + bias\n"
            ),
            "utils/helper.py": "bias = 1\n",
        },
    )

    assert result == "No errors"
    assert all(command[0] == sys.executable for command in commands)
    assert not any("pip" in " ".join(command).casefold() for command in commands)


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

    result, commands = _run_project_recording_commands(
        tmp_path, monkeypatch, sources
    )

    assert all(command[0] == sys.executable for command in commands)
    assert not any("pip" in " ".join(command).casefold() for command in commands)
    if expected_message is None:
        assert result == "No errors"
    else:
        assert result.startswith("File: main.py\n")
        assert expected_message in result
        assert result != "No errors"


def test_requirements_file_is_not_installed_into_host_environment(
    tmp_path, monkeypatch, capsys
):
    result, commands = _run_project_recording_commands(
        tmp_path,
        monkeypatch,
        {
            "requirements.txt": "untrusted-package-name-that-is-not-installed\n",
            "main.py": "print('safe')\n",
        },
    )

    assert result == "No errors"
    assert "Automatic dependency installation is disabled" in capsys.readouterr().out
    assert all(command[0] == sys.executable for command in commands)
    assert not any("pip" in " ".join(command).casefold() for command in commands)


def test_scanner_uses_active_python_interpreter(tmp_path, monkeypatch):
    file_path = tmp_path / "main.py"
    file_path.write_text("print('scanner-fixture')\n", encoding="utf-8")
    original_run = subprocess.run
    commands = []

    def record_run(command, *args, **kwargs):
        commands.append(list(command))
        return original_run(command, *args, **kwargs)

    monkeypatch.setattr(scanner_agent.subprocess, "run", record_run)
    assert scanner_agent.scan_repo(str(tmp_path)) == {str(file_path): "OK"}
    assert len(commands) == 2
    assert all(command[0] == sys.executable for command in commands)
