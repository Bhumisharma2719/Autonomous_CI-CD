import os

from services.docker_execution_service import DockerExecutionService


def scan_repo(repo_path):

    repo_path = os.path.abspath(repo_path)

    results = {}
    docker_service = DockerExecutionService()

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

            # Docker execution covers parsing and runtime behavior in isolation.
            try:
                relative_file = os.path.relpath(file_path, repo_path)
                execution = docker_service.execute_python_file(repo_path, relative_file)

                if execution.succeeded:
                    results[file_path] = "OK"
                elif execution.timed_out:
                    results[file_path] = execution.stderr or (
                        f"TimeoutError: {relative_file} exceeded the Docker execution timeout"
                    )
                else:
                    results[file_path] = execution.stderr or (
                        f"Python execution failed with exit status {execution.return_code}"
                    )

            except Exception as exc:
                results[file_path] = f"Docker execution failed for {file_path}: {exc}"

    return results
