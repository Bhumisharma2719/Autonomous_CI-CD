import subprocess
import os
import re
import ast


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

def get_all_python_files(repo_path):

    python_files = []

    ignore_files = ["__init__.py", "setup.py", "conftest.py"]
    ignore_dirs = ["__pycache__", "venv", ".venv", ".git"]

    for root, dirs, files in os.walk(repo_path):

        dirs[:] = [d for d in dirs if d not in ignore_dirs]

        for file in files:

            if not file.endswith(".py"):
                continue

            if file in ignore_files:
                continue

            full_path = os.path.join(root, file)

            relative_path = os.path.relpath(full_path, repo_path)

            python_files.append(relative_path)

    return python_files


# ---------------- AST Import Extraction ----------------

def extract_imports(file_path):

    imports = []

    try:

        with open(file_path, "r", encoding="utf-8") as f:
            tree = ast.parse(f.read())

        for node in ast.walk(tree):

            if isinstance(node, ast.Import):

                for alias in node.names:
                    imports.append(alias.name)

            elif isinstance(node, ast.ImportFrom):

                if node.module:
                    imports.append(node.module)

    except:
        pass

    return imports


# ---------------- Dependency Graph ----------------

def build_dependency_graph(repo_path, python_files):

    graph = {}

    module_to_file = {}

    for file in python_files:

        module_name = os.path.splitext(file)[0].replace(os.sep, ".")

        module_to_file[module_name] = file

    for file in python_files:

        graph[file] = []

        file_path = os.path.join(repo_path, file)

        imports = extract_imports(file_path)

        for module in imports:

            for key in module_to_file:

                if module.startswith(key):
                    graph[file].append(module_to_file[key])

    return graph


# ---------------- Execution Order ----------------

def get_execution_order(graph):

    visited = set()
    order = []

    def dfs(node):

        if node in visited:
            return

        visited.add(node)

        for dep in graph.get(node, []):
            dfs(dep)

        order.append(node)

    for node in graph:
        dfs(node)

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

        if not python_files:
            return "No Python files found."

        print(f"\n🔎 Found {len(python_files)} Python files.\n")

        # Build dependency graph
        graph = build_dependency_graph(repo_path, python_files)

        print("📊 Dependency Graph:")

        for k, v in graph.items():
            print(f"{k} -> {v}")

        # Get execution order
        execution_order = get_execution_order(graph)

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