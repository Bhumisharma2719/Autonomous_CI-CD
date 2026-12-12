import sys
import os
import difflib
import re
import hashlib

from agents.repo_agent import clone_or_pull_repo
from agents.execution_agent import run_python_project
from agents.ai_fix_agent import get_fix
from agents.patch_agent import apply_patch
from agents.report_agent import generate_report
from agents.commit_agent import commit_and_push
from agents.scanner_agent import scan_repo   # ⭐ NEW

MAX_ATTEMPTS = 5


def _fix_fingerprint(fix):
    return hashlib.sha256(str(fix).encode("utf-8")).hexdigest()


# Count logical code changes
def count_meaningful_changes(old_code, new_code):
    old_lines = old_code.splitlines()
    new_lines = new_code.splitlines()

    diff = difflib.ndiff(old_lines, new_lines)

    changes = 0

    for line in diff:
        if line.startswith("- ") or line.startswith("+ "):
            code_part = line[2:].split("#")[0].strip()

            if code_part == "":
                continue

            changes += 1

    return changes // 2


# 🔎 Find entry file automatically
def find_entry_file(repo_path):

    priority_files = [
        "main.py",
        "app.py",
        "run.py",
        "server.py",
        "manage.py"
    ]

    ignore_files = [
        "setup.py",
        "__init__.py",
        "conftest.py"
    ]

    # Step 1 → search priority files
    for root, dirs, files in os.walk(repo_path):
        for file in files:
            if file in priority_files:
                return os.path.join(root, file)

    # Step 2 → search other python files but ignore unwanted ones
    for root, dirs, files in os.walk(repo_path):
        for file in files:

            if not file.endswith(".py"):
                continue

            if file in ignore_files:
                continue

            if file.startswith("test_") or file.endswith("_test.py"):
                continue

            return os.path.join(root, file)

    return None


# 🔎 Detect which file caused error
def detect_error_file(error_output):

    matches = re.findall(r'File "(.+?)"', error_output)

    if matches:
        return matches[-1]

    return None


def run():

    if len(sys.argv) < 2:
        print("Usage: python autonomous_agent.py <repo_url>")
        sys.exit(1)

    repo_url = sys.argv[1]

    # Clone repo
    path = clone_or_pull_repo(repo_url)

    print("\n🔎 Scanning repository...")

    entry_file = find_entry_file(path)

    if not entry_file:
        print("❌ No Python entry file found.")
        return

    entry_name = os.path.relpath(entry_file, path)

    print(f"🚀 Entry file detected: {entry_name}")

    # ⭐ NEW → scan entire repo
    print("\n🔎 Scanning all Python files...\n")

    scan_results = scan_repo(path)

    files_with_errors = []

    for file, status in scan_results.items():

        relative_path = os.path.relpath(file, path)

        if status == "OK":
            print(f"✅ {relative_path} → No issues")

        else:
            print(f"❌ {relative_path} → Error detected")
            files_with_errors.append(file)

    # ⭐ Fix files that have errors
    for file_path in files_with_errors:

        print(f"\n🔧 Fixing file: {os.path.relpath(file_path, path)}")

        seen_fix_fingerprints = set()

        for attempt in range(1, MAX_ATTEMPTS + 1):

            print(f"\nAttempt {attempt}")

            with open(file_path, "r", encoding="utf-8") as f:
                original_code = f.read()

            # get latest error
            error = scan_repo(path)[file_path]

            if error == "OK":
                print("✅ Issue resolved.")
                break

            # get AI fix
            fix = get_fix(error, original_code)

            fingerprint = _fix_fingerprint(fix)
            if fingerprint in seen_fix_fingerprints:
                print("Repeated identical AI patch; stopping retries for this file.")
                break
            seen_fix_fingerprints.add(fingerprint)

            patched = apply_patch(
                file_path,
                fix,
                repo_path=path,
                original_code=original_code,
                error_message=error,
            )

            if not patched:
                print("⚠ AI response was invalid. Skipping this attempt.")
                continue

            print("🔧 Fix applied.")

            with open(file_path, "r", encoding="utf-8") as f:
                updated_code = f.read()

            modification_count = count_meaningful_changes(original_code, updated_code)

            print(f"📊 {modification_count} logical modification(s) made.")

    # ⭐ After fixing syntax errors → run project
    print("\n🚀 Running project after fixes...\n")

    error = run_python_project(path, entry_name)

    if error == "No errors":
        print("✅ Project executed successfully.")
        commit_and_push(path)
        generate_report("All errors fixed", "Final version stable")

    else:
        print("⚠ Runtime errors may still exist.")
        print("🛑 Push skipped because project still has errors.")
        generate_report("Partial fixes applied", "Runtime errors remain")


if __name__ == "__main__":
    run()
