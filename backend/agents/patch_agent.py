import ast


def _strip_markdown_fences(text):
    return text.replace("```python", "").replace("```", "")


def _extract_valid_python(text):
    cleaned = _strip_markdown_fences(text).strip()
    if not cleaned:
        return None

    lines = cleaned.splitlines()

    for start in range(0, len(lines)):
        candidate = "\n".join(lines[start:]).strip()
        if not candidate:
            continue
        try:
            ast.parse(candidate)
            return candidate
        except SyntaxError:
            continue

    return None


def apply_patch(file_path, corrected_code):

    valid_code = _extract_valid_python(corrected_code)

    if valid_code is None:
        print("Patch rejected: AI response is not valid Python code.")
        return False

    with open(file_path, "w", encoding="utf-8") as f:
        f.write(valid_code)

    print("Patch applied.")
    return True