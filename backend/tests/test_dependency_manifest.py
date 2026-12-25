"""Unit tests for strict, read-only repository requirements validation."""

import hashlib
import os
from pathlib import Path
import socket
import subprocess
import sys

import pytest

from services import dependency_manifest
from services.dependency_manifest import (
    RequirementsValidationError,
    validate_requirements_file,
    validate_requirements_text,
)


HASH_A = "a" * 64
HASH_B = "b" * 64


def entry(requirement, digest=HASH_A):
    return f"{requirement} --hash=sha256:{digest}"


def test_valid_single_exact_pin_returns_typed_canonical_result():
    validated = validate_requirements_text(entry("requests==2.32.4"))

    assert len(validated.requirements) == 1
    requirement = validated.requirements[0]
    assert requirement.name == "requests"
    assert requirement.version == "2.32.4"
    assert requirement.extras == ()
    assert requirement.marker is None
    assert requirement.hashes == (HASH_A,)
    assert validated.canonical_manifest == entry("requests==2.32.4") + "\n"
    assert validated.sha256_digest == hashlib.sha256(
        validated.canonical_manifest.encode("utf-8")
    ).hexdigest()


def test_names_are_normalized_and_multiple_requirements_sorted():
    validated = validate_requirements_text(
        f"Zed_Pkg==1.0 --hash=sha256:{HASH_A}\n"
        f"Requests==2.32.4 --hash=sha256:{HASH_B}\n"
    )

    assert [item.name for item in validated.requirements] == ["requests", "zed-pkg"]
    assert validated.canonical_manifest == (
        f"requests==2.32.4 --hash=sha256:{HASH_B}\n"
        f"zed-pkg==1 --hash=sha256:{HASH_A}\n"
    )


def test_extras_are_canonicalized_without_environment_markers():
    validated = validate_requirements_text(
        f"Demo_Pkg[Feature_B,feature-a]==1.0 --hash=sha256:{HASH_A}"
    )

    requirement = validated.requirements[0]
    assert requirement.name == "demo-pkg"
    assert requirement.extras == ("feature-a", "feature-b")
    assert requirement.marker is None
    assert validated.canonical_manifest == (
        f"demo-pkg[feature-a,feature-b]==1 --hash=sha256:{HASH_A}\n"
    )


@pytest.mark.parametrize(
    "marker",
    [
        "python_version >= '3.11'",
        "python_version >= '3.11' and sys_platform == 'linux'",
        'platform_release == "#release"',
    ],
)
def test_environment_markers_are_rejected_explicitly(marker):
    with pytest.raises(RequirementsValidationError, match="environment markers are not supported"):
        validate_requirements_text(
            f"demo==1.0; {marker} --hash=sha256:{HASH_A}"
        )


def test_multiple_hashes_are_validated_deduplicated_and_sorted():
    validated = validate_requirements_text(
        f"sample==1.2 --hash=sha256:{HASH_B} --hash sha256:{HASH_A} "
        f"--hash=sha256:{HASH_A}"
    )

    assert validated.requirements[0].hashes == (HASH_A, HASH_B)
    assert validated.canonical_manifest == (
        f"sample==1.2 --hash=sha256:{HASH_A} --hash=sha256:{HASH_B}\n"
    )


def test_comments_and_blank_lines_are_ignored():
    validated = validate_requirements_text(
        "\n# ordinary comment\n"
        f"demo==1.0 --hash=sha256:{HASH_A} "
        "# trailing comment mentioning --index-url\n"
    )

    assert len(validated.requirements) == 1
    assert validated.requirements[0].marker is None
    assert "index-url" not in validated.canonical_manifest


def test_equivalent_input_formatting_has_identical_canonical_digest():
    first = validate_requirements_text(
        f"ZED_PKG==1.0.0 --hash=sha256:{HASH_B}\n"
        f"Demo[Z_EXTRA,A_EXTRA]==2.0 --hash=sha256:{HASH_A}"
    )
    second = validate_requirements_text(
        "  # comment\n"
        f"demo[a-extra,z-extra]==2 --hash=sha256:{HASH_A} # note\n"
        f"zed-pkg==1 --hash=sha256:{HASH_B}\n"
    )

    assert first.canonical_manifest == second.canonical_manifest
    assert first.sha256_digest == second.sha256_digest


@pytest.mark.parametrize(
    "manifest",
    [
        "requests\n",  # no version pin
        entry("requests>=2.0,<3"),  # range
        entry("requests==2.*"),  # wildcard
        "requests==2.32.4\n",  # missing hash
        "requests==2.32.4 --hash=sha256:abcd\n",  # too short
        f"requests==2.32.4 --hash=sha256:{'g' * 64}\n",  # non-hex
        entry("requests==2.32.4") + "\n" + entry("REQUESTS==2.32.4", HASH_B),
        entry("requests==2.32.4") + "\n" + entry("requests==2.32.5", HASH_B),
        f"requests @ https://example.invalid/requests.whl --hash=sha256:{HASH_A}\n",
        f"requests @ git+https://example.invalid/repo.git --hash=sha256:{HASH_A}\n",
        "-e ./local-project\n",
        "./local-package.whl\n",
        "C:\\local\\package.whl\n",
        "-r other-requirements.txt\n",
        "--requirement other-requirements.txt\n",
        "-c constraints.txt\n",
        "--constraint constraints.txt\n",
        "--index-url https://packages.example.invalid/simple\n",
        "--extra-index-url https://packages.example.invalid/simple\n",
        "--trusted-host packages.example.invalid\n",
        "--find-links ./wheelhouse\n",
        entry("requests==2.32.4") + " --pre\n",
        "not a valid requirement !!!\n",
        "==1.0 --hash=sha256:" + HASH_A + "\n",
        entry("requests==2.32.4") + " \\\n--index-url https://example.invalid/simple\n",
        entry("requests==2.32.4") + " \\\n--hash=sha256:" + HASH_B + "\n",
    ],
)
def test_unsupported_or_unsafe_manifest_fails_closed(manifest):
    with pytest.raises(RequirementsValidationError):
        validate_requirements_text(manifest)


@pytest.mark.parametrize(
    "manifest",
    [
        entry("package==1.0,==1.0"),
        entry("package==1.0,==2.0"),
        entry("package>=1.0,==1.0"),
        entry("package===1.0"),
        entry("package==1.*"),
        entry("package==1.0+custom"),
        entry("package==2.0+vendor.1"),
    ],
)
def test_only_one_exact_public_version_pin_is_accepted(manifest):
    with pytest.raises(RequirementsValidationError):
        validate_requirements_text(manifest)


@pytest.mark.parametrize("version", ["1", "1.0", "2.3.4.post1", "3!1.2"])
def test_ordinary_exact_public_version_pins_are_accepted(version):
    validated = validate_requirements_text(entry(f"package=={version}"))
    assert validated.requirements[0].version


def test_same_normalized_package_with_different_extras_is_rejected():
    manifest = (
        entry("Demo_Pkg[feature_a]==1.0")
        + "\n"
        + entry("demo-pkg[feature-b]==1.0", HASH_B)
    )
    with pytest.raises(RequirementsValidationError, match="duplicate package declaration"):
        validate_requirements_text(manifest)


@pytest.mark.parametrize(
    "spacing",
    [
        "\t--hash=sha256:",
        " \t --hash\tsha256:",
        " --hash =sha256:",
    ],
)
def test_hash_option_whitespace_and_quotes_are_strict(spacing):
    value = spacing + HASH_A + ('"' if '"' in spacing else "'" if "'" in spacing else "")
    manifest = f"package==1.0{value}"
    if spacing.startswith("\t") or spacing == " \t --hash\tsha256:":
        validated = validate_requirements_text(manifest)
        assert validated.requirements[0].hashes == (HASH_A,)
    else:
        with pytest.raises(RequirementsValidationError):
            validate_requirements_text(manifest)


@pytest.mark.parametrize("quote", ['"', "'"])
def test_unclosed_hash_quotes_are_rejected(quote):
    with pytest.raises(RequirementsValidationError):
        validate_requirements_text(
            f"package==1.0 --hash={quote}sha256:{HASH_A}"
        )


def test_quoted_hash_value_is_accepted_and_canonicalized():
    validated = validate_requirements_text(
        f'package==1.0 --hash="sha256:{HASH_A}"'
    )
    assert validated.requirements[0].hashes == (HASH_A,)
    assert validated.canonical_manifest == entry("package==1") + "\n"


@pytest.mark.parametrize(
    "continuation",
    [
        " \\   ",
        " \\ # trailing comment",
        " \\\\",
    ],
)
def test_backslash_continuations_are_rejected_with_spacing_and_comments(continuation):
    with pytest.raises(RequirementsValidationError, match="line continuations"):
        validate_requirements_text(entry("package==1.0") + continuation + "\n")


def test_invalid_hash_algorithm_is_rejected():
    with pytest.raises(RequirementsValidationError, match="hash must be sha256"):
        validate_requirements_text(f"requests==2.32.4 --hash=sha512:{'a' * 128}")


def test_unsupported_hash_option_form_is_rejected():
    with pytest.raises(RequirementsValidationError, match="unsupported pip option"):
        validate_requirements_text(
            f"requests==2.32.4 --hash=sha256:{HASH_A} --config-settings=unsafe=true"
        )


def test_manifest_size_and_requirement_count_are_limited():
    with pytest.raises(RequirementsValidationError, match="byte limit"):
        validate_requirements_text("#" + ("x" * 1024 * 1024))

    many_lines = "\n".join(
        entry(f"package-{index}==1.0", f"{index % 10}" * 64)
        for index in range(1001)
    )
    with pytest.raises(RequirementsValidationError, match="requirement limit"):
        validate_requirements_text(many_lines)


def test_file_validation_is_read_only_and_does_not_change_input(tmp_path):
    path = tmp_path / "requirements.txt"
    original = (entry("requests==2.32.4") + "\n").encode("utf-8")
    path.write_bytes(original)

    result = validate_requirements_file(path)

    assert result.requirements[0].name == "requests"
    assert path.read_bytes() == original


def test_file_read_errors_are_reported_clearly(tmp_path):
    with pytest.raises(RequirementsValidationError, match="could not read UTF-8 manifest"):
        validate_requirements_file(tmp_path / "missing-requirements.txt")

    path = tmp_path / "invalid-encoding.txt"
    path.write_bytes(b"requests==1.0 --hash=sha256:" + b"a" * 64 + b"\xff")
    with pytest.raises(RequirementsValidationError, match="could not read UTF-8 manifest"):
        validate_requirements_file(path)


def test_file_validator_rejects_directory(tmp_path):
    with pytest.raises(RequirementsValidationError, match="regular file"):
        validate_requirements_file(tmp_path)


def test_file_validator_rejects_symlink(tmp_path):
    target = tmp_path / "real.txt"
    target.write_text(entry("requests==2.32.4"), encoding="utf-8")
    link = tmp_path / "requirements.txt"
    try:
        os.symlink(target, link)
    except (OSError, NotImplementedError) as exc:
        pytest.skip(f"symlink creation unavailable: {exc}")
    with pytest.raises(RequirementsValidationError, match="regular file"):
        validate_requirements_file(link)


def test_file_validator_rejects_parent_directory_symlink_where_supported(tmp_path):
    target_dir = tmp_path / "target"
    target_dir.mkdir()
    (target_dir / "requirements.txt").write_text(
        entry("requests==2.32.4"), encoding="utf-8"
    )
    parent_link = tmp_path / "linked-parent"
    try:
        os.symlink(target_dir, parent_link, target_is_directory=True)
    except (OSError, NotImplementedError) as exc:
        pytest.skip(f"directory symlink creation unavailable: {exc}")

    with pytest.raises(RequirementsValidationError):
        validate_requirements_file(parent_link / "requirements.txt")


@pytest.mark.skipif(os.name != "posix", reason="POSIX descriptor-relative open is required")
def test_final_symlink_replacement_during_open_fails_closed(tmp_path, monkeypatch):
    target = tmp_path / "target.txt"
    target.write_text(entry("requests==2.32.4"), encoding="utf-8")
    path = tmp_path / "requirements.txt"
    path.write_text(entry("requests==2.32.4"), encoding="utf-8")
    original_open = dependency_manifest.os.open
    replaced = False

    def replace_before_final_open(file, flags, *args, **kwargs):
        nonlocal replaced
        if file == path.name and kwargs.get("dir_fd") is not None and not replaced:
            replaced = True
            path.unlink()
            path.symlink_to(target)
        return original_open(file, flags, *args, **kwargs)

    monkeypatch.setattr(dependency_manifest.os, "open", replace_before_final_open)
    with pytest.raises(RequirementsValidationError, match="could not read"):
        validate_requirements_file(path)
    assert replaced


@pytest.mark.skipif(os.name != "nt", reason="Windows junction/reparse-point check")
def test_file_validator_rejects_junction_parent_where_supported(tmp_path):
    target_dir = tmp_path / "target"
    target_dir.mkdir()
    (target_dir / "requirements.txt").write_text(
        entry("requests==2.32.4"), encoding="utf-8"
    )
    junction = tmp_path / "junction"
    result = subprocess.run(
        ["cmd.exe", "/c", "mklink", "/J", str(junction), str(target_dir)],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        pytest.skip(f"Windows junction creation unavailable: {result.stderr or result.stdout}")
    with pytest.raises(RequirementsValidationError, match="parent path"):
        validate_requirements_file(junction / "requirements.txt")


def test_validation_does_not_invoke_subprocess_or_network(monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("validator attempted process or network access")

    monkeypatch.setattr(subprocess, "run", forbidden)
    monkeypatch.setattr(subprocess, "Popen", forbidden)
    monkeypatch.setattr(socket, "create_connection", forbidden)
    monkeypatch.setattr(socket.socket, "connect", forbidden)

    result = validate_requirements_text(entry("requests==2.32.4"))
    assert result.requirements[0].name == "requests"


def test_empty_or_comment_only_manifest_has_deterministic_empty_digest():
    result = validate_requirements_text("\n# no packages needed\n")
    assert result.requirements == ()
    assert result.canonical_manifest == ""
    assert result.sha256_digest == hashlib.sha256(b"").hexdigest()
