"""Strict, read-only validation for an untrusted repository requirements file.

Only named PyPI-style requirements with one exact PEP 440 ``==`` pin and one or
more SHA-256 hashes are accepted. This module parses text and reads files only; it
does not invoke pip, execute repository content, access the network, or install
packages. Hashes establish agreement with the declared digest, not package trust.

Environment markers are deliberately rejected until dependency resolution is
target-aware. ``sha256_digest`` identifies only this canonical manifest. It is
not a dependency-image cache key: a future cache key must include the target
environment and a deterministic, transitive, hash-verified dependency lock.
"""

from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
import re
import shlex
import stat

from packaging.requirements import InvalidRequirement, Requirement
from packaging.utils import canonicalize_name
from packaging.version import InvalidVersion, Version


MAX_MANIFEST_BYTES = 1024 * 1024
MAX_REQUIREMENT_LINES = 1000
MAX_LINE_LENGTH = 8192
_HASH_MARKER = "--hash=sha256:"
_SHA256_HEX = re.compile(r"^[0-9a-fA-F]{64}$")
_SINGLE_PIN = re.compile(
    r"^\s*[A-Za-z0-9][A-Za-z0-9._-]*"
    r"(?:\s*\[[A-Za-z0-9.,_\-\s]+\])?"
    r"\s*==\s*([^\s,;]+)\s*$"
)


class RequirementsValidationError(ValueError):
    """Raised when an untrusted requirements manifest violates the strict policy.

    ``line_number`` is ``None`` for file I/O and whole-manifest size errors.
    """

    def __init__(self, message, line_number=None):
        self.line_number = line_number
        prefix = f"requirements.txt line {line_number}: " if line_number else "requirements.txt: "
        super().__init__(prefix + message)


@dataclass(frozen=True)
class ValidatedRequirement:
    """Canonical validated information for one distribution requirement."""

    name: str
    version: str
    extras: tuple[str, ...]
    marker: str | None
    hashes: tuple[str, ...]

    def canonical_line(self):
        """Return this requirement in deterministic pip requirements syntax."""
        extras = f"[{','.join(self.extras)}]" if self.extras else ""
        marker = f"; {self.marker}" if self.marker else ""
        hashes = " ".join(f"{_HASH_MARKER}{digest}" for digest in self.hashes)
        return f"{self.name}{extras}=={self.version}{marker} {hashes}"


@dataclass(frozen=True)
class ValidatedRequirements:
    """Canonical manifest and SHA-256 digest of its UTF-8 representation."""

    requirements: tuple[ValidatedRequirement, ...]
    canonical_manifest: str
    sha256_digest: str


def validate_requirements_text(text):
    """Validate requirements text and return a deterministic immutable result.

    Accepted lines contain one named package requirement, a single exact ``==``
    public version pin, and one or more ``--hash=sha256:<64 hex characters>``
    options. Environment markers are rejected until resolution is target-aware.
    Blank lines and full-line or whitespace-delimited inline comments are ignored.
    Backslash continuations and all non-hash pip options are rejected.

    Raises:
        TypeError: ``text`` is not a string.
        RequirementsValidationError: a line is malformed, unsupported, unpinned,
            unhashed, duplicated, or exceeds a manifest resource limit.
    """
    if not isinstance(text, str):
        raise TypeError("requirements text must be a string")
    try:
        encoded = text.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise RequirementsValidationError("manifest contains invalid Unicode") from exc
    if len(encoded) > MAX_MANIFEST_BYTES:
        raise RequirementsValidationError(
            f"manifest exceeds the {MAX_MANIFEST_BYTES}-byte limit"
        )

    requirements = []
    seen_names = set()
    for line_number, raw_line in enumerate(text.splitlines(), start=1):
        if len(raw_line) > MAX_LINE_LENGTH:
            raise RequirementsValidationError(
                f"line exceeds the {MAX_LINE_LENGTH}-character limit", line_number
            )
        line = _strip_inline_comment(raw_line).strip()
        if not line:
            continue
        if line.lstrip().startswith(("-", "@")):
            raise RequirementsValidationError(
                "pip directives and unnamed requirements are not supported", line_number
            )
        if line.rstrip().endswith("\\"):
            raise RequirementsValidationError(
                "line continuations are not supported", line_number
            )

        requirement_text, hash_text = _split_hash_options(line, line_number)
        hashes = _parse_hash_options(hash_text, line_number)
        try:
            parsed = Requirement(requirement_text)
        except InvalidRequirement as exc:
            raise RequirementsValidationError(
                f"malformed requirement ({exc})", line_number
            ) from exc

        if parsed.url is not None:
            raise RequirementsValidationError(
                "direct URL and VCS requirements are not supported", line_number
            )

        if parsed.marker is not None:
            raise RequirementsValidationError(
                "environment markers are not supported until target-aware dependency "
                "resolution is available",
                line_number,
            )

        pin_match = _SINGLE_PIN.fullmatch(requirement_text)
        if pin_match is None:
            raise RequirementsValidationError(
                "requirement must contain exactly one exact == version pin",
                line_number,
            )

        if len(parsed.specifier) != 1:
            raise RequirementsValidationError(
                "requirement must have exactly one == version pin", line_number
            )
        specifier = next(iter(parsed.specifier))
        if specifier.operator != "==" or "*" in specifier.version:
            raise RequirementsValidationError(
                "version ranges, wildcard pins, and non-== operators are not supported",
                line_number,
            )
        try:
            parsed_version = Version(pin_match.group(1))
            if parsed_version.local is not None:
                raise RequirementsValidationError(
                    "local version pins are not supported", line_number
                )
            version = _canonical_version(specifier.version)
        except InvalidVersion as exc:
            raise RequirementsValidationError("invalid exact version pin", line_number) from exc

        if not hashes:
            raise RequirementsValidationError(
                "at least one SHA-256 --hash is required", line_number
            )

        name = canonicalize_name(parsed.name, validate=True)
        if name in seen_names:
            raise RequirementsValidationError(
                f"duplicate package declaration for {name!r}", line_number
            )
        seen_names.add(name)

        extras = tuple(sorted({canonicalize_name(extra, validate=True) for extra in parsed.extras}))
        requirements.append(
            ValidatedRequirement(
                name=name,
                version=version,
                extras=extras,
                marker=None,
                hashes=tuple(sorted(set(hashes))),
            )
        )
        if len(requirements) > MAX_REQUIREMENT_LINES:
            raise RequirementsValidationError(
                f"manifest exceeds the {MAX_REQUIREMENT_LINES}-requirement limit",
                line_number,
            )

    ordered = tuple(sorted(requirements, key=lambda item: item.name))
    canonical_manifest = "\n".join(item.canonical_line() for item in ordered)
    if canonical_manifest:
        canonical_manifest += "\n"
    digest = hashlib.sha256(canonical_manifest.encode("utf-8")).hexdigest()
    return ValidatedRequirements(
        requirements=ordered,
        canonical_manifest=canonical_manifest,
        sha256_digest=digest,
    )


def validate_requirements_file(path):
    """Read and validate a regular requirements file without modifying it.

    POSIX uses a component-by-component descriptor walk with ``O_NOFOLLOW`` so
    neither parent components nor the final component can be replaced by a
    symlink during the walk. Windows uses reparse-point checks and compares the
    opened file identity to the pre-open metadata; Python's portable file APIs do
    not provide an equivalent race-free, handle-relative directory walk there.
    The Windows check therefore reduces, but cannot eliminate, a concurrent
    parent-directory replacement race. Callers should validate an immutable or
    otherwise controlled checkout snapshot.
    """
    requirements_path = Path(path)
    try:
        descriptor = _open_manifest_descriptor(requirements_path)
        with os.fdopen(descriptor, "rb") as stream:
            metadata = os.fstat(stream.fileno())
            if not stat.S_ISREG(metadata.st_mode):
                raise RequirementsValidationError(
                    "manifest path must be a regular file, not a symlink or special file"
                )
            raw = stream.read(MAX_MANIFEST_BYTES + 1)
        if len(raw) > MAX_MANIFEST_BYTES:
            raise RequirementsValidationError(
                f"manifest exceeds the {MAX_MANIFEST_BYTES}-byte limit"
            )
        text = raw.decode("utf-8")
    except RequirementsValidationError:
        raise
    except (OSError, UnicodeError) as exc:
        raise RequirementsValidationError(
            f"could not read UTF-8 manifest: {exc}"
        ) from exc
    return validate_requirements_text(text)


def _open_manifest_descriptor(path):
    """Open a manifest without following POSIX symlinks where supported."""
    if os.name == "posix":
        nofollow = getattr(os, "O_NOFOLLOW", None)
        directory_flag = getattr(os, "O_DIRECTORY", None)
        if (
            nofollow is None
            or directory_flag is None
            or os.open not in getattr(os, "supports_dir_fd", set())
        ):
            raise RequirementsValidationError(
                "safe descriptor-based manifest opening is unavailable on this platform"
            )
        absolute = path.absolute()
        parts = absolute.parts
        if len(parts) < 2:
            raise RequirementsValidationError("manifest path must name a file")
        current_fd = os.open(parts[0], os.O_RDONLY | directory_flag | nofollow)
        try:
            for component in parts[1:-1]:
                next_fd = os.open(
                    component,
                    os.O_RDONLY | directory_flag | nofollow,
                    dir_fd=current_fd,
                )
                os.close(current_fd)
                current_fd = next_fd
            return os.open(
                parts[-1],
                os.O_RDONLY | nofollow | getattr(os, "O_CLOEXEC", 0),
                dir_fd=current_fd,
            )
        finally:
            os.close(current_fd)

    if os.name == "nt":
        absolute = path.absolute()
        current = Path(absolute.anchor)
        for component in absolute.parts[1:-1]:
            current = current / component
            metadata = current.lstat()
            is_junction = getattr(current, "is_junction", lambda: False)()
            is_reparse = bool(
                getattr(metadata, "st_file_attributes", 0)
                & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
            )
            if (
                stat.S_ISLNK(metadata.st_mode)
                or is_junction
                or is_reparse
                or not stat.S_ISDIR(metadata.st_mode)
            ):
                raise RequirementsValidationError(
                    "manifest parent path must not contain symlinks or reparse points"
                )

        final_path = current / absolute.parts[-1]
        before = final_path.lstat()
        is_junction = getattr(final_path, "is_junction", lambda: False)()
        is_reparse = bool(
            getattr(before, "st_file_attributes", 0)
            & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
        )
        if (
            stat.S_ISLNK(before.st_mode)
            or is_junction
            or is_reparse
            or not stat.S_ISREG(before.st_mode)
        ):
            raise RequirementsValidationError(
                "manifest path must be a regular file, not a symlink or special file"
            )
        descriptor = os.open(
            final_path,
            os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOINHERIT", 0),
        )
        try:
            after = os.fstat(descriptor)
            if not stat.S_ISREG(after.st_mode) or (
                before.st_ino and after.st_ino and before.st_ino != after.st_ino
            ) or (
                before.st_dev and after.st_dev and before.st_dev != after.st_dev
            ):
                raise RequirementsValidationError(
                    "manifest changed or is not a regular file while opening"
                )
            return descriptor
        except Exception:
            os.close(descriptor)
            raise

    raise RequirementsValidationError(
        "safe manifest file opening is unsupported on this platform"
    )


def _strip_inline_comment(line):
    """Remove a pip-style whitespace-delimited comment outside quoted markers."""
    quote = None
    escaped = False
    for index, char in enumerate(line):
        if quote:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == quote:
                quote = None
            continue
        if char in {"'", '"'}:
            quote = char
        elif char == "#" and (index == 0 or line[index - 1].isspace()):
            return line[:index]
    return line


def _split_hash_options(line, line_number):
    """Separate PEP 508 text from pip hash options without splitting markers."""
    quote = None
    escaped = False
    for index, char in enumerate(line):
        if quote:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == quote:
                quote = None
            continue
        if char in {"'", '"'}:
            quote = char
        elif line.startswith("--", index) and (index == 0 or line[index - 1].isspace()):
            requirement = line[:index].strip()
            options = line[index:].strip()
            if not requirement:
                raise RequirementsValidationError("package declaration is empty", line_number)
            return requirement, options
    return line.strip(), ""


def _parse_hash_options(option_text, line_number):
    if not option_text:
        return ()
    try:
        options = shlex.split(option_text, posix=True)
    except ValueError as exc:
        raise RequirementsValidationError("malformed pip option syntax", line_number) from exc

    hashes = []
    index = 0
    while index < len(options):
        option = options[index]
        if option == "--hash":
            index += 1
            if index >= len(options):
                raise RequirementsValidationError("--hash is missing its digest", line_number)
            value = options[index]
        elif option.startswith("--hash="):
            value = option[len("--hash="):]
        else:
            raise RequirementsValidationError(
                f"unsupported pip option {option!r}; only SHA-256 --hash is allowed",
                line_number,
            )

        algorithm, separator, digest = value.partition(":")
        if algorithm.casefold() != "sha256" or not separator or not _SHA256_HEX.fullmatch(digest):
            raise RequirementsValidationError(
                "hash must be sha256 followed by exactly 64 hexadecimal characters",
                line_number,
            )
        hashes.append(digest.lower())
        index += 1
    return tuple(hashes)


def _canonical_version(raw_version):
    """Normalize equivalent PEP 440 release padding and version spelling."""
    version = Version(raw_version)
    release = list(version.release)
    while len(release) > 1 and release[-1] == 0:
        release.pop()
    canonical = ".".join(str(part) for part in release)
    if version.epoch:
        canonical = f"{version.epoch}!{canonical}"
    if version.pre:
        canonical += f"{version.pre[0]}{version.pre[1]}"
    if version.post is not None:
        canonical += f".post{version.post}"
    if version.dev is not None:
        canonical += f".dev{version.dev}"
    if version.local is not None:
        canonical += f"+{version.local}"
    return canonical
