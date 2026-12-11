#!/usr/bin/env python3
"""Fail-closed parsing and cross-checking of the Theos source-file list."""
from __future__ import annotations

import argparse
import re
from pathlib import Path


class SourceListError(ValueError):
    """The Makefile source list is ambiguous or unsupported."""


_NAME = "ProtectedApp_FILES"
_ASSIGNMENT = re.compile(r"^[ \t]*ProtectedApp_FILES[ \t]*=[ \t]*(.*?)[ \t]*$")
_ASSIGNMENT_LIKE = re.compile(
    r"(?<![A-Za-z0-9_])ProtectedApp_FILES[ \t]*(?::=|\+=|\?=|!=|=)"
)
_MAKE_CONTROL = re.compile(
    r"^[ \t]*(?:(?:(?:override|export)[ \t]+)?(?:define|undefine|endef)|"
    r"ifeq|ifneq|ifdef|ifndef|else|endif)\b"
)
_MAKE_EVAL = re.compile(r"\$\([ \t]*eval\b|\$\{[ \t]*eval\b")
_SOURCE = re.compile(r"^[A-Za-z0-9_./-]+\.(?:m|xm)$")


def _validate_sources(value: str, context: str) -> list[str]:
    if not value or any(char in value for char in ("$", "#", "\\", "\r", "\n")):
        raise SourceListError(f"{context}: empty or unsupported source-list syntax")
    sources = value.split()
    if not sources:
        raise SourceListError(f"{context}: source list is empty")
    if len(set(sources)) != len(sources):
        raise SourceListError(f"{context}: duplicate source file")
    for source in sources:
        path = Path(source)
        if (
            not _SOURCE.fullmatch(source)
            or path.is_absolute()
            or path.as_posix() != source
            or any(part in ("", ".", "..") for part in path.parts)
            or path.suffix not in (".m", ".xm")
        ):
            raise SourceListError(
                f"{context}: unsupported or unsafe source path {source!r}; "
                "only relative .m and .xm files are supported"
            )
    return sources


def parse_static_makefile(makefile_text: str) -> list[str]:
    """Accept one plain literal assignment and reject ambiguous Make syntax."""
    if not isinstance(makefile_text, str) or not makefile_text:
        raise SourceListError("Makefile is empty or not text")
    assignments = []
    for line_number, line in enumerate(makefile_text.splitlines(), 1):
        stripped = line.lstrip()
        if stripped.startswith("#"):
            continue
        if _MAKE_CONTROL.match(line):
            raise SourceListError(
                f"Makefile line {line_number}: conditional and multi-line "
                "variable directives are unsupported"
            )
        if _MAKE_EVAL.search(line):
            raise SourceListError(
                f"Makefile line {line_number}: GNU Make eval is unsupported"
            )
        if line.rstrip().endswith("\\"):
            raise SourceListError(
                f"Makefile line {line_number}: line continuations are unsupported"
            )
        if not _ASSIGNMENT_LIKE.search(line):
            continue
        match = _ASSIGNMENT.fullmatch(line)
        if match is None:
            raise SourceListError(
                f"Makefile line {line_number}: only one plain '{_NAME} = ...' "
                "assignment is supported"
            )
        assignments.append((line_number, match.group(1)))
    if len(assignments) != 1:
        raise SourceListError(
            f"Makefile must contain exactly one {_NAME} assignment; "
            f"found {len(assignments)}"
        )
    line_number, value = assignments[0]
    return _validate_sources(value, f"Makefile line {line_number}")


def parse_make_output(output: str) -> list[str]:
    """Parse the single-line value emitted by GNU Make after variable expansion."""
    if not isinstance(output, str):
        raise SourceListError("Theos Make output is not text")
    lines = output.splitlines()
    if len(lines) != 1 or not lines[0].strip():
        raise SourceListError(
            "Theos Make must emit exactly one non-empty source-list line"
        )
    return _validate_sources(lines[0].strip(), "Theos-expanded source list")


def verify_makefile_sources(makefile_text: str, actual_output: str) -> list[str]:
    static_sources = parse_static_makefile(makefile_text)
    actual_sources = parse_make_output(actual_output)
    if actual_sources != static_sources:
        raise SourceListError(
            "Theos-expanded source set does not exactly match the "
            f"static Makefile list: static={static_sources!r}, "
            f"expanded={actual_sources!r}"
        )
    return static_sources


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--makefile", type=Path, required=True)
    parser.add_argument("--actual-output", required=True)
    args = parser.parse_args(argv)
    try:
        sources = verify_makefile_sources(
            args.makefile.read_text(encoding="utf-8"), args.actual_output
        )
    except (OSError, SourceListError) as exc:
        parser.exit(2, f"ERROR: {exc}\n")
    for source in sources:
        print(source)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
