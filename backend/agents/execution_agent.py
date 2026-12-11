import subprocess
import os
import re
import ast
from dataclasses import dataclass
from pathlib import PurePosixPath


MODULE_NAME_MAP = {
    "cv2": "opencv-python",
    "sklearn": "scikit-learn",
    "PIL": "pillow",
    "yaml": "pyyaml"
}


# ---------------- Dependency Install ----------------

def install_dependencies(repo_path):

    requirements_file = os.path.join(repo_path, "requirements.txt")

    if os.path.exists(requirements_file):

        print("📦 Installing dependencies from requirements.txt")

        subprocess.run(
            ["pip", "install", "-r", "requirements.txt"],
            cwd=repo_path,
            check=False
        )

        print("✅ Dependencies installed")


# ---------------- Python File Detection ----------------

def get_all_python_files(repo_path, include_init=False):

    python_files = []

    ignore_files = ["setup.py", "conftest.py"]
    ignore_dirs = ["__pycache__", "venv", ".venv", ".git"]

    for root, dirs, files in os.walk(repo_path):

        dirs[:] = [d for d in dirs if d not in ignore_dirs]

        for file in files:

            if not file.endswith(".py"):
                continue

            if file in ignore_files or (file == "__init__.py" and not include_init):
                continue

            full_path = os.path.join(root, file)

            relative_path = _normalize_relative_path(os.path.relpath(full_path, repo_path))

            python_files.append(relative_path)

    return sorted(python_files)


# ---------------- AST Import Extraction ----------------


@dataclass(frozen=True)
class ImportReference:
    module: str
    level: int = 0
    imported_names: tuple = ()
    kind: str = "static"


def _normalize_relative_path(path):
    """Use one separator for module mapping, independent of host platform."""
    return PurePosixPath(str(path).replace("\\", "/")).as_posix()


def _extract_import_references(file_path, parse_errors=None):
    try:
        with open(file_path, "r", encoding="utf-8") as source:
            tree = ast.parse(source.read(), filename=file_path)
    except (OSError, UnicodeError, SyntaxError) as exc:
        if parse_errors is not None:
            parse_errors.append(str(exc))
        return []

    importlib_names = {"importlib"}
    import_module_names = set()
    builtins_names = {"builtins"}
    import_function_names = {"__import__"}

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == "importlib":
                    importlib_names.add(alias.asname or "importlib")
                elif alias.name == "builtins":
                    builtins_names.add(alias.asname or "builtins")
        elif isinstance(node, ast.ImportFrom):
            if node.module == "importlib":
                for alias in node.names:
                    if alias.name == "import_module":
                        import_module_names.add(alias.asname or alias.name)
            elif node.module == "builtins":
                for alias in node.names:
                    if alias.name == "__import__":
                        import_function_names.add(alias.asname or alias.name)

    references = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            references.extend(
                ImportReference(alias.name, kind="static") for alias in node.names
            )
        elif isinstance(node, ast.ImportFrom):
            references.append(
                ImportReference(
                    node.module or "",
                    level=node.level,
                    imported_names=tuple(alias.name for alias in node.names),
                    kind="static",
                )
            )
        elif isinstance(node, ast.Call):
            is_importlib_call = (
                isinstance(node.func, ast.Attribute)
                and node.func.attr == "import_module"
                and isinstance(node.func.value, ast.Name)
                and node.func.value.id in importlib_names
            )
            is_import_function_call = (
                isinstance(node.func, ast.Name)
                and node.func.id in import_function_names
            )
            is_builtins_import_call = (
                isinstance(node.func, ast.Attribute)
                and node.func.attr == "__import__"
                and isinstance(node.func.value, ast.Name)
                and node.func.value.id in builtins_names
            )
            is_import_module_alias_call = (
                isinstance(node.func, ast.Name)
                and node.func.id in import_module_names
            )
            if not (
                is_importlib_call
                or is_import_function_call
                or is_builtins_import_call
                or is_import_module_alias_call
            ):
                continue
            if not node.args or not isinstance(node.args[0], ast.Constant):
                continue
            if not isinstance(node.args[0].value, str):
                continue

            module_name = node.args[0].value
            if not module_name:
                continue
            if module_name.startswith(".") and is_importlib_call and len(node.args) > 1:
                package = node.args[1]
                if isinstance(package, ast.Constant) and isinstance(package.value, str):
                    level = len(module_name) - len(module_name.lstrip("."))
                    package_parts = package.value.split(".")
                    keep = len(package_parts) - level + 1
                    resolved = package_parts[:keep] + module_name.lstrip(".").split(".")
                    references.append(ImportReference(".".join(resolved), kind="dynamic"))
                    continue
            references.append(ImportReference(module_name, kind="dynamic"))

    return references


def extract_imports(file_path):
    """Return imported module strings, preserving the original helper interface."""
    return [
        ("." * reference.level) + reference.module
        for reference in _extract_import_references(file_path)
    ]


def _module_candidates(repo_path, python_files):
    """Map importable module spellings to files, including nested source roots."""
    candidates = {}
    package_names = set()
    normalized_files = sorted({_normalize_relative_path(file) for file in python_files})

    for relative_path in normalized_files:
        path = PurePosixPath(relative_path)
        if path.suffix != ".py":
            continue
        if path.name == "__init__.py":
            parts = path.parts[:-1]
            is_package_init = True
        else:
            parts = path.with_suffix("").parts
            is_package_init = False

        # Every component boundary can be a Python source root (including a
        # wrapper directory in a clone). Ambiguous spellings are rejected below.
        for start in range(len(parts)):
            module_parts = parts[start:]
            if not module_parts:
                continue
            module_name = ".".join(module_parts)
            candidates.setdefault(module_name, set()).add(relative_path)
            if is_package_init:
                package_names.add(module_name)

        # Namespace packages have no __init__.py but are still local roots.
        for parent in path.parents:
            if str(parent) == ".":
                continue
            for start in range(len(parent.parts)):
                package_names.add(".".join(parent.parts[start:]))

    return candidates, package_names


def _relative_module_name(reference, importer_path):
    if reference.level == 0:
        return reference.module

    importer = PurePosixPath(importer_path)
    package_parts = importer.parts[:-1]

    if reference.level > len(package_parts):
        return None
    keep = len(package_parts) - reference.level + 1
    resolved_parts = list(package_parts[:keep])
    if reference.module:
        resolved_parts.extend(reference.module.split("."))
    return ".".join(resolved_parts)


def _resolve_module(module_name, candidates):
    if not module_name:
        return None
    paths = candidates.get(module_name, set())
    if len(paths) == 1:
        return next(iter(paths))
    return None


def analyze_dependencies(repo_path, python_files):
    """Build local edges and report imports that are unresolved or external.

    The returned graph combines static and literal dynamic edges for compatibility;
    the two edge types are also exposed separately in the returned analysis.
    """
    module_candidates, package_names = _module_candidates(repo_path, python_files)
    graph = {}
    static_graph = {}
    dynamic_graph = {}
    unresolved_internal = {}
    external_imports = {}
    parse_errors = {}
    files = sorted({_normalize_relative_path(file) for file in python_files})

    for importer in files:
        file_path = os.path.join(repo_path, *PurePosixPath(importer).parts)
        static_edges = set()
        dynamic_edges = set()
        unresolved = set()
        external = set()
        file_parse_errors = []

        references = _extract_import_references(file_path, file_parse_errors)
        if file_parse_errors:
            parse_errors[importer] = file_parse_errors
        for reference in references:
            module_name = _relative_module_name(reference, importer)
            if module_name is None:
                unresolved.add(("." * reference.level) + reference.module)
                continue

            resolved_paths = set()
            module_path = _resolve_module(module_name, module_candidates)
            if module_path and module_path != importer:
                resolved_paths.add(module_path)

            # Importing a submodule also initializes its repository-local packages.
            components = module_name.split(".")
            for end in range(1, len(components)):
                package_path = _resolve_module(".".join(components[:end]), module_candidates)
                if package_path and PurePosixPath(package_path).name == "__init__.py":
                    resolved_paths.add(package_path)

            # A from-list can import submodules as well as attributes.
            for imported_name in reference.imported_names:
                if imported_name == "*" or not imported_name.isidentifier():
                    continue
                child_path = _resolve_module(
                    module_name + "." + imported_name, module_candidates
                )
                if child_path:
                    resolved_paths.add(child_path)

            if not module_path:
                first_component = module_name.split(".", 1)[0]
                has_local_ancestor = any(
                    module_name == known or module_name.startswith(known + ".")
                    for known in module_candidates
                ) or any(
                    module_name == package or module_name.startswith(package + ".")
                    for package in package_names
                ) or first_component in package_names
                display_name = ("." * reference.level) + reference.module
                if has_local_ancestor:
                    unresolved.add(display_name)
                else:
                    external.add(display_name)

            if not resolved_paths:
                continue

            target_edges = dynamic_edges if reference.kind == "dynamic" else static_edges
            target_edges.update(resolved_paths)

        static_graph[importer] = sorted(static_edges)
        dynamic_graph[importer] = sorted(dynamic_edges)
        graph[importer] = sorted(static_edges | dynamic_edges)
        if unresolved:
            unresolved_internal[importer] = sorted(unresolved)
        if external:
            external_imports[importer] = sorted(external)

    return {
        "graph": graph,
        "static_graph": static_graph,
        "dynamic_graph": dynamic_graph,
        "unresolved_internal": unresolved_internal,
        "external_imports": external_imports,
        "parse_errors": parse_errors,
    }


def build_dependency_graph(repo_path, python_files):
    """Compatibility wrapper returning the original file-to-dependencies mapping."""
    return analyze_dependencies(repo_path, python_files)["graph"]


# ---------------- Execution Order ----------------


class DependencyCycleError(ValueError):
    """Raised when the dependency graph contains a cycle."""


def get_execution_order(graph):
    states = {}
    stack = []
    order = []

    def visit(node):
        state = states.get(node, 0)
        if state == 2:
            return
        if state == 1:
            start = stack.index(node)
            cycle = stack[start:] + [node]
            raise DependencyCycleError(" -> ".join(cycle))

        states[node] = 1
        stack.append(node)
        for dependency in sorted(set(graph.get(node, []))):
            if dependency not in graph:
                # Graphs produced here contain only repository files; tolerate
                # unknown nodes for callers that pass older hand-built graphs.
                continue
            visit(dependency)
        stack.pop()
        states[node] = 2
        order.append(node)

    for node in sorted(graph):
        visit(node)
    return order


# ---------------- Entry Detection ----------------

def detect_entry_file(repo_path, python_files, graph):

    # 1️⃣ check __main__
    for file in python_files:

        file_path = os.path.join(repo_path, file)

        try:
            with open(file_path, "r", encoding="utf-8") as f:

                if 'if __name__ == "__main__"' in f.read():
                    return file

        except:
            pass

    # 2️⃣ graph based detection

    imported_files = set()

    for deps in graph.values():
        imported_files.update(deps)

    for file in graph:

        if file not in imported_files and graph[file]:
            return file

    return None


# ---------------- Missing Module Installer ----------------

def install_missing_module(error_output):

    match = re.search(r"No module named '(.+?)'", error_output)

    if not match:
        return False

    module_name = match.group(1)

    pip_name = MODULE_NAME_MAP.get(module_name, module_name)

    print(f"📦 Installing missing module: {pip_name}")

    subprocess.run(["pip", "install", pip_name], check=False)

    return True


# ---------------- Main Execution ----------------

def run_python_project(repo_path, target_file=None):

    try:

        install_dependencies(repo_path)

        python_files = get_all_python_files(repo_path)
        graph_files = get_all_python_files(repo_path, include_init=True)

        if not python_files:
            return "No Python files found."

        print(f"\n🔎 Found {len(python_files)} Python files.\n")

        # Build dependency graph
        analysis = analyze_dependencies(repo_path, graph_files)
        graph = analysis["graph"]

        print("📊 Dependency Graph:")

        for k, v in graph.items():
            print(f"{k} -> {v}")

        if any(analysis["dynamic_graph"].values()):
            print("\nLiteral dynamic dependency edges:")
            for importer, dependencies in analysis["dynamic_graph"].items():
                if dependencies:
                    print(f"{importer} -> {dependencies}")
        if analysis["unresolved_internal"]:
            print("\nUnresolved repository-local imports:")
            for importer, modules in analysis["unresolved_internal"].items():
                print(f"{importer} -> {modules}")
        if analysis["external_imports"]:
            print("\nExternal imports (not graph nodes):")
            for importer, modules in analysis["external_imports"].items():
                print(f"{importer} -> {modules}")
        if analysis["parse_errors"]:
            print("\nPython files whose imports could not be analyzed:")
            for importer, errors in analysis["parse_errors"].items():
                print(f"{importer} -> {errors}")

        # Get execution order
        try:
            ordered_graph_files = get_execution_order(graph)
        except DependencyCycleError as exc:
            message = f"Dependency cycle detected: {exc}"
            print(f"\n❌ {message}")
            return message
        # Package initializers participate in module resolution and graph
        # ordering, but retain the engine's previous policy of not executing
        # __init__.py as a standalone script.
        execution_order = [file for file in ordered_graph_files if file in python_files]

        print("\n🚀 Initial execution order:", execution_order)

        # Detect entry file
        entry_file = detect_entry_file(repo_path, python_files, graph)

        if entry_file and entry_file in execution_order:

            execution_order.remove(entry_file)

            execution_order.append(entry_file)

            print(f"\n🎯 Entry file detected: {entry_file}")

        print("🎯 Final execution order:", execution_order)

        installed_modules = set()

        # Execute files
        for file in execution_order:

            print("\nRunning:", file)

            while True:

                try:

                    result = subprocess.run(
                        ["python", file],
                        cwd=repo_path,
                        capture_output=True,
                        text=True,
                        timeout=20,
                        env={**os.environ, "PYTHONPATH": repo_path}
                    )

                    if result.stdout:
                        print("STDOUT:", result.stdout)

                    if result.stderr:
                        print("STDERR:", result.stderr)

                    if result.returncode != 0:

                        match = re.search(r"No module named '(.+?)'", result.stderr)

                        if match:

                            module_name = match.group(1)

                            if module_name in installed_modules:
                                break

                            success = install_missing_module(result.stderr)

                            if success:
                                installed_modules.add(module_name)
                                print("🔁 Re-running after installing dependency\n")
                                continue

                        print(f"\n❌ Error detected in {file}")

                        return f"File: {file}\n{result.stderr}"

                    else:

                        print(f"✅ {file} executed successfully")
                        break

                except subprocess.TimeoutExpired:

                    print(f"⏱ Timeout in {file}")

                    return f"TimeoutError: {file} stuck."

        print("\n🎉 All Python files executed successfully")

        return "No errors"

    except Exception as e:

        return str(e)
