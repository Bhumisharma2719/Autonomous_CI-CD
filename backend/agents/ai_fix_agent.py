from services.ai_service import query_model
import ast


def _strip_markdown_fences(text):
    return text.replace("```python", "").replace("```", "")


def _extract_valid_python(text):
    """Drop leading non-code lines until the response parses as Python."""
    cleaned = _strip_markdown_fences(text).strip()
    if not cleaned:
        return cleaned

    lines = cleaned.splitlines()

    # Best-effort recovery for model preambles like:
    # "Here is the corrected Python program:"
    for start in range(0, len(lines)):
        candidate = "\n".join(lines[start:]).strip()
        if not candidate:
            continue
        try:
            ast.parse(candidate)
            return candidate
        except SyntaxError:
            continue

    # Fallback to cleaned text; downstream patch step will validate again.
    return cleaned

def get_fix(error_message, original_code):

    prompt = f"""
You are an expert Python debugging agent.

The following Python program has an error.

ERROR MESSAGE:
{error_message}

ORIGINAL CODE:
{original_code}

INSTRUCTIONS:
1. Fix ALL errors in the code.
2. Return the FULL corrected Python file.
3. Do NOT include explanations.
4. Do NOT include markdown like ```python or ``` .
5. If the program is waiting for input(), replace input() with a default value.
   Example:
       name = "Test User"
6. Ensure the final code runs without syntax or runtime errors.
7. Do not return partial code.
8. Output only pure Python code.

Return only the corrected full Python code.
"""

    response = query_model(prompt)

    # Safety cleanup + preamble stripping for non-code first lines.
    return _extract_valid_python(response)