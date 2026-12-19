import os
import subprocess
import sys


def scan_repo(repo_path):

    repo_path = os.path.abspath(repo_path)

    results = {}

    ignore_dirs = [
        "__pycache__",
        ".git",
        "venv",
        ".venv"
    ]

    for root, dirs, files in os.walk(repo_path):

        dirs[:] = [d for d in dirs if d not in ignore_dirs]

        for file in files:

            if not file.endswith(".py"):
                continue

            file_path = os.path.join(root, file)

            # STEP 1 — Syntax check
            try:

                syntax_check = subprocess.run(
                    [sys.executable, "-m", "py_compile", file_path],
                    capture_output=True,
                    text=True
                )

                if syntax_check.returncode != 0:

                    results[file_path] = syntax_check.stderr
                    continue

            except Exception as e:

                results[file_path] = str(e)
                continue

            # STEP 2 — Runtime check
            try:

                runtime_check = subprocess.run(
                    [sys.executable, file_path],
                    capture_output=True,
                    text=True,
                    timeout=5,
                    env={**os.environ, "PYTHONPATH": repo_path}
                )

                if runtime_check.returncode != 0:

                    results[file_path] = runtime_check.stderr

                else:

                    results[file_path] = "OK"

            except subprocess.TimeoutExpired:

                results[file_path] = "TimeoutError: program waiting for input or infinite loop"

            except Exception as e:

                results[file_path] = str(e)

    return results
