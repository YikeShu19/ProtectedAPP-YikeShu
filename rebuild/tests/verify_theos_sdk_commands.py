#!/usr/bin/env python3
"""Fail-closed checks for Theos compiler and linker SDK selection."""
from __future__ import annotations

import argparse
import json
import re
import shlex
from pathlib import Path


class VerificationError(ValueError):
    """The build record is ambiguous or does not match the selected SDK."""


def _command_tokens(entry: dict) -> list[str]:
    arguments = entry.get("arguments")
    if arguments is not None:
        if (not isinstance(arguments, list) or not arguments
                or any(not isinstance(item, str) or not item for item in arguments)):
            raise VerificationError("compile command arguments must be a non-empty string array")
        return arguments

    for field in ("directory", "file"):
        value = entry.get(field)
        if not isinstance(value, str) or not value:
            raise VerificationError(f"compile command is missing its {field} path")
        if any(char.isspace() for char in value):
            raise VerificationError(
                f"Theos command metadata {field} contains whitespace; "
                "the flattened command cannot be correlated safely"
            )

    command = entry.get("command")
    if not isinstance(command, str) or not command.strip():
        raise VerificationError("compile command has neither usable arguments nor command")

    # Theos gen-commands.pl serializes argv with join(" ", @ARGV), not with
    # shell escaping. Quotes used by the invoking shell have already been
    # removed, so a single argv element containing whitespace is flattened
    # into indistinguishable tokens. The exact -isysroot operand comparison
    # below makes a split SDK path fail closed; path metadata is checked above.
    quote = None
    escaped = False
    for char in command:
        if escaped:
            if char.isspace():
                raise VerificationError("Theos command string contains escaped whitespace")
            escaped = False
            continue
        if char == "\\":
            escaped = True
            continue
        if quote:
            if char == quote:
                quote = None
            elif char.isspace():
                raise VerificationError("Theos command string contains quoted whitespace")
        elif char in ("'", '"'):
            quote = char
    if quote or escaped:
        raise VerificationError("Theos command string has an unterminated quote or escape")
    return command.split()


def _isysroot(tokens: list[str], expected: str, context: str) -> str:
    if not isinstance(expected, str) or not expected or any(c in expected for c in "\r\n"):
        raise VerificationError(f"{context}: expected SDK root is empty or invalid")
    if any(token.startswith("-isysroot") and token != "-isysroot" for token in tokens):
        raise VerificationError(f"{context}: joined -isysroot form is unsupported")
    positions = [i for i, token in enumerate(tokens) if token == "-isysroot"]
    if len(positions) != 1:
        raise VerificationError(
            f"{context}: expected exactly one -isysroot option, found {len(positions)}"
        )
    index = positions[0]
    if index + 1 >= len(tokens) or not tokens[index + 1] or tokens[index + 1].startswith("-"):
        raise VerificationError(f"{context}: -isysroot has no valid operand")
    actual = tokens[index + 1]
    if actual != expected:
        raise VerificationError(
            f"{context}: SDK mismatch; expected {expected!r}, found {actual!r}"
        )
    return actual


def _compile_input(tokens: list[str], context: str) -> str:
    """Return the source operand immediately preceding Theos' -o output."""
    output_positions = [i for i, token in enumerate(tokens) if token == "-o"]
    if (len(output_positions) != 1 or output_positions[0] == 0
            or output_positions[0] + 1 >= len(tokens)
            or not tokens[output_positions[0] + 1]
            or tokens[output_positions[0] + 1].startswith("-")
            or not tokens[output_positions[0] - 1]
            or tokens[output_positions[0] - 1].startswith("-")):
        raise VerificationError(
            f"{context}: compile command must have exactly one -o output operand"
        )
    return tokens[output_positions[0] - 1]


def verify_compile_database(
    entries, expected_isysroot: str, expected_files: list[str] | None = None,
    expected_arch: str | None = None,
    expected_directory: str | None = None,
) -> int:
    if not isinstance(entries, list) or not entries:
        raise VerificationError("compile_commands.json is empty or is not an array")
    expected = None
    if expected_files is not None:
        if expected_arch not in ("arm64", "arm64e"):
            raise VerificationError("expected architecture must be arm64 or arm64e")
        if (not isinstance(expected_directory, str) or not expected_directory
                or not Path(expected_directory).is_absolute()):
            raise VerificationError(
                "expected project directory must be an absolute path"
            )
        if (not expected_files
                or any(not isinstance(item, str) or not item or Path(item).is_absolute()
                       or Path(item).as_posix() != item or ".." in Path(item).parts
                       for item in expected_files)
                or len(set(expected_files)) != len(expected_files)):
            raise VerificationError("expected source files must be unique relative paths")
        expected = set(expected_files)

    observed = []
    for index, entry in enumerate(entries):
        if not isinstance(entry, dict):
            raise VerificationError(f"compile command {index} is not an object")
        if expected is not None and not isinstance(entry.get("arguments"), list):
            raise VerificationError(
                f"compile command {index}: exact arguments array is required "
                "to verify source metadata correlation"
            )
        tokens = _command_tokens(entry)
        if tokens.count("-c") != 1:
            raise VerificationError(
                f"compile command {index}: expected exactly one -c option"
            )
        _isysroot(tokens, expected_isysroot, f"compile command {index}")
        if expected is not None:
            source = entry.get("file")
            if not isinstance(source, str) or not source:
                raise VerificationError(
                    f"compile command {index} is missing its source file metadata"
                )
            if source not in expected:
                raise VerificationError(
                    f"compile command {index} references unexpected source path {source!r}"
                )
            if source in observed:
                raise VerificationError(
                    f"compile database contains duplicate source path {source!r}"
                )
            actual_input = Path(_compile_input(tokens, f"compile command {index}"))
            directory = entry.get("directory")
            if not isinstance(directory, str) or not directory or not Path(directory).is_absolute():
                raise VerificationError(
                    f"compile command {index}: source correlation requires an absolute directory"
                )
            compile_directory = Path(directory)
            if compile_directory != Path(expected_directory):
                raise VerificationError(
                    f"compile command {index}: directory {str(compile_directory)!r} "
                    f"does not match expected project directory {expected_directory!r}"
                )
            resolved_input = (
                actual_input if actual_input.is_absolute()
                else compile_directory / actual_input
            )
            if source.endswith(".xm"):
                expected_input = (
                    compile_directory / ".theos" / "obj" / expected_arch
                    / f"{source}.mm"
                )
                if resolved_input != expected_input:
                    raise VerificationError(
                        f"compile command {index}: Logos input for {source!r} "
                        f"must resolve to {str(expected_input)!r}, "
                        f"found {str(resolved_input)!r}"
                    )
            else:
                expected_input = compile_directory / source
                if resolved_input != expected_input:
                    raise VerificationError(
                        f"compile command {index}: compiler input {str(resolved_input)!r} "
                        f"does not match source metadata path {str(expected_input)!r}"
                    )
            observed.append(source)

    if expected is not None:
        missing = sorted(expected - set(observed))
        if missing:
            raise VerificationError(
                f"compile database is missing expected sources: {', '.join(missing)}"
            )
    return len(entries)


def _link_command_from_line(line: str) -> list[str]:
    marker = line.rfind("; (")
    if marker < 0:
        raise VerificationError("ProtectedApp link log line has no command boundary")
    command_text = line[marker + 3:].rstrip()
    if not command_text.endswith(")"):
        raise VerificationError("ProtectedApp link command has no closing wrapper")
    command_text = command_text[:-1]
    try:
        tokens = shlex.split(command_text, posix=True)
    except ValueError as exc:
        raise VerificationError(f"cannot tokenize ProtectedApp link command: {exc}") from exc
    if not tokens:
        raise VerificationError("ProtectedApp link command is empty")
    return tokens


def verify_link_log(log_text: str, expected_sysroot: str) -> str:
    if not isinstance(log_text, str) or not log_text:
        raise VerificationError("linker log is empty")
    candidates = [
        line for line in log_text.splitlines()
        if "Linking library ProtectedApp (" in line and "; (" in line
    ]
    if len(candidates) != 1:
        raise VerificationError(
            "expected exactly one command-bearing ProtectedApp link line, "
            f"found {len(candidates)}"
        )
    arch_match = re.search(r"Linking library ProtectedApp \(([^)]+)\)", candidates[0])
    if not arch_match:
        raise VerificationError("ProtectedApp link line does not identify its architecture")
    arch = arch_match.group(1)
    if arch not in ("arm64", "arm64e"):
        raise VerificationError(f"unsupported ProtectedApp link architecture: {arch!r}")
    tokens = _link_command_from_line(candidates[0])
    if "-c" in tokens:
        raise VerificationError("identified ProtectedApp command is a compile, not a link")
    output_positions = [i for i, token in enumerate(tokens) if token == "-o"]
    if len(output_positions) != 1 or output_positions[0] + 1 >= len(tokens):
        raise VerificationError("ProtectedApp link command must have exactly one -o operand")
    output_path = tokens[output_positions[0] + 1]
    expected_output_suffix = f"/.theos/obj/{arch}/ProtectedApp.dylib"
    if not output_path.endswith(expected_output_suffix):
        raise VerificationError(
            f"link command output does not match {arch}: {output_path!r}"
        )
    return _isysroot(tokens, expected_sysroot, "ProtectedApp linker command")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compile-commands", type=Path, required=True)
    parser.add_argument("--compile-isysroot", required=True)
    parser.add_argument("--arch", choices=("arm64", "arm64e"))
    parser.add_argument("--project-dir")
    parser.add_argument(
        "--expected-file", action="append", default=[],
        help="exact source path that must appear exactly once in compile_commands.json",
    )
    parser.add_argument("--link-log", type=Path, required=True)
    parser.add_argument("--link-sysroot", required=True)
    args = parser.parse_args(argv)
    try:
        entries = json.loads(args.compile_commands.read_text(encoding="utf-8"))
        count = verify_compile_database(
            entries, args.compile_isysroot, args.expected_file or None,
            args.arch, args.project_dir,
        )
        link_root = verify_link_log(
            args.link_log.read_text(encoding="utf-8"), args.link_sysroot
        )
    except (OSError, json.JSONDecodeError, VerificationError) as exc:
        parser.exit(2, f"ERROR: {exc}\n")
    print(f"PASS: verified -isysroot on all {count} Theos compile commands")
    print(f"PASS: verified ProtectedApp linker SYSROOT: {link_root}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
