"""Validated resource and snapshot limits for isolated Python execution."""

from dataclasses import dataclass
import math
import os
import re


DEFAULT_EXECUTION_IMAGE = "autonomous-ci-healing-python:3.12.16"
_MEMORY_VALUE = re.compile(r"^[1-9][0-9]*(?:b|k|m|g|kb|mb|gb)?$", re.IGNORECASE)


class DockerExecutionConfigurationError(ValueError):
    """Raised when Docker execution settings are invalid."""


@dataclass(frozen=True)
class DockerExecutionConfig:
    """Resource settings for one isolated Python-file execution."""

    image: str = DEFAULT_EXECUTION_IMAGE
    docker_binary: str = "docker"
    cpus: float = 1.0
    memory_limit: str = "512m"
    memory_swap_limit: str = "512m"
    pids_limit: int = 64
    execution_timeout_seconds: float = 10.0
    docker_command_timeout_seconds: float = 45.0
    max_output_bytes: int = 1024 * 1024
    max_file_count: int = 5000
    max_file_size_bytes: int = 10 * 1024 * 1024
    max_snapshot_size_bytes: int = 100 * 1024 * 1024
    workspace_tmpfs_size_bytes: int = 128 * 1024 * 1024
    temporary_tmpfs_size_bytes: int = 16 * 1024 * 1024

    def __post_init__(self):
        if not self.image or self.image.startswith("-") or "\x00" in self.image:
            raise DockerExecutionConfigurationError("Docker image name is invalid.")
        if not self.docker_binary or "\x00" in self.docker_binary:
            raise DockerExecutionConfigurationError("Docker executable is invalid.")
        if not math.isfinite(self.cpus) or self.cpus <= 0:
            raise DockerExecutionConfigurationError("CPU limit must be a positive number.")
        if not _MEMORY_VALUE.fullmatch(self.memory_limit):
            raise DockerExecutionConfigurationError("Docker memory limit is invalid.")
        if not _MEMORY_VALUE.fullmatch(self.memory_swap_limit):
            raise DockerExecutionConfigurationError("Docker memory swap limit is invalid.")

        positive_values = {
            "pids_limit": self.pids_limit,
            "max_output_bytes": self.max_output_bytes,
            "max_file_count": self.max_file_count,
            "max_file_size_bytes": self.max_file_size_bytes,
            "max_snapshot_size_bytes": self.max_snapshot_size_bytes,
            "workspace_tmpfs_size_bytes": self.workspace_tmpfs_size_bytes,
            "temporary_tmpfs_size_bytes": self.temporary_tmpfs_size_bytes,
        }
        for name, value in positive_values.items():
            if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
                raise DockerExecutionConfigurationError(f"{name} must be a positive integer.")
        if self.max_output_bytes < 64:
            raise DockerExecutionConfigurationError(
                "Maximum output capture size must be at least 64 bytes."
            )

        timeouts = {
            "execution_timeout_seconds": self.execution_timeout_seconds,
            "docker_command_timeout_seconds": self.docker_command_timeout_seconds,
        }
        for name, value in timeouts.items():
            if not math.isfinite(value) or value <= 0:
                raise DockerExecutionConfigurationError(f"{name} must be positive and finite.")

        if self.max_file_size_bytes > self.max_snapshot_size_bytes:
            raise DockerExecutionConfigurationError(
                "Maximum file size cannot exceed maximum snapshot size."
            )
        if self.workspace_tmpfs_size_bytes < self.max_snapshot_size_bytes:
            raise DockerExecutionConfigurationError(
                "Workspace tmpfs must fit the maximum snapshot size."
            )

    @classmethod
    def from_env(cls, environ=None):
        """Load optional Docker settings without passing the host environment onward."""
        values = os.environ if environ is None else environ

        def number(name, default, cast):
            raw = values.get(name)
            if raw is None:
                return default
            try:
                return cast(raw)
            except (TypeError, ValueError) as exc:
                raise DockerExecutionConfigurationError(
                    f"{name} must be a valid {cast.__name__}."
                ) from exc

        return cls(
            image=values.get("DOCKER_EXECUTION_IMAGE", DEFAULT_EXECUTION_IMAGE),
            docker_binary=values.get("DOCKER_EXECUTION_BINARY", "docker"),
            cpus=number("DOCKER_EXECUTION_CPUS", 1.0, float),
            memory_limit=values.get("DOCKER_EXECUTION_MEMORY", "512m"),
            memory_swap_limit=values.get("DOCKER_EXECUTION_MEMORY_SWAP", "512m"),
            pids_limit=number("DOCKER_EXECUTION_PIDS", 64, int),
            execution_timeout_seconds=number(
                "DOCKER_EXECUTION_TIMEOUT_SECONDS", 10.0, float
            ),
            docker_command_timeout_seconds=number(
                "DOCKER_EXECUTION_COMMAND_TIMEOUT_SECONDS", 45.0, float
            ),
            max_output_bytes=number(
                "DOCKER_EXECUTION_MAX_OUTPUT_BYTES", 1024 * 1024, int
            ),
            max_file_count=number("DOCKER_EXECUTION_MAX_FILES", 5000, int),
            max_file_size_bytes=number(
                "DOCKER_EXECUTION_MAX_FILE_BYTES", 10 * 1024 * 1024, int
            ),
            max_snapshot_size_bytes=number(
                "DOCKER_EXECUTION_MAX_SNAPSHOT_BYTES", 100 * 1024 * 1024, int
            ),
            workspace_tmpfs_size_bytes=number(
                "DOCKER_EXECUTION_WORKSPACE_TMPFS_BYTES", 128 * 1024 * 1024, int
            ),
            temporary_tmpfs_size_bytes=number(
                "DOCKER_EXECUTION_TMPFS_BYTES", 16 * 1024 * 1024, int
            ),
        )
