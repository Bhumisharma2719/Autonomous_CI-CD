"""Conservative checks for AI-generated whole-file repairs."""

import ast
from collections import Counter
import os
from pathlib import Path
import re
import textwrap
import tokenize
from io import StringIO


IGNORED_DIRS = {".git", ".venv", "venv", "__pycache__"}
IMPORT_ERROR_MARKERS = (
    "importerror",
    "modulenotfounderror",
    "no module named",
    "cannot import name",
    "nameerror",
    "not defined",
)
SIGNATURE_ERROR_MARKERS = (
    "missing required positional argument",
    "unexpected keyword argument",
    "takes ",
    "positional argument",
    "got an unexpected",
)


def _parse(source):
    try:
        return ast.parse(source)
    except (SyntaxError, ValueError):
        return None


def _partial_tree(source):
    """Recover independent imports/definitions from a file with syntax errors."""
    body = []
    lines = source.splitlines(keepends=True)
    start_line = None
    try:
        tokens = tokenize.generate_tokens(StringIO(source).readline)
        for token in tokens:
            if token.type not in {
                tokenize.ENCODING,
                tokenize.INDENT,
                tokenize.DEDENT,
                tokenize.NL,
                tokenize.NEWLINE,
                tokenize.COMMENT,
                tokenize.ENDMARKER,
            } and start_line is None:
                start_line = token.start[0]
            if token.type == tokenize.NEWLINE:
                end_line = token.end[0]
                if start_line is not None:
                    statement = textwrap.dedent("".join(lines[start_line - 1:end_line]))
                    node = _parse(statement)
                    if node is None and re.match(r"\s*(?:async\s+)?def\s+", statement):
                        header = statement.rstrip()
                        if not header.endswith(":"):
                            header += ":"
                        node = _parse(header + "\n    pass\n")
                    if node is not None:
                        body.extend(node.body)
                start_line = None
    except (tokenize.TokenError, IndentationError):
        pass
    return ast.Module(body=body, type_ignores=[])


def _dynamic_import_names(tree):
    importlib_names = {"importlib"}
    import_module_names = set()
    builtin_names = {"builtins"}
    import_names = {"__import__"}

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == "importlib":
                    importlib_names.add(alias.asname or "importlib")
                elif alias.name == "builtins":
                    builtin_names.add(alias.asname or "builtins")
        elif isinstance(node, ast.ImportFrom):
            if node.module == "importlib":
                import_module_names.update(
                    alias.asname or alias.name
                    for alias in node.names
                    if alias.name == "import_module"
                )
            elif node.module == "builtins":
                import_names.update(
                    alias.asname or alias.name
                    for alias in node.names
                    if alias.name == "__import__"
                )

    names = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        is_import_call = (
            isinstance(func, ast.Name) and func.id in import_names
        ) or (
            isinstance(func, ast.Attribute)
            and func.attr == "__import__"
            and isinstance(func.value, ast.Name)
            and func.value.id in builtin_names
        )
        is_importlib_call = (
            isinstance(func, ast.Name) and func.id in import_module_names
        ) or (
            isinstance(func, ast.Attribute)
            and func.attr == "import_module"
            and isinstance(func.value, ast.Name)
            and func.value.id in importlib_names
        )
        if not (is_import_call or is_importlib_call):
            continue
        if node.args and isinstance(node.args[0], ast.Constant):
            if isinstance(node.args[0].value, str):
                names.append(node.args[0].value)
    return names


def _import_relationships(tree):
    relationships = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            relationships.extend(
                ("import", alias.name, alias.asname)
                for alias in node.names
            )
        elif isinstance(node, ast.ImportFrom):
            module = ("." * node.level) + (node.module or "")
            relationships.extend(
                ("from", module, alias.name, alias.asname)
                for alias in node.names
            )
    relationships.extend(("dynamic", name) for name in _dynamic_import_names(tree))
    return Counter(relationships)


def _error_justifies_import_change(error_message, relationship):
    error = (error_message or "").lower()
    if not any(marker in error for marker in IMPORT_ERROR_MARKERS):
        return False
    components = [str(part).lower() for part in relationship[1:] if part]
    components.extend(
        component
        for part in tuple(components)
        for component in re.split(r"[./]", part)
        if component
    )
    return any(len(component) > 1 and component in error for component in components)


def _function_signatures(tree):
    signatures = Counter()

    def visit(body, parent=""):
        for node in body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                qualified_name = f"{parent}.{node.name}" if parent else node.name
                signatures[(qualified_name, ast.dump(node.args, include_attributes=False))] += 1
                visit(node.body, qualified_name)
            elif isinstance(node, ast.ClassDef):
                qualified_name = f"{parent}.{node.name}" if parent else node.name
                visit(node.body, qualified_name)
            elif isinstance(node, (ast.If, ast.Try, ast.With, ast.For, ast.While)):
                visit(getattr(node, "body", []), parent)
                visit(getattr(node, "orelse", []), parent)
                visit(getattr(node, "finalbody", []), parent)
                for handler in getattr(node, "handlers", []):
                    visit(handler.body, parent)

    visit(tree.body)
    return signatures


def _top_level_definitions(tree):
    definitions = Counter()
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            definitions[("function", node.name)] += 1
        elif isinstance(node, ast.ClassDef):
            definitions[("class", node.name)] += 1
    return definitions


def _fallback_definitions(tree):
    definitions = Counter()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Try) or not any(
            isinstance(child, (ast.Import, ast.ImportFrom))
            for statement in node.body
            for child in ast.walk(statement)
        ):
            continue
        for handler in node.handlers:
            exception_name = ast.unparse(handler.type) if handler.type else ""
            if exception_name and not any(
                name in exception_name
                for name in ("ImportError", "ModuleNotFoundError", "Exception")
            ):
                continue
            for child in ast.walk(handler):
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    definitions[("function", child.name)] += 1
                elif isinstance(child, ast.ClassDef):
                    definitions[("class", child.name)] += 1
    return definitions


def _comment_tokens(source):
    try:
        return Counter(
            token.string.strip()
            for token in tokenize.generate_tokens(StringIO(source).readline)
            if token.type == tokenize.COMMENT
        )
    except (tokenize.TokenError, IndentationError):
        return Counter()


def _environment_reads(tree):
    os_names = {"os"}
    getenv_names = {"getenv"}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == "os":
                    os_names.add(alias.asname or "os")
        elif isinstance(node, ast.ImportFrom) and node.module == "os":
            getenv_names.update(
                alias.asname or alias.name
                for alias in node.names
                if alias.name == "getenv"
            )

    reads = Counter()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            func = node.func
            is_getenv = isinstance(func, ast.Name) and func.id in getenv_names
            is_os_getenv = (
                isinstance(func, ast.Attribute)
                and func.attr == "getenv"
                and isinstance(func.value, ast.Name)
                and func.value.id in os_names
            )
            is_environ_get = (
                isinstance(func, ast.Attribute)
                and func.attr == "get"
                and isinstance(func.value, ast.Attribute)
                and func.value.attr == "environ"
                and isinstance(func.value.value, ast.Name)
                and func.value.value.id in os_names
            )
            if is_getenv or is_os_getenv or is_environ_get:
                key = node.args[0].value if node.args and isinstance(node.args[0], ast.Constant) else "<dynamic>"
                reads[("call", str(key), ast.dump(node, include_attributes=False))] += 1
        elif isinstance(node, ast.Subscript):
            value = node.value
            is_environ = (
                isinstance(value, ast.Attribute)
                and value.attr == "environ"
                and isinstance(value.value, ast.Name)
                and value.value.id in os_names
            )
            if is_environ:
                key_node = node.slice
                key = key_node.value if isinstance(key_node, ast.Constant) else "<dynamic>"
                reads[("subscript", str(key), ast.dump(node, include_attributes=False))] += 1
    return reads


def _input_assignments(tree):
    targets = set()
    for node in ast.walk(tree):
        value = getattr(node, "value", None)
        if not (
            isinstance(value, ast.Call)
            and isinstance(value.func, ast.Name)
            and value.func.id == "input"
        ):
            continue
        for target in getattr(node, "targets", [getattr(node, "target", None)]):
            if isinstance(target, ast.Name):
                targets.add(target.id)
    return targets


def _repo_definitions(repo_path, target_path, replacement_tree):
    definitions = Counter()
    root = Path(repo_path).resolve()
    target = Path(target_path).resolve()
    for current_root, dirs, files in os.walk(root):
        dirs[:] = sorted(directory for directory in dirs if directory not in IGNORED_DIRS)
        for filename in files:
            if not filename.endswith(".py"):
                continue
            path = (Path(current_root) / filename).resolve()
            if path == target:
                tree = replacement_tree
            else:
                try:
                    tree = _parse(path.read_text(encoding="utf-8"))
                except (OSError, UnicodeError):
                    continue
            if tree is not None:
                definitions.update(_top_level_definitions(tree))
    return definitions


def _signature_change_justified(error_message, function_name):
    error = (error_message or "").lower()
    return (
        "typeerror" in error
        and function_name.lower() in error
        and any(marker in error for marker in SIGNATURE_ERROR_MARKERS)
    )


def validate_repair(repo_path, target_path, original_code, proposed_code, error_message=""):
    """Return suspicious behavior/architecture changes in a candidate repair."""
    original_tree = _parse(original_code) or _partial_tree(original_code)
    proposed_tree = _parse(proposed_code)
    if proposed_tree is None:
        return ["The proposed file is not valid Python."]
    findings = []
    before_imports = _import_relationships(original_tree)
    after_imports = _import_relationships(proposed_tree)
    for relationship, count in (before_imports - after_imports).items():
        if not _error_justifies_import_change(error_message, relationship):
            findings.append(f"Removed import/dependency relationship: {relationship}")
    for relationship, count in (after_imports - before_imports).items():
        if not _error_justifies_import_change(error_message, relationship):
            findings.append(f"Added import/dependency relationship: {relationship}")

    before_signatures = _function_signatures(original_tree)
    after_signatures = _function_signatures(proposed_tree)
    old_by_name = {}
    new_by_name = {}
    for (name, signature), count in before_signatures.items():
        old_by_name.setdefault(name, Counter())[signature] += count
    for (name, signature), count in after_signatures.items():
        new_by_name.setdefault(name, Counter())[signature] += count
    for name in old_by_name.keys() | new_by_name.keys():
        if old_by_name.get(name, Counter()) != new_by_name.get(name, Counter()):
            if not _signature_change_justified(error_message, name.rsplit(".", 1)[-1]):
                findings.append(f"Changed function signature: {name}")

    before_input_count = sum(
        1 for node in ast.walk(original_tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "input"
    )
    after_input_count = sum(
        1 for node in ast.walk(proposed_tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "input"
    )
    if after_input_count < before_input_count:
        findings.append("Removed input() behavior; do not replace interactive input with a constant.")
    if not _input_assignments(original_tree).issubset(_input_assignments(proposed_tree)):
        findings.append("Replaced an input()-bound value; do not substitute a hardcoded value.")

    before_environment = _environment_reads(original_tree)
    after_environment = _environment_reads(proposed_tree)
    for read, count in (before_environment - after_environment).items():
        key = read[1]
        error = (error_message or "").lower()
        if not (key != "<dynamic>" and key.lower() in error and "keyerror" in error):
            findings.append(f"Removed or changed environment configuration read: {key}")

    for comment, count in (_comment_tokens(original_code) - _comment_tokens(proposed_code)).items():
        findings.append(f"Removed existing comment: {comment}")

    before_fallbacks = _fallback_definitions(original_tree)
    after_fallbacks = _fallback_definitions(proposed_tree)
    for definition, count in (after_fallbacks - before_fallbacks).items():
        findings.append(f"Added fallback implementation around an import: {definition}")

    before_definitions = _repo_definitions(repo_path, target_path, original_tree)
    after_definitions = _repo_definitions(repo_path, target_path, proposed_tree)
    for definition, count in (after_definitions - before_definitions).items():
        if after_definitions[definition] > 1:
            findings.append(f"Introduced duplicate top-level definition across modules: {definition}")

    return findings
