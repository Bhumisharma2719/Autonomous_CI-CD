import ast
import os
from pathlib import Path
import stat
import tempfile

from agents.repair_validation import validate_repair


def _extract_valid_python(text):
    had_trailing_newline = text.endswith(("\n", "\r"))
    cleaned = text.strip()
    lines = cleaned.splitlines()
    if lines and lines[0].strip().startswith("```"):
        lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        cleaned = "\n".join(lines).strip()

    if not cleaned:
        return None
    try:
        ast.parse(cleaned)
    except SyntaxError:
        return None
    if had_trailing_newline:
        cleaned += "\n"
    return cleaned


def _atomic_write(path, content, mode):
    path = Path(path)
    descriptor, temporary_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(descriptor, "wb") as temporary_file:
            temporary_file.write(content)
            temporary_file.flush()
            os.fsync(temporary_file.fileno())
        os.chmod(temporary_name, mode)
        os.replace(temporary_name, path)
    finally:
        if os.path.exists(temporary_name):
            os.unlink(temporary_name)


def _snapshot_other_python_files(repo_path, target_path):
    root = Path(repo_path).resolve()
    target = Path(target_path).resolve()
    snapshot = {}
    for current_root, dirs, files in os.walk(root):
        dirs[:] = [
            directory for directory in dirs
            if directory not in {".git", ".venv", "venv", "__pycache__"}
        ]
        for filename in files:
            if not filename.endswith(".py"):
                continue
            path = (Path(current_root) / filename).resolve()
            if path == target:
                continue
            try:
                snapshot[path] = path.read_bytes()
            except OSError:
                snapshot[path] = None
    return snapshot


def _outside_scope_changes(snapshot, repo_path, target_path):
    root = Path(repo_path).resolve()
    target = Path(target_path).resolve()
    current = {}
    for current_root, dirs, files in os.walk(root):
        dirs[:] = [
            directory for directory in dirs
            if directory not in {".git", ".venv", "venv", "__pycache__"}
        ]
        for filename in files:
            if not filename.endswith(".py"):
                continue
            path = (Path(current_root) / filename).resolve()
            if path == target:
                continue
            try:
                current[path] = path.read_bytes()
            except OSError:
                current[path] = None
    changes = []
    for path in snapshot.keys() | current.keys():
        if snapshot.get(path) != current.get(path):
            changes.append(str(path))
    return changes


def apply_patch(
    file_path,
    corrected_code,
    repo_path=None,
    original_code=None,
    error_message="",
):
    """Validate and atomically apply a whole-file repair; preserve old call form."""
    target = Path(file_path)
    try:
        original_bytes = target.read_bytes()
        if original_code is None:
            original_code = original_bytes.decode("utf-8")
    except (OSError, UnicodeError) as exc:
        print(f"Patch rejected: could not read original file ({exc}).")
        return False

    valid_code = _extract_valid_python(corrected_code or "")
    if valid_code is None:
        print("Patch rejected: AI response is not a complete valid Python file.")
        return False
    if valid_code == original_code:
        print("Patch rejected: AI response did not change the file.")
        return False

    repository = Path(repo_path).resolve() if repo_path else target.parent.resolve()
    findings = validate_repair(
        repository, target, original_code, valid_code, error_message=error_message
    )
    if findings:
        print("Patch rejected by repair validation:")
        for finding in findings:
            print(f"- {finding}")
        return False

    outside_snapshot = _snapshot_other_python_files(repository, target)
    original_mode = stat.S_IMODE(target.stat().st_mode)
    replaced = False
    try:
        _atomic_write(target, valid_code.encode("utf-8"), original_mode)
        replaced = True
        persisted_code = target.read_text(encoding="utf-8")
        post_findings = validate_repair(
            repository, target, original_code, persisted_code, error_message=error_message
        )
        outside_changes = _outside_scope_changes(outside_snapshot, repository, target)
        if outside_changes:
            post_findings.extend(
                f"Changed Python file outside repair scope: {path}"
                for path in outside_changes
            )
        if post_findings:
            raise ValueError("; ".join(post_findings))
    except Exception as exc:
        restore_error = None
        if replaced:
            try:
                _atomic_write(target, original_bytes, original_mode)
            except Exception as restore_exc:
                restore_error = restore_exc
        if restore_error:
            print(f"Patch rejected, but restoring the original also failed: {restore_error}")
        else:
            print(f"Patch rejected and original restored: {exc}")
        return False

    print("Patch applied and validated.")
    return True
