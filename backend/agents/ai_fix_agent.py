from services.ai_service import query_model


def _strip_markdown_fences(text):
    lines = text.splitlines()
    if len(lines) >= 2 and lines[0].strip().startswith("```") and lines[-1].strip() == "```":
        return "\n".join(lines[1:-1])
    return text


def _extract_valid_python(text):
    """Remove code fences without dropping potentially important source lines."""
    cleaned = _strip_markdown_fences(text).strip()
    return cleaned + ("\n" if text.endswith(("\n", "\r")) and cleaned else "")

def get_fix(error_message, original_code):

    prompt = f"""
You are an expert Python debugging agent.

The following Python program has an error.

ERROR MESSAGE:
{error_message}

ORIGINAL CODE:
{original_code}

INSTRUCTIONS:
1. Make the smallest targeted change that addresses the reported error.
2. Return the FULL corrected Python file because the caller replaces one file.
3. Preserve existing imports, dynamic imports, function/class signatures, module
   boundaries, comments, configuration reads, input() calls, and unrelated logic.
4. Do not copy functions or classes from imported modules into this file.
5. Do not add fallback implementations that hide failed imports.
6. Do not replace input(), environment variables, or configuration with hardcoded values.
7. Do NOT include explanations or markdown fences; output only Python code.
8. Do not return partial code.

Return only the corrected full Python code.
"""

    response = query_model(prompt)

    # Safety cleanup + preamble stripping for non-code first lines.
    return _extract_valid_python(response)
