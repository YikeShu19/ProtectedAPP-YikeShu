#!/usr/bin/env python3
"""Source-level checks for the native ProtectedApp rebuild.

These checks catch selected regressions. They do not replace an iOS SDK build
or runtime testing on real devices and supported injection loaders.
"""
from pathlib import Path
import re

from verify_makefile_sources import parse_static_makefile


def code_only(source: str) -> str:
    """Mask comments and literals while preserving original offsets and lines."""
    output = []
    state = "code"
    literal_escape = False
    index = 0
    while index < len(source):
        char = source[index]
        next_char = source[index + 1] if index + 1 < len(source) else ""

        if state == "code":
            if char == "/":
                delimiter_index = index + 1
                while delimiter_index < len(source):
                    if source[delimiter_index] == "\\" and delimiter_index + 1 < len(source) and source[delimiter_index + 1] in ("\n", "\r"):
                        if source[delimiter_index + 1] == "\r" and delimiter_index + 2 < len(source) and source[delimiter_index + 2] == "\n":
                            delimiter_index += 3
                        else:
                            delimiter_index += 2
                        continue
                    break
                if delimiter_index < len(source) and source[delimiter_index] in ("/", "*"):
                    output.extend(
                        source[position] if source[position] in ("\n", "\r") else " "
                        for position in range(index, delimiter_index + 1)
                    )
                    index = delimiter_index + 1
                    state = "line_comment" if source[delimiter_index] == "/" else "block_comment"
                    continue
            if char == '"':
                output.append(" ")
                state = "string"
                literal_escape = False
            elif char == "'":
                output.append(" ")
                state = "character"
                literal_escape = False
            else:
                output.append(char)

        elif state == "line_comment":
            # Translation phase 2 removes backslash-newline before comments
            # are recognized, so a // comment continues onto the next line.
            if char == "\\" and next_char in ("\n", "\r"):
                output.append(" ")
                if next_char == "\r" and index + 2 < len(source) and source[index + 2] == "\n":
                    output.extend(("\r", "\n"))
                    index += 3
                else:
                    output.append(next_char)
                    index += 2
                continue
            if char in ("\n", "\r"):
                output.append(char)
                state = "code"
            else:
                output.append(" ")

        elif state == "block_comment":
            if char == "*":
                delimiter_index = index + 1
                while delimiter_index < len(source):
                    if source[delimiter_index] == "\\" and delimiter_index + 1 < len(source) and source[delimiter_index + 1] in ("\n", "\r"):
                        if source[delimiter_index + 1] == "\r" and delimiter_index + 2 < len(source) and source[delimiter_index + 2] == "\n":
                            delimiter_index += 3
                        else:
                            delimiter_index += 2
                        continue
                    break
                if delimiter_index < len(source) and source[delimiter_index] == "/":
                    output.extend(
                        source[position] if source[position] in ("\n", "\r") else " "
                        for position in range(index, delimiter_index + 1)
                    )
                    index = delimiter_index + 1
                    state = "code"
                    continue
            output.append(char if char in ("\n", "\r") else " ")

        else:
            quote = '"' if state == "string" else "'"
            if literal_escape:
                output.append(char if char in ("\n", "\r") else " ")
                literal_escape = False
            elif char == "\\":
                # Phase 2 line splicing precedes literal escape processing.
                # Count the whole backslash run so an even run before a
                # newline cannot incorrectly make the next quote close.
                run_end = index
                while run_end < len(source) and source[run_end] == "\\":
                    run_end += 1
                run_length = run_end - index
                output.extend(" " for _ in range(run_length))
                if run_end < len(source) and source[run_end] in ("\n", "\r"):
                    if source[run_end] == "\r" and run_end + 1 < len(source) and source[run_end + 1] == "\n":
                        output.extend(("\r", "\n"))
                        newline_length = 2
                    else:
                        output.append(source[run_end])
                        newline_length = 1
                    literal_escape = (run_length - 1) % 2 == 1
                    index = run_end + newline_length
                    continue
                literal_escape = run_length % 2 == 1
                index = run_end
                continue
            elif char == quote:
                output.append(" ")
                state = "code"
                literal_escape = False
            else:
                output.append(char if char in ("\n", "\r") else " ")

        index += 1

    if state in ("block_comment", "string", "character"):
        raise ValueError(f"unterminated Objective-C {state.replace('_', ' ')}")
    return "".join(output)

def _logical_code_only(source: str) -> tuple[str, list[int]]:
    """Remove C line splices from masked code and retain original source offsets."""
    masked = code_only(source)
    logical = []
    original_offsets = []
    index = 0
    while index < len(masked):
        if masked[index] == "\\" and index + 1 < len(masked) and masked[index + 1] in ("\n", "\r"):
            if masked[index + 1] == "\r" and index + 2 < len(masked) and masked[index + 2] == "\n":
                index += 3
            else:
                index += 2
            continue
        logical.append(masked[index])
        original_offsets.append(index)
        index += 1
    return "".join(logical), original_offsets


def unsupported_preprocessor_directives(source: str) -> list[str]:
    """Return active macro/conditional directives this lexical parser cannot expand."""
    masked = code_only(source)
    return re.findall(
        r"(?m)^[ \t]*#[ \t]*(?:if|ifdef|ifndef|elif|else|endif|define|undef)\b[^\r\n]*",
        masked,
    )


def _objc_tokens(value: str) -> list[str]:
    """Tokenize method syntax so comments and whitespace do not affect matching."""
    return re.findall(r"[A-Za-z_]\w*|[0-9]+|[^\w\s]", value)


_METHOD_ATTRIBUTE_CALLS = {
    "API_AVAILABLE",
    "API_DEPRECATED",
    "API_UNAVAILABLE",
    "NS_AVAILABLE",
    "NS_DEPRECATED",
    "NS_EXTENSION_UNAVAILABLE",
    "NS_SWIFT_NAME",
    "CF_SWIFT_NAME",
    "objc_method_family",
    "__attribute__",
}
_METHOD_ATTRIBUTE_SUFFIXES = {
    "NS_UNAVAILABLE",
    "NS_REFINED_FOR_SWIFT",
    "NS_DESIGNATED_INITIALIZER",
    "NS_REQUIRES_SUPER",
}


def _canonical_method_signature(value: str) -> str:
    """Drop trailing declaration attributes that do not alter the selector ABI."""
    tokens = _objc_tokens(value)
    if not tokens or tokens[0] not in ("-", "+"):
        return " ".join(tokens)

    # Locate the end of the return type so an identifier that happens to
    # equal an attribute macro can still be a legitimate first selector.
    depth = 0
    return_type_end = None
    for index in range(1, len(tokens)):
        if tokens[index] == "(":
            depth += 1
        elif tokens[index] == ")":
            depth -= 1
            if depth == 0:
                return_type_end = index + 1
                break
    if return_type_end is None:
        return " ".join(tokens)

    selector_start = return_type_end
    while tokens:
        if (tokens[-1] in _METHOD_ATTRIBUTE_SUFFIXES and
                len(tokens) - 1 > selector_start):
            tokens.pop()
            continue
        if tokens[-1] == ")":
            depth = 0
            opening = None
            for index in range(len(tokens) - 1, selector_start - 1, -1):
                if tokens[index] == ")":
                    depth += 1
                elif tokens[index] == "(":
                    depth -= 1
                    if depth == 0:
                        opening = index
                        break
            if (opening is not None and opening > selector_start and
                    tokens[opening - 1] in _METHOD_ATTRIBUTE_CALLS):
                del tokens[opening - 1:]
                continue
        break
    return " ".join(tokens)


def method_signatures(source: str) -> list[str]:
    """Collect canonical methods, excluding optional protocol requirements."""
    masked, _ = _logical_code_only(source)
    signatures = []
    brace_depth = 0
    in_protocol = False
    optional_protocol_section = False
    index = 0

    while index < len(masked):
        at_line_start = index == 0 or masked[index - 1] in "\n\r"
        if at_line_start and brace_depth == 0:
            line_end_match = re.search(r"[\r\n]", masked[index:])
            line_end = (
                index + line_end_match.start() if line_end_match else len(masked)
            )
            cursor = index
            while cursor < line_end and masked[cursor] in " \t":
                cursor += 1

            # Objective-C directives are tokens separated by whitespace; they
            # need not occupy a whole physical line. Comments have already
            # been masked while preserving line breaks and source positions.
            while cursor < len(masked):
                directive = re.match(r"@(optional|required|end)\b", masked[cursor:])
                if directive:
                    kind = directive.group(1)
                    cursor += directive.end()
                    if kind == "optional" and in_protocol:
                        optional_protocol_section = True
                    elif kind == "required" and in_protocol:
                        optional_protocol_section = False
                    elif kind == "end" and in_protocol:
                        in_protocol = False
                        optional_protocol_section = False
                    while cursor < len(masked) and masked[cursor] in " \t":
                        cursor += 1
                    continue

                protocol = re.match(
                    r"@protocol[ \t]+([A-Za-z_]\w*)\b", masked[cursor:]
                )
                if protocol:
                    cursor += protocol.end()
                    while cursor < len(masked) and masked[cursor].isspace():
                        cursor += 1
                    has_inheritance = (
                        cursor < len(masked) and masked[cursor] == "<"
                    )
                    forward_list = None
                    if has_inheritance:
                        close = masked.find(">", cursor + 1)
                        if close < 0:
                            raise AssertionError(
                                "unterminated Objective-C protocol inheritance list"
                            )
                        cursor = close + 1
                    else:
                        # Forward declarations may list multiple protocols:
                        # @protocol First, Second, Third;
                        forward_list = re.match(
                            r"(?:[ \t\r\n]*,[ \t\r\n]*[A-Za-z_]\w*)*"
                            r"[ \t\r\n]*;",
                            masked[cursor:],
                        )
                        if forward_list:
                            cursor += forward_list.end()
                    while cursor < len(masked) and masked[cursor].isspace():
                        cursor += 1
                    if cursor < len(masked) and masked[cursor] == ";":
                        cursor += 1  # A forward declaration does not open a protocol.
                    elif not has_inheritance and forward_list:
                        pass  # The semicolon was consumed with the forward list.
                    else:
                        in_protocol = True
                        optional_protocol_section = False
                    while cursor < len(masked) and masked[cursor] in " \t":
                        cursor += 1
                    continue
                break

            match = re.match(r"[ \t]*([+-])(?=[ \t\r\n]*\()", masked[cursor:])
            if match:
                start = cursor + match.start(1)
                scan = cursor + match.end()
                paren_depth = 0
                while scan < len(masked):
                    char = masked[scan]
                    if char == "(":
                        paren_depth += 1
                    elif char == ")":
                        paren_depth -= 1
                        if paren_depth < 0:
                            raise AssertionError(
                                "unbalanced parentheses in Objective-C method signature"
                            )
                    elif paren_depth == 0 and char in ";{":
                        if not (in_protocol and optional_protocol_section):
                            signatures.append(
                                _canonical_method_signature(masked[start:scan])
                            )
                        if char == "{":
                            brace_depth = 1
                        index = scan + 1
                        break
                    scan += 1
                else:
                    if paren_depth != 0:
                        raise AssertionError(
                            "unterminated parentheses in Objective-C method signature"
                        )
                    raise AssertionError(
                        "Objective-C method signature has no ';' or '{' terminator"
                    )
                continue

        char = masked[index]
        if char == "{":
            brace_depth += 1
        elif char == "}":
            brace_depth = max(0, brace_depth - 1)
        index += 1
    if in_protocol:
        raise AssertionError("unterminated Objective-C @protocol declaration")
    return signatures

# This file uses assert statements as its check mechanism. Python -O or
# PYTHONOPTIMIZE would remove every assertion and could print a false PASS.
if not __debug__:
    raise SystemExit(
        "verify_source.py must run without Python optimization (-O); "
        "assert-based checks would otherwise be disabled."
    )

ROOT = Path(__file__).resolve().parents[1]
header = (ROOT / "ProtectedAppCore.h").read_text(encoding="utf-8")
makefile = (ROOT / "Makefile").read_text(encoding="utf-8")
_makefile_source_files = parse_static_makefile(makefile)
_required_implementation_sources = {
    "Tweak.xm", "ProtectedAppCore.m", "ProtectedAppLockViewController.m"
}
assert _required_implementation_sources.issubset(_makefile_source_files), (
    "the Makefile must retain all currently required implementation sources"
)
_source_root = ROOT.resolve()
_source_contents = {}
for _source_name in _makefile_source_files:
    _source_path = (ROOT / _source_name).resolve()
    try:
        _source_path.relative_to(_source_root)
    except ValueError as exc:
        raise AssertionError(
            f"Makefile source escapes the rebuild directory: {_source_name}"
        ) from exc
    assert _source_path.is_file(), f"Makefile source file is missing: {_source_name}"
    _source_contents[_source_name] = _source_path.read_text(encoding="utf-8")
core = _source_contents["ProtectedAppCore.m"]
ui = _source_contents["ProtectedAppLockViewController.m"]
entry = _source_contents["Tweak.xm"]
workflow = (ROOT.parent / ".github" / "workflows" / "rebuild.yml").read_text(encoding="utf-8")
sdk_verifier = (ROOT / "tests" / "verify_theos_sdk_commands.py").read_text(encoding="utf-8")
sdk_tests = (ROOT / "tests" / "test_verify_theos_sdk_commands.py").read_text(encoding="utf-8")
macho_tests = (ROOT / "tests" / "test_inspect_macho_signature.py").read_text(encoding="utf-8")
def _assert_test_function(source: str, function_name: str, suite_name: str) -> None:
    """Require a real unittest method definition, not a matching comment/string."""
    pattern = rf"(?m)^[ \t]+def {re.escape(function_name)}\("
    assert re.search(pattern, source), (
        f"{suite_name} test function is missing: {function_name}"
    )


assert "def verify_compile_database" in sdk_verifier
assert "def _compile_input" in sdk_verifier
assert "expected_arch" in sdk_verifier
assert "compile_directory / \".theos\" / \"obj\" / expected_arch" in sdk_verifier
assert "does not match expected project directory" in sdk_verifier
assert "if arguments is not None:" in sdk_verifier
assert "def verify_link_log" in sdk_verifier
assert "gen-commands.pl" in sdk_verifier
assert 'Linking library ProtectedApp (' in sdk_verifier
assert 'and "; (" in line' in sdk_verifier
assert 're.search(r"Linking library ProtectedApp \\(([^)]+)\\)"' in sdk_verifier
assert 'expected_output_suffix = f"/.theos/obj/{arch}/ProtectedApp.dylib"' in sdk_verifier
_assert_test_function(sdk_tests, "test_theos_flattened_space_sysroot_fails_closed", "SDK")
_assert_test_function(sdk_tests, "test_arm64e_link_output", "SDK")
_assert_test_function(sdk_tests, "test_status_line_is_not_mistaken_for_a_command", "SDK")
_assert_test_function(sdk_tests, "test_wrong_architecture_output_is_rejected", "SDK")
_assert_test_function(macho_tests, "test_duplicate_superblob_slot", "Mach-O")
_assert_test_function(macho_tests, "test_special_slot_hashes_cannot_overlap_strings", "Mach-O")
_assert_test_function(macho_tests, "test_team_identifier_cannot_overlap_identifier", "Mach-O")
_assert_test_function(macho_tests, "test_fat_with_zero_architectures_is_rejected", "Mach-O")
_assert_test_function(macho_tests, "test_fat_slice_alignment_is_enforced", "Mach-O")
_assert_test_function(macho_tests, "test_fat_architecture_metadata_matches_thin_header", "Mach-O")
_assert_test_function(macho_tests, "test_linkedit_vmsize_cannot_be_smaller_than_filesize", "Mach-O")
_assert_test_function(macho_tests, "test_fat64_slice", "Mach-O")
_assert_test_function(macho_tests, "test_fat64_nonzero_reserved_field_is_rejected", "Mach-O")
_assert_test_function(macho_tests, "test_fat_slices_cannot_overlap", "Mach-O")
_assert_test_function(macho_tests, "test_fat_cpu_subtype_must_match_thin_header", "Mach-O")
_assert_test_function(macho_tests, "test_code_directory_20300_requires_full_header", "Mach-O")
_assert_test_function(macho_tests, "test_superblob_child_blobs_cannot_overlap", "Mach-O")
_assert_test_function(macho_tests, "test_thin32_little_endian_slice", "Mach-O")
_assert_test_function(macho_tests, "test_thin32_big_endian_slice", "Mach-O")
_assert_test_function(macho_tests, "test_fat32_little_endian", "Mach-O")
_assert_test_function(macho_tests, "test_fat64_little_endian", "Mach-O")
_assert_test_function(macho_tests, "test_code_directory_rejects_noncanonical_hash_size", "Mach-O")
_assert_test_function(macho_tests, "test_code_directory_unknown_hash_type_is_rejected", "Mach-O")
_assert_test_function(macho_tests, "test_code_directory_spare2_must_be_zero", "Mach-O")
_assert_test_function(macho_tests, "test_alternate_code_directory_is_rejected_explicitly", "Mach-O")
_assert_test_function(sdk_tests, "test_expected_source_coverage", "SDK")
source_list_tests = (ROOT / "tests" / "test_verify_makefile_sources.py").read_text(encoding="utf-8")
for _test_name in (
    "test_literal_source_list",
    "test_make_expansion_must_match_static_list",
    "test_duplicate_assignment_is_rejected",
    "test_append_assignment_is_rejected",
    "test_override_assignment_is_rejected",
    "test_define_source_list_is_rejected",
    "test_override_define_is_rejected",
    "test_eval_function_is_rejected",
    "test_conditional_source_list_is_rejected",
    "test_variable_expansion_is_rejected",
    "test_continuation_is_rejected",
    "test_unsupported_extension_is_rejected",
    "test_expanded_list_mismatch_is_rejected",
    "test_extra_theos_source_category_is_rejected",
):
    _assert_test_function(source_list_tests, _test_name, "Makefile source list")
_assert_test_function(sdk_tests, "test_expected_source_checks_require_exact_arguments_array", "SDK")
_assert_test_function(sdk_tests, "test_null_arguments_array_is_rejected_in_expected_source_mode", "SDK")
_assert_test_function(sdk_tests, "test_compiler_input_must_match_source_metadata", "SDK")
_assert_test_function(sdk_tests, "test_logos_input_must_be_the_architecture_specific_generated_file", "SDK")
_assert_test_function(sdk_tests, "test_logos_generated_input_matches_original_metadata", "SDK")
_assert_test_function(sdk_tests, "test_logos_relative_generated_input_resolves_from_compile_directory", "SDK")
_assert_test_function(sdk_tests, "test_logos_input_must_resolve_inside_compile_directory", "SDK")
_assert_test_function(sdk_tests, "test_expected_source_checks_require_project_directory", "SDK")
_assert_test_function(sdk_tests, "test_compile_database_directory_must_match_project_root", "SDK")
assert "must resolve to" in sdk_tests
_assert_test_function(sdk_tests, "test_missing_expected_source_is_rejected", "SDK")
_assert_test_function(sdk_tests, "test_duplicate_expected_source_is_rejected", "SDK")
_assert_test_function(sdk_tests, "test_unexpected_source_is_rejected", "SDK")
_assert_test_function(sdk_tests, "test_same_basename_in_another_directory_is_rejected", "SDK")
_assert_test_function(sdk_tests, "test_expected_source_paths_must_be_unambiguous_relative_paths", "SDK")
assert "if source not in expected" in sdk_verifier
assert '--project-dir "$GITHUB_WORKSPACE/rebuild"' in workflow
assert "THEOS_PROJECT_DIR=%s" in workflow
assert 'env | grep "^PWD="' in workflow
assert "verify_makefile_sources.py" in workflow
assert "print-protectedapp-files" in workflow
assert "THEOS_CURRENT_INSTANCE=ProtectedApp _THEOS_CURRENT_TYPE=library" in workflow
assert 'expected_file_args+=(--expected-file "$source")' in workflow
assert 'expected_files_output="$(python3 rebuild/tests/verify_makefile_sources.py' in workflow
assert "expected_files: list[str] | None = None" in sdk_verifier
assert "missing expected sources" in sdk_verifier
assert "duplicate source" in sdk_verifier
assert 'old = \'command => join(" ", @ARGV)\'' in workflow
assert "new = 'arguments => [@ARGV]'" in workflow
assert 'THEOS_USE_PARALLEL_BUILDING=no ARCHS="$arch"' in workflow
assert '--arch "$arch"' in workflow
assert 'arguments = entry.get("arguments")' in sdk_verifier
assert 'command = entry.get("command")' in sdk_verifier
_assert_test_function(sdk_tests, "test_arguments_preserve_space_in_sysroot", "SDK")
_assert_test_function(sdk_tests, "test_command_string_from_theos", "SDK")
_assert_test_function(sdk_tests, "test_theos_path_metadata_with_space_fails_closed", "SDK")
_assert_test_function(sdk_tests, "test_missing_isysroot", "SDK")
_assert_test_function(sdk_tests, "test_isysroot_without_operand", "SDK")
_assert_test_function(sdk_tests, "test_joined_isysroot_form_is_rejected", "SDK")
_assert_test_function(sdk_tests, "test_duplicate_isysroot", "SDK")
_assert_test_function(sdk_tests, "test_mismatched_isysroot", "SDK")
_assert_test_function(sdk_tests, "test_non_compile_entry_is_rejected", "SDK")
_assert_test_function(sdk_tests, "test_empty_database_is_rejected", "SDK")
_assert_test_function(sdk_tests, "test_link_sysroot", "SDK")
_assert_test_function(sdk_tests, "test_duplicate_link_sysroot", "SDK")
_assert_test_function(sdk_tests, "test_link_sysroot_mismatch", "SDK")
_assert_test_function(sdk_tests, "test_compile_command_is_not_accepted_as_link", "SDK")
_assert_test_function(sdk_tests, "test_wrong_output_is_rejected", "SDK")
_assert_test_function(sdk_tests, "test_multiple_link_lines_are_rejected", "SDK")
_assert_test_function(sdk_tests, "test_missing_command_boundary_is_rejected", "SDK")
_assert_test_function(macho_tests, "test_valid_and_page_hashes", "Mach-O")
_assert_test_function(macho_tests, "test_fat_slice", "Mach-O")
_assert_test_function(macho_tests, "test_code_limit64", "Mach-O")
_assert_test_function(macho_tests, "test_unsupported_future_code_directory_version", "Mach-O")
_assert_test_function(macho_tests, "test_superblob_index_cannot_overlap_index_table", "Mach-O")
_assert_test_function(macho_tests, "test_bad_superblob_count", "Mach-O")
_assert_test_function(macho_tests, "test_bad_slot_count", "Mach-O")
_assert_test_function(macho_tests, "test_linkedit_does_not_cover_signature", "Mach-O")
_assert_test_function(macho_tests, "test_modified_code_page", "Mach-O")
_assert_test_function(macho_tests, "test_signature_outside_file", "Mach-O")
assert _makefile_source_files
core_code = code_only(core)
header_code = code_only(header)
ui_code = code_only(ui)
entry_code = code_only(entry)
makefile_code = code_only(makefile)

# This parser does not run the C preprocessor. Refuse source-level checks when
# method declarations/implementations could be hidden or generated by macros
# or conditional compilation; review and extend the parser before allowing them.
for _source_name, _source_text in (
    *[(name, _source_contents[name]) for name in _makefile_source_files],
    ("ProtectedAppCore.h", header),
):
    _unsupported_directives = unsupported_preprocessor_directives(_source_text)
    assert not _unsupported_directives, (
        f"{_source_name} uses unsupported preprocessor directives: "
        f"{_unsupported_directives}"
    )

_preprocessor_probe = (
    "// #if 0\n"
    "#if 0\n"
    "- (void)hiddenByConditional { }\n"
    "#endif\n"
    "- (void)visibleAfterConditional { }"
)
assert unsupported_preprocessor_directives(_preprocessor_probe) == [
    "#if 0", "#endif"
]


# Optional protocol methods are declarations, not mandatory implementation
# contracts. Required methods before and after @optional remain enforced.
_optional_protocol_probe = """@protocol OptionalDelegate <NSObject>
@required
- (void)requiredBefore;
@optional
- (void)optionalMethod;
@required
- (void)requiredAfter;
@end
@protocol ForwardOnly;
@interface OptionalDelegateOwner : NSObject
@end"""
assert method_signatures(_optional_protocol_probe) == [
    "- ( void ) requiredBefore",
    "- ( void ) requiredAfter",
]


# Protocol inheritance lists may wrap across physical lines. Multiple
# protocols, comments, forward declarations, and optional/required switches
# must retain their state independently for LF, CRLF, and CR source files.
for _newline in ("\n", "\r\n", "\r"):
    _protocol_boundary_probe = (
        "@protocol First <NSObject," + _newline
        + "    NSCopying, NSSecureCoding>" + _newline
        + "@required // required methods follow" + _newline
        + "- (void)firstRequired;" + _newline
        + "@optional /* optional section */" + _newline
        + "- (void)firstOptional;" + _newline
        + "@required" + _newline
        + "- (void)firstRequiredAgain;" + _newline
        + "@end" + _newline
        + "@protocol Second <NSObject, NSCopying>" + _newline
        + "@optional" + _newline
        + "- (void)secondOptional;" + _newline
        + "@end" + _newline
        + "@protocol ForwardOnly;" + _newline
    )
    assert method_signatures(_protocol_boundary_probe) == [
        "- ( void ) firstRequired",
        "- ( void ) firstRequiredAgain",
    ]

_inline_protocol_probe = """@protocol InlineDirectives
@optional - (void)optionalInline;
@required - (void)requiredInline;
@end"""
assert method_signatures(_inline_protocol_probe) == [
    "- ( void ) requiredInline"
]

_unterminated_protocol_probe = """@protocol MissingEnd <NSObject>
@optional
- (void)optionalWithoutEnd;
"""
try:
    method_signatures(_unterminated_protocol_probe)
except AssertionError as error:
    assert "unterminated Objective-C @protocol" in str(error)
else:
    raise AssertionError("unterminated protocol declaration was accepted")


# Objective-C permits comma-separated protocol forward declarations. They
# must not open a protocol body or leak @optional state into later methods.
for _newline in ("\n", "\r\n", "\r"):
    _multi_forward_probe = (
        "@protocol FirstForward, SecondForward," + _newline
        + "    ThirdForward;" + _newline
        + "@interface ForwardOwner : NSObject" + _newline
        + "- (void)requiredOwnerMethod;" + _newline
        + "@end"
    )
    assert method_signatures(_multi_forward_probe) == [
        "- ( void ) requiredOwnerMethod"
    ]



def parse_header_declarations(source: str) -> list[dict]:
    """Parse top-level Objective-C header owners and their method declarations."""
    masked, _ = _logical_code_only(source)
    owners, current, forward_protocols = [], None, set()
    lines = masked.splitlines()
    index = 0
    while index < len(lines):
        stripped = lines[index].strip()
        if not stripped:
            index += 1
            continue
        end_directive = re.match(r"@end\b(.*)", stripped)
        if end_directive:
            if end_directive.group(1).strip():
                raise AssertionError("unexpected tokens after Objective-C @end")
            if current is None:
                raise AssertionError("unmatched Objective-C @end in public header")
            owners.append(current)
            current = None
            index += 1
            continue
        directive = re.match(r"@(protocol|interface)\s+([A-Za-z_]\w*)\b(.*)", stripped)
        if directive:
            if current is not None:
                raise AssertionError(
                    f"nested Objective-C @{directive.group(1)} inside "
                    f"{current['kind']} {current['name']}"
                )
            kind, name, tail = directive.groups()
            declaration = tail
            while (
                index + 1 < len(lines)
                and (
                    ("<" in declaration and ">" not in declaration)
                    or lines[index + 1].lstrip().startswith("<")
                    or (
                        kind == "interface"
                        and declaration.count("(") > declaration.count(")")
                    )
                    or (
                        kind == "interface"
                        and not declaration.strip()
                        and next(
                            (line.lstrip() for line in lines[index + 1:] if line.strip()),
                            "",
                        ).startswith("(")
                    )
                    or (
                        kind == "protocol"
                        and "<" not in declaration
                        and ";" not in declaration
                        and (
                            declaration.rstrip().endswith(",")
                            or lines[index + 1].lstrip().startswith(",")
                        )
                    )
                )
            ):
                index += 1
                declaration += " " + lines[index].strip()
            if declaration.count("<") != declaration.count(">"):
                raise AssertionError(
                    f"unbalanced protocol list in Objective-C {kind} {name}"
                )
            if kind == "protocol" and ";" in declaration and "<" not in declaration:
                forward = re.fullmatch(r"(?:\s*,\s*[A-Za-z_]\w*)*\s*;", declaration)
                if not forward:
                    raise AssertionError(
                        f"malformed Objective-C protocol forward declaration: {stripped}"
                    )
                forward_protocols.add(name)
                forward_protocols.update(re.findall(r",\s*([A-Za-z_]\w*)", declaration))
                index += 1
                continue
            category_name, interface_kind = None, None
            if kind == "interface":
                category = re.match(r"\s*\(\s*([A-Za-z_]\w*)?\s*\)", declaration)
                if category:
                    category_name = category.group(1) or ""
                    interface_kind = "class_extension" if not category_name else "category"
                    declaration = declaration[category.end():]
                    if re.match(r"\s*:", declaration):
                        raise AssertionError(
                            "Objective-C categories and class extensions cannot declare a superclass"
                        )
                else:
                    interface_kind = "primary"
            protocols, superclass = [], None
            if kind == "interface":
                superclass_match = re.match(r"\s*:\s*([A-Za-z_]\w*)", declaration)
                if superclass_match:
                    superclass = superclass_match.group(1)
                    declaration = declaration[superclass_match.end():]
            protocol_tail = declaration.strip()
            if protocol_tail:
                protocol_list = re.fullmatch(
                    r"<\s*([A-Za-z_]\w*(?:\s*,\s*[A-Za-z_]\w*)*)\s*>",
                    protocol_tail,
                )
                if not protocol_list:
                    raise AssertionError(
                        f"malformed protocol list in Objective-C {kind} {name}: "
                        f"{protocol_tail!r}"
                    )
                protocols = [
                    item.strip() for item in protocol_list.group(1).split(",")
                ]
            current = {
                "kind": kind, "name": name, "superclass": superclass,
                "protocols": protocols, "category_name": category_name,
                "interface_kind": interface_kind, "methods": [], "optional": False,
            }
            index += 1
            continue
        if current is not None:
            state = re.match(r"@(optional|required)\b(.*)", stripped)
            if state:
                if current["kind"] != "protocol":
                    raise AssertionError(
                        f"@{state.group(1)} is only valid inside an Objective-C protocol"
                    )
                current["optional"] = state.group(1) == "optional"
                stripped = state.group(2).strip()
                if not stripped:
                    index += 1
                    continue
            if re.match(r"[+-]\s*\(", stripped):
                declaration = stripped
                while ";" not in declaration and index + 1 < len(lines):
                    index += 1
                    declaration += " " + lines[index].strip()
                if ";" not in declaration:
                    raise AssertionError(
                        f"unterminated method declaration in {current['name']}"
                    )
                parsed = method_signatures(declaration)
                if len(parsed) != 1:
                    raise AssertionError(
                        f"expected one method declaration in {current['name']}, "
                        f"found {len(parsed)}"
                    )
                current["methods"].append((not current["optional"], parsed[0]))
        index += 1
    if current is not None:
        raise AssertionError(
            f"unterminated Objective-C @{current['kind']} {current['name']} in public header"
        )
    protocol_definitions = {}
    for owner in owners:
        if owner["kind"] != "protocol":
            continue
        if owner["name"] in protocol_definitions:
            raise AssertionError(f"duplicate Objective-C protocol definition: {owner['name']}")
        protocol_definitions[owner["name"]] = owner
    external_protocols = {
        "NSObject", "NSCopying", "NSMutableCopying", "NSCoding",
        "NSSecureCoding", "NSFastEnumeration",
    }
    known_protocols = set(protocol_definitions) | forward_protocols | external_protocols
    for owner in owners:
        if owner["kind"] == "interface":
            for adopted in owner["protocols"]:
                if adopted not in known_protocols:
                    raise AssertionError(
                        f"undefined adopted protocol {adopted!r} in "
                        f"Objective-C interface {owner['name']}"
                    )
    for owner in protocol_definitions.values():
        owner["unresolved_protocol_parents"] = [
            parent for parent in owner["protocols"]
            if parent not in protocol_definitions
        ]
        for parent in owner["protocols"]:
            if parent not in known_protocols:
                raise AssertionError(
                    f"undefined parent protocol {parent!r} in {owner['name']}"
                )
    visiting, visited = set(), set()
    def visit_protocol(name: str) -> None:
        if name in visited or name not in protocol_definitions:
            return
        if name in visiting:
            raise AssertionError(f"cyclic Objective-C protocol inheritance involving {name}")
        visiting.add(name)
        for parent in protocol_definitions[name]["protocols"]:
            visit_protocol(parent)
        visiting.remove(name)
        visited.add(name)
    for protocol_name in protocol_definitions:
        visit_protocol(protocol_name)
    _validate_protocol_method_signatures(owners)
    for owner in owners:
        if owner["kind"] == "interface":
            _class_hierarchy(owner["name"], owners)
    return owners


def _required_protocol_methods(
    protocol_name: str, declarations: list[dict]
) -> list[tuple[str, str]]:
    """Return each required method declared by a protocol and its ancestors."""
    protocols = {
        item["name"]: item for item in declarations if item["kind"] == "protocol"
    }
    methods, seen_protocols, seen_signatures = [], set(), set()
    def collect(name: str) -> None:
        if name in seen_protocols:
            return
        seen_protocols.add(name)
        owner = protocols.get(name)
        if owner is None:
            return
        for required, signature in owner["methods"]:
            canonical = _canonical_method_signature(signature)
            identity = (
                signature.lstrip()[0],
                _objc_method_selector(signature),
                _objc_method_type_signature(signature),
            )
            if required and identity not in seen_signatures:
                methods.append((name, canonical))
                seen_signatures.add(identity)
        for parent in owner["protocols"]:
            collect(parent)
    collect(protocol_name)
    return methods


def _objc_method_selector(signature: str) -> str:
    """Return the Objective-C selector, independent of parameter and return types."""
    tokens = _objc_tokens(signature)
    if not tokens or tokens[0] not in ("-", "+"):
        raise AssertionError(f"invalid Objective-C method signature: {signature!r}")

    depth = 0
    return_type_end = None
    for index in range(1, len(tokens)):
        if tokens[index] == "(":
            depth += 1
        elif tokens[index] == ")":
            depth -= 1
            if depth == 0:
                return_type_end = index + 1
                break
    if return_type_end is None:
        raise AssertionError(f"missing Objective-C return type: {signature!r}")

    cursor = return_type_end
    pieces = []
    while cursor < len(tokens):
        if not re.fullmatch(r"[A-Za-z_]\w*", tokens[cursor]):
            raise AssertionError(f"invalid Objective-C selector in {signature!r}")
        pieces.append(tokens[cursor])
        cursor += 1
        if cursor == len(tokens):
            break
        if tokens[cursor] != ":":
            if len(pieces) == 1:
                return pieces[0]
            raise AssertionError(f"invalid Objective-C selector in {signature!r}")
        pieces[-1] += ":"
        cursor += 1
        if cursor >= len(tokens) or tokens[cursor] != "(":
            raise AssertionError(f"missing parameter type in {signature!r}")
        parameter_depth = 0
        while cursor < len(tokens):
            if tokens[cursor] == "(":
                parameter_depth += 1
            elif tokens[cursor] == ")":
                parameter_depth -= 1
                if parameter_depth == 0:
                    cursor += 1
                    break
            cursor += 1
        if parameter_depth:
            raise AssertionError(f"unclosed parameter type in {signature!r}")
        if cursor < len(tokens) and re.fullmatch(r"[A-Za-z_]\w*", tokens[cursor]):
            cursor += 1

    if not pieces:
        raise AssertionError(f"missing Objective-C selector in {signature!r}")
    return "".join(pieces)


def _strip_block_parameter_names(type_tokens: list[str]) -> tuple[str, ...]:
    """Remove declarator names nested inside block parameter types, not type tokens."""
    tokens = list(type_tokens)
    remove = set()
    identifier = re.compile(r"[A-Za-z_]\w*")

    pointer_qualifiers = {
        "const", "volatile", "restrict", "__restrict", "__restrict__",
        "__kindof", "__weak", "__strong", "__autoreleasing",
        "__unsafe_unretained", "_Nullable", "_Nonnull",
        "_Null_unspecified", "__nullable", "__nonnull", "NS_NOESCAPE",
    }

    def only_pointer_qualifiers(items: list[str]) -> bool:
        index = 0
        while index < len(items):
            if items[index] in pointer_qualifiers:
                index += 1
                continue
            if items[index] in ("__attribute__", "__declspec"):
                index += 1
                if index >= len(items) or items[index] != "(":
                    return False
                depth = 0
                while index < len(items):
                    if items[index] == "(":
                        depth += 1
                    elif items[index] == ")":
                        depth -= 1
                        if depth == 0:
                            index += 1
                            break
                    index += 1
                if depth != 0:
                    return False
                continue
            return False
        return True

    for block_index, token in enumerate(tokens):
        if token != "^":
            continue
        pointer_open = block_index - 1
        if pointer_open < 0 or tokens[pointer_open] != "(":
            continue
        depth = 0
        pointer_close = None
        for index in range(pointer_open, len(tokens)):
            if tokens[index] == "(":
                depth += 1
            elif tokens[index] == ")":
                depth -= 1
                if depth == 0:
                    pointer_close = index
                    break
        if (
            pointer_close is None
            or pointer_close + 1 >= len(tokens)
            or tokens[pointer_close + 1] != "("
        ):
            continue

        # A named block declarator such as (^handler)(id value) carries
        # its local name between '^' and the pointer group's closing ')'.
        pointer_name = tokens[block_index + 1:pointer_close]
        if (
            pointer_name
            and identifier.fullmatch(pointer_name[-1])
            and only_pointer_qualifiers(pointer_name[:-1])
        ):
            # Nullability/ownership/noescape qualifiers may precede the
            # local name inside a block-pointer declarator.
            remove.add(pointer_close - 1)

        parameter_open = pointer_close + 1
        depth = 0
        parameter_close = None
        for index in range(parameter_open, len(tokens)):
            if tokens[index] == "(":
                depth += 1
            elif tokens[index] == ")":
                depth -= 1
                if depth == 0:
                    parameter_close = index
                    break
        if parameter_close is None:
            raise AssertionError("unclosed parameter list in Objective-C block type")

        # Split only on commas at the block parameter-list's top level.
        segment_start = parameter_open + 1
        paren_depth = angle_depth = bracket_depth = 0
        segments = []
        for index in range(segment_start, parameter_close + 1):
            current = tokens[index] if index < parameter_close else ","
            if current == "(":
                paren_depth += 1
            elif current == ")":
                paren_depth -= 1
            elif current == "<":
                angle_depth += 1
            elif current == ">":
                angle_depth = max(0, angle_depth - 1)
            elif current == "[":
                bracket_depth += 1
            elif current == "]":
                bracket_depth = max(0, bracket_depth - 1)
            elif (
                current == "," and paren_depth == 0
                and angle_depth == 0 and bracket_depth == 0
            ):
                segments.append((segment_start, index))
                segment_start = index + 1

        type_keywords = {
            "void", "char", "short", "int", "long", "float", "double",
            "signed", "unsigned", "const", "volatile", "restrict",
            "__restrict", "__restrict__", "struct", "union", "enum",
            "__kindof", "__weak", "__strong", "__autoreleasing",
            "__unsafe_unretained", "_Nullable", "_Nonnull",
            "_Null_unspecified", "__nullable", "__nonnull",
        }
        type_specifiers = {
            "void", "char", "short", "int", "long", "float", "double",
            "signed", "unsigned",
        }
        qualifiers = {
            "const", "volatile", "restrict", "__restrict", "__restrict__",
            "__kindof", "__weak", "__strong", "__autoreleasing",
            "__unsafe_unretained", "_Nullable", "_Nonnull",
            "_Null_unspecified", "__nullable", "__nonnull",
        }
        for start, end in segments:
            if end - start < 2:
                continue
            candidate = tokens[end - 1]
            previous = tokens[end - 2]
            if (
                not identifier.fullmatch(candidate)
                or candidate in type_keywords
            ):
                continue
            prefix = tokens[start:end - 2]
            if previous in qualifiers:
                # A trailing qualifier is part of the type unless an earlier
                # base type/pointer is already present before the local name.
                if any(
                    identifier.fullmatch(item) and item not in type_keywords
                    for item in prefix
                ) or any(item in ("*", ">", "]", ")") for item in prefix):
                    remove.add(end - 1)
                continue
            if previous in ("struct", "union", "enum"):
                continue
            if previous in type_specifiers:
                if (
                    len(prefix) > 0
                    and any(item in type_specifiers or item in qualifiers
                            for item in prefix)
                ) or len(prefix) == 0:
                    remove.add(end - 1)
                continue
            if previous in ("*", ">", "]", ")") or identifier.fullmatch(previous):
                remove.add(end - 1)

    return tuple(token for index, token in enumerate(tokens) if index not in remove)


def _objc_method_type_signature(signature: str) -> tuple:
    """Return return/parameter types without selector labels or local argument names."""
    tokens = _objc_tokens(signature)
    if not tokens or tokens[0] not in ("-", "+"):
        raise AssertionError(f"invalid Objective-C method signature: {signature!r}")

    depth = 0
    return_type_end = None
    for index in range(1, len(tokens)):
        if tokens[index] == "(":
            depth += 1
        elif tokens[index] == ")":
            depth -= 1
            if depth == 0:
                return_type_end = index + 1
                break
    if return_type_end is None:
        raise AssertionError(f"missing Objective-C return type: {signature!r}")

    parameter_types = []
    cursor = return_type_end
    while cursor < len(tokens):
        if not re.fullmatch(r"[A-Za-z_]\w*", tokens[cursor]):
            raise AssertionError(f"invalid Objective-C selector in {signature!r}")
        cursor += 1
        if cursor == len(tokens):
            break
        if tokens[cursor] != ":":
            break
        cursor += 1
        if cursor >= len(tokens) or tokens[cursor] != "(":
            raise AssertionError(f"missing parameter type in {signature!r}")
        type_start = cursor
        depth = 0
        while cursor < len(tokens):
            if tokens[cursor] == "(":
                depth += 1
            elif tokens[cursor] == ")":
                depth -= 1
                if depth == 0:
                    cursor += 1
                    break
            cursor += 1
        if depth:
            raise AssertionError(f"unclosed parameter type in {signature!r}")
        parameter_types.append(
            _strip_block_parameter_names(tokens[type_start:cursor])
        )
        if cursor < len(tokens) and re.fullmatch(r"[A-Za-z_]\w*", tokens[cursor]):
            cursor += 1

    return tokens[0], tuple(tokens[1:return_type_end]), tuple(parameter_types)


def _validate_protocol_method_signatures(declarations: list[dict]) -> None:
    """Reject incompatible declarations across inherited or jointly adopted protocols."""
    protocols = {
        item["name"]: item for item in declarations if item["kind"] == "protocol"
    }

    def validate_roots(roots: set[str], context: str) -> None:
        visited = set()
        signatures_by_selector = {}

        def collect(protocol_name: str) -> None:
            if protocol_name in visited:
                return
            visited.add(protocol_name)
            owner = protocols.get(protocol_name)
            if owner is None:
                return
            for _, signature in owner["methods"]:
                selector = (signature.lstrip()[0], _objc_method_selector(signature))
                method_types = _objc_method_type_signature(signature)
                previous = signatures_by_selector.get(selector)
                if previous is not None and previous != method_types:
                    raise AssertionError(
                        f"conflicting Objective-C protocol method signatures for "
                        f"selector {selector!r} in {context}: "
                        f"{previous!r} versus {method_types!r}"
                    )
                signatures_by_selector[selector] = method_types
            for parent in owner["protocols"]:
                collect(parent)

        for root in sorted(roots):
            collect(root)

    for protocol_name in protocols:
        validate_roots({protocol_name}, f"protocol inheritance rooted at {protocol_name}")

    class_names = {
        item["name"] for item in declarations if item["kind"] == "interface"
    }
    for class_name in class_names:
        hierarchy = set(_class_hierarchy(class_name, declarations))
        adopted = {
            protocol
            for item in declarations
            if item["kind"] == "interface" and item["name"] in hierarchy
            for protocol in item["protocols"]
        }
        if len(adopted) > 1:
            validate_roots(adopted, f"protocols adopted by {class_name}")


def _class_hierarchy(class_name: str, declarations: list[dict]) -> list[str]:
    """Return a class and its locally declared superclasses, rejecting cycles."""
    classes = {}
    for item in declarations:
        if item["kind"] == "interface":
            classes.setdefault(item["name"], []).append(item)

    hierarchy = []
    visited = set()
    current = class_name
    while current in classes:
        if current in visited:
            raise AssertionError(
                f"cyclic Objective-C class inheritance involving {current}"
            )
        visited.add(current)
        hierarchy.append(current)
        declarations_for_class = classes[current]
        primary_interfaces = [
            item for item in declarations_for_class
            if item.get("interface_kind") == "primary"
        ]
        if len(primary_interfaces) > 1:
            raise AssertionError(
                f"duplicate primary Objective-C @interface for {current}"
            )
        category_names = [
            item.get("category_name") for item in declarations_for_class
            if item.get("interface_kind") == "category"
        ]
        if len(category_names) != len(set(category_names)):
            raise AssertionError(
                f"duplicate Objective-C category name for {current}"
            )
        superclasses = {
            item["superclass"] for item in declarations_for_class
            if item["superclass"] is not None
        }
        if len(superclasses) > 1:
            raise AssertionError(
                f"conflicting superclasses declared for Objective-C class {current}"
            )
        if not superclasses:
            break
        current = next(iter(superclasses))
    return hierarchy


def _class_hierarchy_method_definitions(
    source: str, signature: str, class_name: str,
    declarations: list[dict]
) -> dict[str, int]:
    """Count definitions per class so inherited implementations can satisfy protocols."""
    return {
        owner: len(_objc_method_definitions(source, signature, owner))
        for owner in _class_hierarchy(class_name, declarations)
    }


def _header_protocol_is_adopted(
    class_name: str, protocol_name: str, declarations: list[dict]
) -> bool:
    """Check direct or inherited protocol adoption by a declared class."""
    classes = {}
    for item in declarations:
        if item["kind"] == "interface":
            classes.setdefault(item["name"], []).append(item)
    protocols = {
        item["name"]: item for item in declarations if item["kind"] == "protocol"
    }

    def protocol_inherits(candidate: str, target: str, seen: set[str]) -> bool:
        if candidate == target:
            return True
        if candidate in seen:
            return False
        seen.add(candidate)
        parent = protocols.get(candidate)
        return bool(parent) and any(
            protocol_inherits(base, target, seen)
            for base in parent["protocols"]
        )

    return any(
        protocol_inherits(adopted, protocol_name, set())
        for owner_name in _class_hierarchy(class_name, declarations)
        for owner in classes.get(owner_name, [])
        for adopted in owner["protocols"]
    )


def _validate_header_owner_contracts(
    declarations: list[dict], contracts: tuple
) -> None:
    """Require each contract and inherited protocol requirement to match its owner."""
    implementation_sources = {}
    for source, declaration_kind, declaration_owner, implementation_class, signature in contracts:
        implementation_sources[implementation_class] = source
        matches = [
            (item, required, declared_signature)
            for item in declarations
            if item["kind"] == declaration_kind and item["name"] == declaration_owner
            for required, declared_signature in item["methods"]
            if declared_signature == _canonical_method_signature(signature)
        ]
        assert len(matches) == 1, (
            f"header method {signature} must be declared exactly once by "
            f"{declaration_kind} {declaration_owner}; found {len(matches)}"
        )
        declaration_owner_item, required, _ = matches[0]
        if declaration_kind == "protocol":
            assert required, (
                f"protocol method {signature} must remain @required in {declaration_owner}"
            )
            assert _header_protocol_is_adopted(
                implementation_class, declaration_owner, declarations
            ), f"{implementation_class} must adopt protocol {declaration_owner}"
        else:
            assert required, f"class method contract {signature} cannot be optional"
        if declaration_kind == "protocol":
            definition_counts = _class_hierarchy_method_definitions(
                source, signature, implementation_class, declarations
            )
            assert all(count <= 1 for count in definition_counts.values()), (
                f"protocol method {signature} has duplicate implementations "
                f"within the class hierarchy of {implementation_class}: "
                f"{definition_counts}"
            )
            assert any(definition_counts.values()), (
                f"header protocol method {signature} has no implementation "
                f"in {implementation_class} or its declared superclasses"
            )
        elif declaration_owner_item.get("interface_kind") == "class_extension":
            all_definitions = _objc_method_definitions(
                source, signature, implementation_class
            )
            primary_definitions = _objc_method_definitions(
                source, signature, implementation_class,
                primary_implementation_only=True
            )
            assert len(primary_definitions) == 1 and len(all_definitions) == 1, (
                f"class-extension method {signature} must have exactly one "
                f"implementation in the primary @{implementation_class} block; "
                f"found {len(primary_definitions)} primary and "
                f"{len(all_definitions)} total definitions"
            )
        else:
            assert len(_objc_method_definitions(
                source, signature, implementation_class
            )) == 1, (
                f"header method {signature} must have exactly one implementation "
                f"inside @{implementation_class}"
            )
    for implementation_class, source in implementation_sources.items():
        adopted_protocols = {
            protocol
            for owner_name in _class_hierarchy(implementation_class, declarations)
            for item in declarations
            if item["kind"] == "interface" and item["name"] == owner_name
            for protocol in item["protocols"]
        }
        for adopted in adopted_protocols:
            for declaring_protocol, signature in _required_protocol_methods(adopted, declarations):
                definition_counts = _class_hierarchy_method_definitions(
                    source, signature, implementation_class, declarations
                )
                assert all(count <= 1 for count in definition_counts.values()), (
                    f"{implementation_class} has duplicate implementations of "
                    f"inherited required method {signature}: {definition_counts}"
                )
                assert any(definition_counts.values()), (
                    f"{implementation_class} adopts {adopted} and must implement "
                    f"inherited required method {signature} from {declaring_protocol}"
                )



# Public header declarations must each have one matching implementation with
# the exact return type, selector pieces, and parameter types.
_header_declarations = parse_header_declarations(header)
header_methods = [
    signature
    for owner in _header_declarations
    for _, signature in owner["methods"]
]
# Include every source compiled by the Makefile. Tweak.xm currently contains
# only the Logos constructor, but it is still an implementation translation
# unit and must not become invisible to ownership/count checks if methods are
# added there later.
_all_implementation_sources = "\n".join(
    _source_contents[name] for name in _makefile_source_files
)
assert all(_source_contents[name] in _all_implementation_sources
           for name in _makefile_source_files), (
    "every Makefile compilation unit must be included in implementation checks"
)
implementation_methods = method_signatures(_all_implementation_sources)
missing_header_methods = [method for method in header_methods if method not in implementation_methods]
assert len(header_methods) == len(set(header_methods)), "duplicate public method declarations in header"
assert not missing_header_methods, f"header methods missing implementations: {missing_header_methods}"
# A global duplicate count is not ownership-aware: another class may legally
# implement the same selector. Exact-one checks are performed per owner below.


def _objc_method_definitions(
    source: str, signature: str, class_name: str | None = None,
    primary_implementation_only: bool = False
) -> list[tuple[int, int]]:
    """Locate implementation bodies, optionally restricted to one class."""
    masked, original_offsets = _logical_code_only(source)
    tokens = _objc_tokens(signature)
    if not tokens:
        return []

    implementation_scopes = []
    scope_stack = []
    structural_directives = re.finditer(
        r"(?m)(?:^|(?<=[\r\n]))[ \t]*@(?:(implementation|interface|protocol)"
        r"[ \t]+([A-Za-z_]\w*)\b([^\r\n]*)|(end)\b)",
        masked,
    )
    for directive in structural_directives:
        kind = directive.group(1) or ("end" if directive.group(4) else None)
        if kind == "end":
            if not scope_stack:
                raise AssertionError("unmatched Objective-C @end")
            opened = scope_stack.pop()
            if opened.group(1) == "implementation":
                implementation_scopes.append(
                    (
                        opened.group(2),
                        not bool(re.match(
                            r"\s*\(",
                            (opened.group(3) or "") + masked[opened.end():],
                        )),
                        opened.start(),
                        directive.start(),
                    )
                )
            continue

        if kind == "protocol":
            # A forward declaration, including a comma-separated list, has
            # no matching @end and must not open a structural scope.
            forward = re.match(
                r"(?:[ \t\r\n]*,[ \t\r\n]*[A-Za-z_]\w*)*[ \t\r\n]*;",
                (directive.group(3) or "") + masked[directive.end():],
            )
            if forward:
                continue

        if scope_stack:
            opened = scope_stack[-1]
            raise AssertionError(
                "nested or unterminated Objective-C "
                f"@{opened.group(1)} for {opened.group(2)} before @{kind}"
            )
        scope_stack.append(directive)

    if scope_stack:
        opened = scope_stack[-1]
        raise AssertionError(
            f"unterminated Objective-C @{opened.group(1)} "
            f"for {opened.group(2)}"
        )

    # Parameter identifiers are local names, not part of an Objective-C
    # method's type signature. Keep selector labels and every type token,
    # including nested block/generic declarators, while omitting only the
    # identifier immediately following each complete parameter type.
    pattern_tokens = []
    optional_parameter_name_gaps = set()
    depth = 0
    return_type_end = None
    for index in range(1, len(tokens)):
        if tokens[index] == "(":
            depth += 1
        elif tokens[index] == ")":
            depth -= 1
            if depth == 0:
                return_type_end = index + 1
                break
    if return_type_end is None:
        pattern_tokens = tokens
    else:
        pattern_tokens.extend(tokens[:return_type_end])
        cursor = return_type_end
        while cursor < len(tokens):
            pattern_tokens.append(tokens[cursor])
            cursor += 1
            if cursor >= len(tokens) or tokens[cursor] != ":":
                pattern_tokens.extend(tokens[cursor:])
                break
            pattern_tokens.append(tokens[cursor])
            cursor += 1
            if cursor >= len(tokens) or tokens[cursor] != "(":
                pattern_tokens.extend(tokens[cursor:])
                break
            parameter_depth = 0
            while cursor < len(tokens):
                token = tokens[cursor]
                pattern_tokens.append(token)
                if token == "(":
                    parameter_depth += 1
                elif token == ")":
                    parameter_depth -= 1
                    if parameter_depth == 0:
                        cursor += 1
                        break
                cursor += 1
            if (cursor < len(tokens)
                    and re.fullmatch(r"[A-Za-z_]\w*", tokens[cursor])):
                optional_parameter_name_gaps.add(len(pattern_tokens))
                cursor += 1
        # A partial selector (for example "- (void)acceptValue:") has no
        # parameter type to normalize and remains a valid prefix query.
    signature_parts = [re.escape(pattern_tokens[0])]
    for index, token in enumerate(pattern_tokens[1:], start=1):
        separator = (
            r"\s*(?:[A-Za-z_]\w*\s*)?"
            if index in optional_parameter_name_gaps
            else r"\s*"
        )
        signature_parts.append(separator + re.escape(token))
    # The final parameter name has no following token to carry its optional
    # gap in the loop above, so append that gap explicitly at the end.
    if len(pattern_tokens) in optional_parameter_name_gaps:
        signature_parts.append(r"\s*(?:[A-Za-z_]\w*\s*)?")
    signature_pattern = re.compile("".join(signature_parts))
    definitions = []
    search_from = 0
    while True:
        match = signature_pattern.search(masked, search_from)
        if not match:
            return definitions
        start, boundary = match.span()
        next_char = masked[boundary] if boundary < len(masked) else ""
        if signature.rstrip().endswith(":"):
            if next_char and next_char not in " \t\r\n(":
                search_from = boundary
                continue
        elif next_char and next_char not in " \t\r\n;{":
            search_from = boundary
            continue

        if class_name is not None and not any(
            owner == class_name
            and scope_start <= start < scope_end
            and (not primary_implementation_only or is_primary)
            for owner, is_primary, scope_start, scope_end in implementation_scopes
        ):
            search_from = match.start() + 1
            continue

        opening = masked.find("{", boundary)
        semicolon = masked.find(";", boundary)
        if opening >= 0 and (semicolon < 0 or opening < semicolon):
            definitions.append((original_offsets[start], original_offsets[opening]))
        search_from = match.start() + 1


def objc_method(
    source: str, signature: str, class_name: str | None = None
) -> str:
    """Return one unique method body, optionally scoped to its implementation class."""
    definitions = _objc_method_definitions(source, signature, class_name)
    if len(definitions) != 1:
        scope = f" in class {class_name}" if class_name is not None else ""
        raise AssertionError(
            f"expected exactly one Objective-C implementation for {signature}{scope}; "
            f"found {len(definitions)}"
        )
    _, opening = definitions[0]
    masked = code_only(source)
    depth = 0
    for index in range(opening, len(masked)):
        if masked[index] == "{":
            depth += 1
        elif masked[index] == "}":
            depth -= 1
            if depth == 0:
                return source[opening + 1:index]

    raise AssertionError(f"unclosed method body: {signature}")


# Bind the current public header contracts to their actual implementing class.
# Protocol requirements are implemented by the class that adopts the protocol;
# class declarations must be satisfied by that class, not an unrelated class
# that happens to expose an identical selector.
_header_owner_contracts = (
    (_all_implementation_sources, "protocol", "ProtectedAppLockViewControllerDelegate",
     "ProtectedAppCoordinator",
     "- (void)lockViewController:(ProtectedAppLockViewController *)controller didSubmitPasscode:(NSString *)passcode"),
    (_all_implementation_sources, "protocol", "ProtectedAppLockViewControllerDelegate",
     "ProtectedAppCoordinator",
     "- (void)lockViewControllerDidRequestSettings:(ProtectedAppLockViewController *)controller"),
    (_all_implementation_sources, "interface", "ProtectedAppLockViewController",
     "ProtectedAppLockViewController", "- (void)setPrivacyOnly:(BOOL)privacyOnly"),
    (_all_implementation_sources, "interface", "ProtectedAppLockViewController",
     "ProtectedAppLockViewController", "- (void)setLockoutUntil:(NSDate *)date"),
    (_all_implementation_sources, "interface", "ProtectedAppLockViewController",
     "ProtectedAppLockViewController", "- (void)showErrorMessage:(NSString *)message"),
    (_all_implementation_sources, "interface", "ProtectedAppLockViewController",
     "ProtectedAppLockViewController", "- (void)clearEntry"),
    (_all_implementation_sources, "interface", "ProtectedAppLockViewController",
     "ProtectedAppLockViewController", "- (void)stopCountdown"),
    (_all_implementation_sources, "interface", "ProtectedAppCoordinator",
     "ProtectedAppCoordinator", "+ (instancetype)sharedInstance"),
    (_all_implementation_sources, "interface", "ProtectedAppCoordinator",
     "ProtectedAppCoordinator", "+ (void)install"),
    (_all_implementation_sources, "interface", "ProtectedAppCoordinator",
     "ProtectedAppCoordinator", "- (void)handleApplicationWindow:(UIWindow *)window"),
)
_owner_contract_signatures = [
    _canonical_method_signature(signature)
    for _, _, _, _, signature in _header_owner_contracts
]
assert len(_owner_contract_signatures) == len(header_methods), (
    "every public header method must have exactly one owner contract"
)
assert set(_owner_contract_signatures) == set(header_methods), (
    "public header methods and owner contracts must match exactly"
)
_validate_header_owner_contracts(
    _header_declarations, _header_owner_contracts
)




# Protocol graphs reject cycles, unresolved custom parents and duplicate definitions.
for _invalid_protocol_header in (
    """@protocol CycleA <CycleB>
@end
@protocol CycleB <CycleA>
@end""",
    """@protocol ChildWithMissingParent <MissingCustomProtocol>
@end""",
    """@protocol RepeatedProtocol
@end
@protocol RepeatedProtocol
@end""",
):
    try:
        parse_header_declarations(_invalid_protocol_header)
    except AssertionError:
        pass
    else:
        raise AssertionError("invalid Objective-C protocol graph was accepted")

# A protocol graph cannot inherit two incompatible declarations of one selector.
# The same signature inherited through a diamond remains valid.
for _conflicting_protocol_header in (
    """@protocol ProtocolLeft
- (void)acceptValue:(id)value;
@end
@protocol ProtocolRight
- (void)acceptValue:(NSString *)value;
@end
@protocol ProtocolConflict <ProtocolLeft, ProtocolRight>
@end""",
    """@protocol ProtocolBase
- (id)makeValue;
@end
@protocol ProtocolOverride <ProtocolBase>
- (NSString *)makeValue;
@end""",
):
    try:
        parse_header_declarations(_conflicting_protocol_header)
    except AssertionError as error:
        assert "conflicting Objective-C protocol method signatures" in str(error)
    else:
        raise AssertionError("incompatible inherited Objective-C protocol signatures were accepted")

# A class adopting two unrelated protocols must also have one coherent
# declaration for each shared selector.
try:
    parse_header_declarations("""@protocol AdoptedLeft
- (void)acceptValue:(id)value;
@end
@protocol AdoptedRight
- (void)acceptValue:(NSString *)value;
@end
@interface ConflictingAdopter : NSObject <AdoptedLeft, AdoptedRight>
@end""")
except AssertionError as error:
    assert "conflicting Objective-C protocol method signatures" in str(error)
else:
    raise AssertionError("class adoption of incompatible protocol signatures was accepted")

_separate_class_and_instance_methods = parse_header_declarations("""@protocol ClassDispatchMethod
+ (void)reset;
@end
@protocol InstanceDispatchMethod
- (void)reset;
@end
@interface SeparateDispatchOwner : NSObject <ClassDispatchMethod, InstanceDispatchMethod>
@end""")
assert len(_separate_class_and_instance_methods) == 3

_compatible_parameter_names = parse_header_declarations("""@protocol ParameterNameLeft
- (void)acceptValue:(id)value;
@end
@protocol ParameterNameRight
- (void)acceptValue:(id)object;
@end
@protocol CompatibleParameterNames <ParameterNameLeft, ParameterNameRight>
@end""")
assert _required_protocol_methods("CompatibleParameterNames", _compatible_parameter_names) == [
    ("ParameterNameLeft", "- ( void ) acceptValue : ( id ) value")
]

_compatible_protocol_diamond = parse_header_declarations("""@protocol SharedMethod
- (void)acceptValue:(id)value;
@end
@protocol LeftPath <SharedMethod>
@end
@protocol RightPath <SharedMethod>
@end
@protocol CompatibleDiamond <LeftPath, RightPath>
@end""")
assert _required_protocol_methods("CompatibleDiamond", _compatible_protocol_diamond) == [
    ("SharedMethod", "- ( void ) acceptValue : ( id ) value")
]

_forward_then_definition = """@protocol ForwardParent;
@protocol ForwardChild <ForwardParent>
@end
@protocol ForwardParent
- (void)forwardRequired;
@end"""
_forward_model = parse_header_declarations(_forward_then_definition)
assert _required_protocol_methods("ForwardChild", _forward_model) == [
    ("ForwardParent", "- ( void ) forwardRequired")
]
_multi_name_forward_header = """@protocol FirstForward, SecondForward, ThirdForward;
@protocol ForwardChild <ThirdForward>
@end"""
assert len(parse_header_declarations(_multi_name_forward_header)) == 1

# A comma-separated protocol forward declaration may wrap at any newline
# convention; it must not be mistaken for an open protocol definition.
for _newline in ("\n", "\r\n", "\r"):
    _wrapped_forward_header = (
        "@protocol FirstWrappedForward," + _newline
        + "    SecondWrappedForward," + _newline
        + "    ThirdWrappedForward;" + _newline
        + "@protocol WrappedForwardChild <ThirdWrappedForward>" + _newline
        + "@end"
    )
    _wrapped_forward_model = parse_header_declarations(_wrapped_forward_header)
    assert len(_wrapped_forward_model) == 1
    assert _wrapped_forward_model[0]["protocols"] == ["ThirdWrappedForward"]

_protocol_state_isolation = """@protocol OptionalFirst
@optional
- (void)firstOptional;
@end
@protocol RequiredSecond
- (void)secondRequired;
@end"""
_state_model = parse_header_declarations(_protocol_state_isolation)
assert next(item for item in _state_model if item["name"] == "OptionalFirst")["methods"] == [
    (False, "- ( void ) firstOptional")
]
assert next(item for item in _state_model if item["name"] == "RequiredSecond")["methods"] == [
    (True, "- ( void ) secondRequired")
]

_multiple_class_declarations = """@interface MultiOwner : NSObject
@end
@interface MultiOwner ()
- (void)extensionMethod;
@end
@interface MultiOwner (AdoptingCategory) <CategoryProtocol>
@end
@protocol CategoryProtocol
- (void)categoryRequired;
@end"""
_multiple_model = parse_header_declarations(_multiple_class_declarations)
assert [item["interface_kind"] for item in _multiple_model if item["kind"] == "interface"] == [
    "primary", "class_extension", "category"
]
assert _header_protocol_is_adopted("MultiOwner", "CategoryProtocol", _multiple_model)
assert _required_protocol_methods("CategoryProtocol", _multiple_model) == [
    ("CategoryProtocol", "- ( void ) categoryRequired")
]

# Category and class-extension suffixes may begin on a later physical line.
# Comments and all supported newline forms remain whitespace, not new owners.
for _newline in ("\n", "\r\n", "\r"):
    _wrapped_category_header = (
        "@protocol CategoryProtocol" + _newline
        + "@end" + _newline
        + "@interface WrappedCategoryOwner : NSObject" + _newline
        + "@end" + _newline
        + "@interface WrappedCategoryOwner /* owner */" + _newline
        + "    (NamedCategory) <CategoryProtocol>" + _newline
        + "@end" + _newline
        + "@interface WrappedCategoryOwner" + _newline
        + "    ()" + _newline
        + "- (void)wrappedExtensionMethod;" + _newline
        + "@end"
    )
    _wrapped_category_model = parse_header_declarations(_wrapped_category_header)
    _wrapped_interfaces = [
        item for item in _wrapped_category_model if item["kind"] == "interface"
    ]
    assert [item["interface_kind"] for item in _wrapped_interfaces] == [
        "primary", "category", "class_extension"
    ]
    assert _wrapped_interfaces[1]["category_name"] == "NamedCategory"
    assert _wrapped_interfaces[1]["protocols"] == ["CategoryProtocol"]
    assert _wrapped_interfaces[2]["methods"] == [
        (True, "- ( void ) wrappedExtensionMethod")
    ]

_inherited_required_model = parse_header_declarations("""@protocol ParentRequired
- (void)parentRequired;
@end
@protocol ChildRequired <ParentRequired>
- (void)childRequired;
@end
@interface InheritedImplementation : NSObject <ChildRequired>
@end""")
assert _required_protocol_methods("ChildRequired", _inherited_required_model) == [
    ("ChildRequired", "- ( void ) childRequired"),
    ("ParentRequired", "- ( void ) parentRequired"),
]

# The contract validator must reject an implementation that satisfies the
# child protocol but omits a required method inherited from its parent.
_inherited_contract_header = """@protocol ParentRequired
- (void)parentRequired;
@end
@protocol ChildRequired <ParentRequired>
- (void)childRequired;
@end
@interface InheritedImplementation : NSObject <ChildRequired>
@end"""
_inherited_contract_model = parse_header_declarations(_inherited_contract_header)
_missing_inherited_implementation = """@implementation InheritedImplementation
- (void)childRequired { }
@end"""
_inherited_contract = ((
    _missing_inherited_implementation, "protocol", "ChildRequired",
    "InheritedImplementation", "- (void)childRequired"
),)
try:
    _validate_header_owner_contracts(
        _inherited_contract_model, _inherited_contract
    )
except AssertionError as error:
    assert "inherited required method" in str(error)
else:
    raise AssertionError("missing inherited protocol implementation was accepted")

_complete_inherited_implementation = """@implementation InheritedImplementation
- (void)childRequired { }
- (void)parentRequired { }
@end"""
_complete_inherited_contract = ((
    _complete_inherited_implementation, "protocol", "ChildRequired",
    "InheritedImplementation", "- (void)childRequired"
),)
_validate_header_owner_contracts(
    _inherited_contract_model, _complete_inherited_contract
)

# A diamond-shaped protocol graph must visit the shared ancestor once.
_diamond_protocol_model = parse_header_declarations("""@protocol DiamondRoot
- (void)diamondRequired;
@end
@protocol DiamondLeft <DiamondRoot>
@end
@protocol DiamondRight <DiamondRoot>
@end
@protocol DiamondLeaf <DiamondLeft, DiamondRight>
@end""")
assert _required_protocol_methods("DiamondLeaf", _diamond_protocol_model) == [
    ("DiamondRoot", "- ( void ) diamondRequired")
]

# A class inheriting a diamond-adopting parent inherits the shared protocol
# requirement and its implementation without duplicate counting.
_diamond_class_header = """@protocol DiamondClassRoot
- (void)diamondClassRequirement;
@end
@protocol DiamondClassLeft <DiamondClassRoot>
@end
@protocol DiamondClassRight <DiamondClassRoot>
@end
@protocol DiamondClassLeaf <DiamondClassLeft, DiamondClassRight>
@end
@interface DiamondClassParent : NSObject <DiamondClassLeaf>
@end
@interface DiamondClassChild : DiamondClassParent
@end"""
_diamond_class_model = parse_header_declarations(_diamond_class_header)
assert _header_protocol_is_adopted(
    "DiamondClassChild", "DiamondClassRoot", _diamond_class_model
)
assert _required_protocol_methods(
    "DiamondClassLeaf", _diamond_class_model
) == [
    ("DiamondClassRoot", "- ( void ) diamondClassRequirement")
]
_diamond_class_source = """@implementation DiamondClassParent
- (void)diamondClassRequirement { }
@end
@implementation DiamondClassChild
@end"""
_validate_header_owner_contracts(
    _diamond_class_model,
    ((_diamond_class_source, "protocol", "DiamondClassRoot",
      "DiamondClassChild", "- (void)diamondClassRequirement"),)
)

# Class protocol conformance and implementations are inherited from a superclass.
_superclass_protocol_header = """@protocol SuperclassRequirement
- (void)inheritedRequired;
@end
@interface ProtocolParent : NSObject <SuperclassRequirement>
@end
@interface ProtocolChild : ProtocolParent
@end"""
_superclass_model = parse_header_declarations(_superclass_protocol_header)
assert _class_hierarchy("ProtocolChild", _superclass_model) == [
    "ProtocolChild", "ProtocolParent"
]
assert _header_protocol_is_adopted(
    "ProtocolChild", "SuperclassRequirement", _superclass_model
)
_superclass_implementation = """@implementation ProtocolParent
- (void)inheritedRequired { }
@end
@implementation ProtocolChild
@end"""
_superclass_contract = ((
    _superclass_implementation, "protocol", "SuperclassRequirement",
    "ProtocolChild", "- (void)inheritedRequired"
),)
_validate_header_owner_contracts(_superclass_model, _superclass_contract)

# Parent implementations may live in a different translation unit.
_split_parent_source = """@implementation ProtocolParent
- (void)inheritedRequired { }
@end"""
_split_child_source = """@implementation ProtocolChild
@end"""
_validate_header_owner_contracts(
    _superclass_model,
    ((_split_parent_source + "\n" + _split_child_source, "protocol",
      "SuperclassRequirement", "ProtocolChild", "- (void)inheritedRequired"),)
)

# Category declarations contribute protocol adoption to their base class.
_multi_category_protocol_header = """@protocol MultiCategoryBase
- (void)baseRequirement;
@end
@protocol MultiCategoryChild <MultiCategoryBase>
- (void)childRequirement;
@end
@interface MultiCategoryOwner : NSObject
@end
@interface MultiCategoryOwner (AdoptsChild) <MultiCategoryChild>
@end
@interface MultiCategoryOwner (AdoptsAnother) <NSCopying>
@end"""
_multi_category_model = parse_header_declarations(
    _multi_category_protocol_header
)
assert _header_protocol_is_adopted(
    "MultiCategoryOwner", "MultiCategoryChild", _multi_category_model
)
assert _header_protocol_is_adopted(
    "MultiCategoryOwner", "MultiCategoryBase", _multi_category_model
)
assert _required_protocol_methods(
    "MultiCategoryChild", _multi_category_model
) == [
    ("MultiCategoryChild", "- ( void ) childRequirement"),
    ("MultiCategoryBase", "- ( void ) baseRequirement"),
]

# A class-extension method must be implemented in the primary implementation,
# not merely in a named category.
_extension_method_header = """@interface ExtensionMethodOwner : NSObject
@end
@interface ExtensionMethodOwner ()
- (void)extensionOnlyMethod;
@end"""
_extension_method_model = parse_header_declarations(
    _extension_method_header
)
_extension_method_primary = """@implementation ExtensionMethodOwner
- (void)extensionOnlyMethod { }
@end"""
_validate_header_owner_contracts(
    _extension_method_model,
    ((_extension_method_primary, "interface", "ExtensionMethodOwner",
      "ExtensionMethodOwner", "- (void)extensionOnlyMethod"),)
)
_extension_method_category_only = """@implementation ExtensionMethodOwner (WrongPlace)
- (void)extensionOnlyMethod { }
@end"""
try:
    _validate_header_owner_contracts(
        _extension_method_model,
        ((_extension_method_category_only, "interface", "ExtensionMethodOwner",
          "ExtensionMethodOwner", "- (void)extensionOnlyMethod"),)
    )
except AssertionError:
    pass
else:
    raise AssertionError("class-extension method implemented only in category was accepted")

# A category name on the following line must remain a category, not be
# classified as the primary implementation by primary_implementation_only.
for _newline in ("\n", "\r\n", "\r"):
    _wrapped_category_implementation = (
        "@implementation ExtensionMethodOwner /* split */" + _newline
        + "    (WrongPlace)" + _newline
        + "- (void)extensionOnlyMethod { }" + _newline
        + "@end"
    )
    assert len(_objc_method_definitions(
        _wrapped_category_implementation, "- (void)extensionOnlyMethod",
        "ExtensionMethodOwner"
    )) == 1
    assert _objc_method_definitions(
        _wrapped_category_implementation, "- (void)extensionOnlyMethod",
        "ExtensionMethodOwner", primary_implementation_only=True
    ) == []
    try:
        _validate_header_owner_contracts(
            _extension_method_model,
            ((_wrapped_category_implementation, "interface", "ExtensionMethodOwner",
              "ExtensionMethodOwner", "- (void)extensionOnlyMethod"),)
        )
    except AssertionError:
        pass
    else:
        raise AssertionError(
            "multiline category implementation was mistaken for a class-extension implementation"
        )

# The primary implementation remains selectable when its declaration contains
# comments and is followed by a separate category implementation of the same
# selector; the category must not be counted as a primary implementation.
_wrapped_primary_and_category = """@implementation ExtensionMethodOwner
- (void)extensionOnlyMethod { }
@end
@implementation ExtensionMethodOwner
    /* category marker */
    (OtherCategory)
- (void)extensionOnlyMethod { }
@end"""
assert len(_objc_method_definitions(
    _wrapped_primary_and_category, "- (void)extensionOnlyMethod",
    "ExtensionMethodOwner"
)) == 2
assert len(_objc_method_definitions(
    _wrapped_primary_and_category, "- (void)extensionOnlyMethod",
    "ExtensionMethodOwner", primary_implementation_only=True
)) == 1

# Backslash-newline splicing is applied before Objective-C scope classification.
_spliced_category_implementation = (
    "@implementation SplicedOwner \\" + "\n"
    + "    (SplicedCategory)\n"
    + "- (void)splicedMethod { }\n"
    + "@end"
)
assert len(_objc_method_definitions(
    _spliced_category_implementation, "- (void)splicedMethod",
    "SplicedOwner"
)) == 1
assert _objc_method_definitions(
    _spliced_category_implementation, "- (void)splicedMethod",
    "SplicedOwner", primary_implementation_only=True
) == []

# A subclass override is valid alongside the inherited superclass method.
_overridden_superclass_implementation = """@implementation ProtocolParent
- (void)inheritedRequired { }
@end
@implementation ProtocolChild
- (void)inheritedRequired { }
@end"""
_validate_header_owner_contracts(
    _superclass_model,
    ((_overridden_superclass_implementation, "protocol",
      "SuperclassRequirement", "ProtocolChild", "- (void)inheritedRequired"),)
)

# A protocol forward-declared for a separately imported header is tracked as
# unresolved locally; its requirements cannot be expanded without that header.
_imported_forward_header = """@protocol ImportedOnlyDelegate;
@protocol LocalChildDelegate <ImportedOnlyDelegate>
@end"""
_imported_forward_model = parse_header_declarations(_imported_forward_header)
assert next(
    item for item in _imported_forward_model if item["name"] == "LocalChildDelegate"
)["unresolved_protocol_parents"] == ["ImportedOnlyDelegate"]
assert _required_protocol_methods(
    "LocalChildDelegate", _imported_forward_model
) == []

# Class and category protocol adoption must also resolve to a local definition,
# an explicit forward declaration, or a protocol supplied by the known SDK set.
# Otherwise a misspelled adopted protocol would silently weaken owner checks.
for _unknown_adoption_header in (
    """@interface UnknownAdoptionOwner : NSObject <MisspelledDelegate>
@end""",
    """@interface UnknownCategoryAdoptionOwner : NSObject
@end
@interface UnknownCategoryAdoptionOwner (Adoption) <MissingCategoryDelegate>
@end""",
):
    try:
        parse_header_declarations(_unknown_adoption_header)
    except AssertionError as error:
        assert "undefined adopted protocol" in str(error)
    else:
        raise AssertionError("undefined adopted Objective-C protocol adoption was accepted")

# An explicit forward declaration preserves the supported cross-header case.
assert parse_header_declarations("""@protocol ImportedDelegate;
@interface ForwardAdoptionOwner : NSObject <ImportedDelegate>
@end""")[0]["protocols"] == ["ImportedDelegate"]

# Class inheritance cycles and conflicting superclass declarations are invalid.
for _invalid_class_header in (
    """@interface ClassCycleA : ClassCycleB
@end
@interface ClassCycleB : ClassCycleA
@end""",
    """@interface ConflictingParent : NSObject
@end
@interface ConflictingParent : UIView
@end""",
    """@interface RepeatedPrimary : NSObject
@end
@interface RepeatedPrimary : NSObject
@end""",
    """@interface RepeatedCategory : NSObject
@end
@interface RepeatedCategory (SameName)
@end
@interface RepeatedCategory (SameName)
@end""",
    """@interface CategorySuperclass : NSObject
@end
@interface CategorySuperclass (Invalid) : UIView
@end""",
    """@interface ExtensionSuperclass : NSObject
@end
@interface ExtensionSuperclass () : UIView
@end""",
):
    try:
        _invalid_class_model = parse_header_declarations(_invalid_class_header)
        _class_hierarchy(
            next(item["name"] for item in _invalid_class_model if item["kind"] == "interface"),
            _invalid_class_model,
        )
    except AssertionError:
        pass
    else:
        raise AssertionError("invalid Objective-C class hierarchy was accepted")

# Header comments and physical line splices must not break owner/protocol parsing.
_commented_spliced_header = """@protocol SplicedParent
@end
@interface CommentedSplicedOwner : NSObject /* superclass comment */ \\
    < /* protocol comment */ SplicedParent,
       NSCopying /* trailing comment */ >
@end"""
_commented_spliced_model = parse_header_declarations(_commented_spliced_header)
assert next(
    item for item in _commented_spliced_model
    if item["kind"] == "interface"
)["protocols"] == ["SplicedParent", "NSCopying"]

# Return type, parameter type and class/instance marker are all ABI-significant.
_signature_type_variants = (
    "- (void)typed:(id)value;",
    "- (NSInteger)typed:(id)value;",
    "- (void)typed:(NSString *)value;",
    "+ (void)typed:(id)value;",
)
assert len({
    _canonical_method_signature(item)
    for item in _signature_type_variants
}) == 4

# The owner contract rejects return-type, parameter-type and +/- mismatches.
_type_contract_header = """@interface TypeContractOwner : NSObject
- (void)typed:(id)value;
@end"""
_type_contract_model = parse_header_declarations(_type_contract_header)
for _wrong_type_implementation, _wrong_signature in (
    ("""@implementation TypeContractOwner
- (NSInteger)typed:(id)value { return 0; }
@end""", "- (void)typed:(id)value"),
    ("""@implementation TypeContractOwner
- (void)typed:(NSString *)value { }
@end""", "- (void)typed:(id)value"),
    ("""@implementation TypeContractOwner
+ (void)typed:(id)value { }
@end""", "- (void)typed:(id)value"),
):
    try:
        _validate_header_owner_contracts(
            _type_contract_model,
            ((_wrong_type_implementation, "interface", "TypeContractOwner",
              "TypeContractOwner", _wrong_signature),)
        )
    except AssertionError:
        pass
    else:
        raise AssertionError("method type or +/- mismatch satisfied owner contract")

_duplicate_declaration_header = """@interface DuplicateDeclarationOwner : NSObject
- (void)duplicateMethod;
@end
@interface DuplicateDeclarationOwner (Repeated)
- (void)duplicateMethod;
@end"""
_duplicate_declaration_model = parse_header_declarations(
    _duplicate_declaration_header
)
_duplicate_signatures = [
    signature for owner in _duplicate_declaration_model
    if owner["kind"] == "interface"
    for _, signature in owner["methods"]
]
assert len(_duplicate_signatures) != len(set(_duplicate_signatures))

_two_category_duplicate_source = """@implementation TwoCategoryOwner (First)
- (void)duplicateMethod { }
@end
@implementation TwoCategoryOwner (Second)
- (void)duplicateMethod { }
@end"""
try:
    _validate_header_owner_contracts(
        parse_header_declarations("""@interface TwoCategoryOwner : NSObject
- (void)duplicateMethod;
@end"""),
        ((_two_category_duplicate_source, "interface", "TwoCategoryOwner",
          "TwoCategoryOwner", "- (void)duplicateMethod"),)
    )
except AssertionError:
    pass
else:
    raise AssertionError("duplicate implementations in two categories were accepted")

_duplicate_implementation_source = """@implementation DuplicateImplementationOwner
- (void)duplicateMethod { }
@end
@implementation DuplicateImplementationOwner (Repeated)
- (void)duplicateMethod { }
@end"""

# Repeated declarations across primary/category interfaces must fail a contract.
try:
    _validate_header_owner_contracts(
        _duplicate_declaration_model,
        ((_duplicate_implementation_source, "interface",
          "DuplicateDeclarationOwner", "DuplicateDeclarationOwner",
          "- (void)duplicateMethod"),)
    )
except AssertionError:
    pass
else:
    raise AssertionError("duplicate class/category method declarations were accepted")

try:
    _validate_header_owner_contracts(
        parse_header_declarations("""@interface DuplicateImplementationOwner : NSObject
- (void)duplicateMethod;
@end"""),
        ((_duplicate_implementation_source, "interface",
          "DuplicateImplementationOwner", "DuplicateImplementationOwner",
          "- (void)duplicateMethod"),)
    )
except AssertionError:
    pass
else:
    raise AssertionError("duplicate class/category implementations were accepted")

# Category methods are class-owned and can satisfy a class contract.
_category_method_header = """@interface CategoryMethodOwner : NSObject
@end
@interface CategoryMethodOwner (PublicMethods)
- (void)categoryDeclaredMethod;
@end"""
_category_method_model = parse_header_declarations(_category_method_header)
_category_method_implementation = """@implementation CategoryMethodOwner (PublicMethods)
- (void)categoryDeclaredMethod { }
@end"""
_validate_header_owner_contracts(
    _category_method_model,
    ((_category_method_implementation, "interface", "CategoryMethodOwner",
      "CategoryMethodOwner", "- (void)categoryDeclaredMethod"),)
)

_crossline_attribute_declaration = """- (void)perform:(void (^)(id object, BOOL *stop))block
    NS_SWIFT_NAME(perform(block:))
    API_AVAILABLE(ios(15.0))
    __attribute__((annotate("protected", "method")));
"""
_crossline_attribute_implementation = """- (void)perform:(void (^)(id object, BOOL *stop))block {
    block(nil, NULL);
}"""
assert method_signatures(_crossline_attribute_declaration) == (
    method_signatures(_crossline_attribute_implementation)
)

# Header ownership must be semantic, not just a global signature multiset.
_header_ownership_probe = """@protocol RequiredDelegate <NSObject>
@required
- (void)sharedSelector;
@optional
- (void)optionalSelector;
@end
@interface CorrectOwner : NSObject <RequiredDelegate>
- (void)classOwned;
@end
@interface OtherOwner : NSObject
- (void)otherOwned;
@end"""
_parsed_header_probe = parse_header_declarations(_header_ownership_probe)
assert _header_protocol_is_adopted(
    "CorrectOwner", "RequiredDelegate", _parsed_header_probe
)
assert not _header_protocol_is_adopted(
    "OtherOwner", "RequiredDelegate", _parsed_header_probe
)
assert [
    signature for required, signature in next(
        item for item in _parsed_header_probe
        if item["kind"] == "protocol"
    )["methods"] if required
] == ["- ( void ) sharedSelector"]

# Removing protocol adoption must invalidate the protocol implementation contract.
_header_without_adoption = _header_ownership_probe.replace(
    "<RequiredDelegate>", ""
)
assert not _header_protocol_is_adopted(
    "CorrectOwner", "RequiredDelegate",
    parse_header_declarations(_header_without_adoption)
)

# Moving a declaration to a different @interface must not satisfy its owner.
_header_moved_method = """@interface CorrectOwner : NSObject
@end
@interface OtherOwner : NSObject
- (void)classOwned;
@end"""
_moved_model = parse_header_declarations(_header_moved_method)
assert not any(
    signature == "- ( void ) classOwned"
    for item in _moved_model if item["kind"] == "interface"
    and item["name"] == "CorrectOwner"
    for _, signature in item["methods"]
)

# Identical selectors in two classes remain distinct declarations.
_same_selector_header = """@interface FirstOwner : NSObject
- (void)sharedSelector;
@end
@interface SecondOwner : NSObject
- (void)sharedSelector;
@end"""
_same_selector_model = parse_header_declarations(_same_selector_header)
assert all(
    any(signature == "- ( void ) sharedSelector"
        for _, signature in item["methods"])
    for item in _same_selector_model
)

# A required protocol method changed to optional must fail the production contract.
_optionalized_header = """@protocol RequiredDelegate <NSObject>
@optional
- (void)sharedSelector;
@end
@interface CorrectOwner : NSObject <RequiredDelegate>
@end"""
_optionalized_model = parse_header_declarations(_optionalized_header)
assert not next(
    required for item in _optionalized_model if item["kind"] == "protocol"
    for required, signature in item["methods"]
    if signature == "- ( void ) sharedSelector"
)

for _bad_header in (
    "@end",
    "@interface MissingEnd : NSObject\n",
    "@protocol MissingProtocolEnd <NSObject>\n",
    "@interface Outer : NSObject\n@interface Nested : NSObject\n@end\n@end",
    "@interface EndToken : NSObject\n@endExtra\n",
    "@interface EndSuffix : NSObject\n@end trailing\n",
    "@interface InvalidOptional : NSObject\n@optional\n- (void)method;\n@end",
    "@protocol UnclosedList <NSObject\n@end",
    "@protocol ExtraClose >NSObject<\n@end",
    "@protocol MultipleLists <NSObject> <NSCopying>\n@end",
    "@interface EmptyProtocolEntry : NSObject <NSObject,,NSCopying>\n@end",
):
    try:
        parse_header_declarations(_bad_header)
    except AssertionError:
        pass
    else:
        raise AssertionError(f"malformed header structure was accepted: {_bad_header!r}")

_inherited_protocol_header = """@protocol ParentContract <NSObject>
- (void)inheritedRequired;
@end
@protocol ChildContract <ParentContract>
@end
@interface InheritedOwner : NSObject <ChildContract>
@end"""

_multiline_owner_header = """@protocol ParentLine
<NSObject, NSCopying>
@end
@interface MultilineOwner : NSObject
<ParentLine>
@end"""
_multiline_owner_model = parse_header_declarations(_multiline_owner_header)
assert next(
    item for item in _multiline_owner_model
    if item["kind"] == "interface"
)["protocols"] == ["ParentLine"]

assert _header_protocol_is_adopted(
    "InheritedOwner", "ParentContract",
    parse_header_declarations(_inherited_protocol_header)
)

# A matching selector in an unrelated class must not satisfy the declaring
# class's contract, even though a global signature counter would see one match.
_cross_class_same_selector_probe = """@interface DeclaringOwner : NSObject
- (void)sharedSelector;
@end
@implementation UnrelatedOwner
- (void)sharedSelector { }
@end"""
assert _objc_method_definitions(
    _cross_class_same_selector_probe,
    "- (void)sharedSelector",
    "DeclaringOwner"
) == []
assert len(_objc_method_definitions(
    _cross_class_same_selector_probe,
    "- (void)sharedSelector",
    "UnrelatedOwner"
)) == 1

# Duplicate implementations in separate source files and separate categories
# still belong to the same base class and must be counted together.
_cross_file_category_sources = (
    """@implementation SharedOwner (First)
- (void)sharedSelector { }
@end"""
    + "\n"
    + """@implementation SharedOwner (Second)
- (void)sharedSelector { }
@end"""
)
assert len(_objc_method_definitions(
    _cross_file_category_sources,
    "- (void)sharedSelector",
    "SharedOwner"
)) == 2
assert len(_objc_method_definitions(
    _cross_file_category_sources,
    "- (void)sharedSelector",
    "UnrelatedOwner"
)) == 0


# @protocol(Foo) is an Objective-C expression, not a declaration directive.
# A class-scoped implementation lookup must not mistake it for a new scope.
_protocol_expression_probe = """@implementation ProtocolExpressionOwner
- (void)useProtocol {
    Protocol *value = @protocol(NSObject);
    (void)value;
}
@end"""
assert "Protocol *value" in objc_method(
    _protocol_expression_probe, "- (void)useProtocol",
    class_name="ProtocolExpressionOwner"
)

# Parser self-tests: braces in strings, escaped quotes, character literals,
# and both comment forms must not change the extracted method boundary.
_parser_probe = r'''- (void)probe {
    NSString *text = @"close } open { and escaped quote: \\\"";
    unichar brace = '}';
    unichar quote = '\'';
    NSString *tail = @"ends in escaped slash: \\\\";
    /* comment with unmatched braces: } { */
    // another unmatched brace: }
    if (brace == '}') { NSLog(@"nested { }"); }
}'''
_parser_body = objc_method(_parser_probe, "- (void)probe")
_masked_probe = code_only('''/* fakeSelector */ NSString *s = @"fakeSelector"; // fakeSelector
- (void)realSelector { realSelector(); }''')
_signature_probe = """/* - (void)fake { } */
NSString *s = @"- (void)fake { }";
// - (void)fake { }
- (void)actual { }"""
assert method_signatures(_signature_probe) == ["- ( void ) actual"]

# Unary minus followed by a cast can look like an Objective-C method prefix.
# Method signatures are only valid at top-level brace scope, never in bodies.
_unary_cast_probe = """- (void)actual {
    - (NSInteger)value;
    if (value) {
        - (NSInteger)nestedValue;
    }
}
- (void)nextMethod { }"""
assert method_signatures(_unary_cast_probe) == [
    "- ( void ) actual",
    "- ( void ) nextMethod",
]
_multiline_signature_probe = """- (void)multiLine:(id)value
    title:(NSString *)title;
"""
assert method_signatures(_multiline_signature_probe) == [
    "- ( void ) multiLine : ( id ) value title : ( NSString * ) title"
]

# Availability and Swift-facing declaration attributes are metadata, not
# selector or ABI components. They may be present in headers but absent from
# the implementation body and must not break declaration matching.
_method_attribute_declaration = """- (void)perform:(id)value
    NS_SWIFT_NAME(perform(value:))
    API_AVAILABLE(ios(15.0))
    NS_REFINED_FOR_SWIFT;"""
_method_attribute_implementation = """- (void)perform:(id)value {
    (void)value;
}"""
assert method_signatures(_method_attribute_declaration) == (
    method_signatures(_method_attribute_implementation)
)
# An identifier used as a legal selector label is not an attribute unless
# it has the attribute's actual trailing syntax.
_attribute_named_selector_probe = "- (void)API_AVAILABLE:(id)value;"
assert method_signatures(_attribute_named_selector_probe) == [
    "- ( void ) API_AVAILABLE : ( id ) value"
]
_stacked_method_attribute_declaration = """- (void)perform:(id)value
    NS_DESIGNATED_INITIALIZER
    NS_REQUIRES_SUPER
    NS_SWIFT_NAME(perform(value:))
    API_AVAILABLE(ios(15.0));"""
assert method_signatures(_stacked_method_attribute_declaration) == (
    method_signatures(_method_attribute_implementation)
)
_method_named_like_suffix_attribute = "- (void)NS_UNAVAILABLE;"
assert method_signatures(_method_named_like_suffix_attribute) == [
    "- ( void ) NS_UNAVAILABLE"
]
# Block-local parameter names are not part of an Objective-C method's
# parameter type. Renaming them must not manufacture a protocol conflict.
_block_parameter_names_a = (
    "- (void)consume:(void (^)(id object, NSArray<NSString *> *items))completion"
)
_block_parameter_names_b = (
    "- (void)consume:(void (^)(id value, NSArray<NSString *> *entries))handler"
)
assert _objc_method_selector(_block_parameter_names_a) == "consume:"
assert _objc_method_selector(_block_parameter_names_b) == "consume:"
assert (
    _objc_method_type_signature(_block_parameter_names_a)
    == _objc_method_type_signature(_block_parameter_names_b)
)
_nested_block_names_a = (
    "- (void)consumeNested:(void (^)(void (^handler)(id item), "
    "NSDictionary<NSString *, id<Worker>> *mapping))completion"
)
_nested_block_names_b = (
    "- (void)consumeNested:(void (^)(void (^callback)(id value), "
    "NSDictionary<NSString *, id<Worker>> *objects))completion"
)
_qualified_block_names_a = (
    "- (void)consumeQualified:(void (^)(const id _Nullable object, "
    "unsigned long count))completion"
)
_qualified_block_names_b = (
    "- (void)consumeQualified:(void (^)(const id _Nullable value, "
    "unsigned long length))handler"
)
assert (
    _objc_method_type_signature(_qualified_block_names_a)
    == _objc_method_type_signature(_qualified_block_names_b)
)

_qualified_named_block_a = (
    "- (void)consumeQualifiedBlock:(void (^ _Nullable handler)(id value))completion"
)
_qualified_named_block_b = (
    "- (void)consumeQualifiedBlock:(void (^ _Nullable callback)(id value))completion"
)
assert (
    _objc_method_type_signature(_qualified_named_block_a)
    == _objc_method_type_signature(_qualified_named_block_b)
)

_noescape_named_block_a = (
    "- (void)consumeNoEscape:(void (^ NS_NOESCAPE handler)(id value))completion"
)
_noescape_named_block_b = (
    "- (void)consumeNoEscape:(void (^ NS_NOESCAPE callback)(id value))completion"
)
assert (
    _objc_method_type_signature(_noescape_named_block_a)
    == _objc_method_type_signature(_noescape_named_block_b)
)
_attribute_named_block_a = (
    "- (void)consumeAttributed:(void (^ __attribute__((noescape)) handler)(id value))completion"
)
_attribute_named_block_b = (
    "- (void)consumeAttributed:(void (^ __attribute__((noescape)) callback)(id value))completion"
)
assert (
    _objc_method_type_signature(_attribute_named_block_a)
    == _objc_method_type_signature(_attribute_named_block_b)
)
_weak_named_block_a = (
    "- (void)consumeWeakBlock:(void (^ __weak handler)(id value))completion"
)
_weak_named_block_b = (
    "- (void)consumeWeakBlock:(void (^ __weak callback)(id value))completion"
)
assert (
    _objc_method_type_signature(_weak_named_block_a)
    == _objc_method_type_signature(_weak_named_block_b)
)
_returning_block_a = (
    "- (void)consumeFactory:(void (^ (^)(void))(id value))factory"
)
_returning_block_b = (
    "- (void)consumeFactory:(void (^ (^)(void))(id item))factory"
)
assert (
    _objc_method_type_signature(_returning_block_a)
    == _objc_method_type_signature(_returning_block_b)
)
assert _objc_method_selector(_nested_block_names_a) == "consumeNested:"
assert _objc_method_selector(_nested_block_names_b) == "consumeNested:"
assert (
    _objc_method_type_signature(_nested_block_names_a)
    == _objc_method_type_signature(_nested_block_names_b)
)

_requires_super_declaration = "- (void)mustCallSuper NS_REQUIRES_SUPER;"
_requires_super_implementation = "- (void)mustCallSuper { }"
assert method_signatures(_requires_super_declaration) == (
    method_signatures(_requires_super_implementation)
)

# Malformed method signatures must fail closed instead of silently truncating
# the signature scan and allowing later source checks to continue.
for _malformed_signature in (
    "- (void)broken:(id)value",
    "- (void))broken:(id)value;",
):
    try:
        method_signatures(_malformed_signature)
    except AssertionError:
        pass
    else:
        raise AssertionError("malformed Objective-C method signature was accepted")

# Whitespace between the Objective-C method marker and its type is not
# restricted to horizontal spaces; a physical newline is valid whitespace.
_split_method_marker_probe = """-
    (void)splitMarker { }
"""
assert method_signatures(_split_method_marker_probe) == [
    "- ( void ) splitMarker"
]

# Translation phase 2 removes backslash-newline pairs before Objective-C
# tokenization. The parser must recognize splices in both the method marker
# and selector, while mapping the located body back to its original offset.
_line_spliced_marker_probe = "- \\\n    (void)splitAfterSplice { NSLog(@\"marker\"); }"
assert method_signatures(_line_spliced_marker_probe) == [
    "- ( void ) splitAfterSplice"
]
assert 'NSLog(@"marker");' in objc_method(
    _line_spliced_marker_probe, "- (void)splitAfterSplice"
)

_line_spliced_selector_probe = "- (void)continued\\\nMethod { NSLog(@\"selector\"); }"
assert method_signatures(_line_spliced_selector_probe) == [
    "- ( void ) continuedMethod"
]
assert 'NSLog(@"selector");' in objc_method(
    _line_spliced_selector_probe, "- (void)continuedMethod"
)

# Comments may legally separate Objective-C syntax tokens. Canonical matching
# must treat declarations and definitions identically and still find the body.
_comment_signature_declaration = "- (void)target:(id)value title:(NSString *)title;"
_comment_signature_implementation = """- (void) /* comment after return type */ target:(id)value
    /* comment between selector pieces */ title:(NSString *)title {
    NSLog(@"comment-aware implementation");
}"""
assert method_signatures(_comment_signature_declaration) == method_signatures(_comment_signature_implementation)
assert 'NSLog(@"comment-aware implementation");' in objc_method(
    _comment_signature_implementation, "- (void)target:"
)

# Nested parentheses in block-pointer return types must not break method lookup.
_block_return_probe = "- (void (^)(void))makeHandler { return ^{}; }"
assert method_signatures(_block_return_probe) == [
    "- ( void ( ^ ) ( void ) ) makeHandler"
]
assert "return ^{};" in objc_method(
    _block_return_probe, "- (void (^)(void))makeHandler"
)

# Block-pointer parameters contain nested parentheses too, including commas
# and pointer qualifiers in their inner parameter lists.
_block_parameter_probe = (
    "- (void)perform:(void (^)(id object, BOOL *stop))block { "
    "block(nil, NULL); }"
)
assert method_signatures(_block_parameter_probe) == [
    "- ( void ) perform : ( void ( ^ ) ( id object , BOOL * stop ) ) block"
]
assert "block(nil, NULL);" in objc_method(
    _block_parameter_probe, "- (void)perform:"
)

# Category declarations, properties, and nested Blocks must not be confused
# with implementation bodies. The declaration ends at its semicolon; only
# the category implementation contributes an opening method-body brace.
_category_block_probe = """@interface Widget (Testing)
@property (nonatomic, copy) NSString *title;
@property (nonatomic, copy) void (^handler)(void);
+ (instancetype)widget;
- (void)perform:(void (^)(void))completion;
@end
@implementation Widget (Testing)
- (void)perform:(void (^)(void))completion {
    void (^outer)(void) = ^{
        void (^inner)(void) = ^{
            Widget *value = (Widget *)self;
            (void)value.title;
        };
        inner();
    };
    outer();
    completion();
}
@end"""
_category_signatures = method_signatures(_category_block_probe)
assert _category_signatures == [
    "+ ( instancetype ) widget",
    "- ( void ) perform : ( void ( ^ ) ( void ) ) completion",
    "- ( void ) perform : ( void ( ^ ) ( void ) ) completion",
]
_category_body = objc_method(
    _category_block_probe, "- (void)perform:"
)
assert "void (^inner)(void)" in _category_body
assert "Widget *value = (Widget *)self;" in _category_body
assert "completion();" in _category_body
assert "[self perform:completion];" not in _category_body

# Implementing the same selector in two separate categories is still a
# duplicate implementation. The locator must reject both bodies, rather
# than returning whichever category happened to appear first.
_category_duplicate_probe = """@implementation Widget (First)
- (void)perform:(void (^)(void))completion { completion(); }
@end
@implementation Widget (Second)
- (void)perform:(void (^)(void))completion { completion(); }
@end"""
try:
    objc_method(_category_duplicate_probe, "- (void)perform:")
except AssertionError as error:
    assert "found 2" in str(error)
else:
    raise AssertionError("duplicate category implementations were not rejected")

# A selector invocation inside a nested Block is not a second method body.
_category_invocation_probe = """@implementation Widget (Invocation)
- (void)perform:(void (^)(void))completion {
    void (^nested)(void) = ^{ [self perform:completion]; };
    nested();
}
@end"""
assert "nested();" in objc_method(
    _category_invocation_probe, "- (void)perform:"
)

# The same selector can legitimately be implemented by unrelated classes.
# Class scoping must select the requested implementation while preserving
# duplicate detection across categories belonging to that same class.
_class_scope_probe = """@implementation FirstWidget
- (void)shared { NSLog(@"first implementation"); }
@end
@implementation SecondWidget
- (void)shared { NSLog(@"second implementation"); }
@end"""
assert "first implementation" in objc_method(
    _class_scope_probe, "- (void)shared", class_name="FirstWidget"
)
assert "second implementation" in objc_method(
    _class_scope_probe, "- (void)shared", class_name="SecondWidget"
)


# A class extension is a declaration scope, not an implementation scope.
# Category implementations remain associated with their base class regardless
# of category order, and malformed implementation boundaries fail closed.
_class_extension_probe = """@interface OrderedWidget ()
- (void)shared;
@end
@implementation OrderedWidget (Later)
- (void)shared { NSLog(@"later category"); }
@end
@implementation OrderedWidget (Earlier)
- (void)shared { NSLog(@"earlier category"); }
@end"""
try:
    objc_method(
        _class_extension_probe, "- (void)shared", class_name="OrderedWidget"
    )
except AssertionError as error:
    assert "found 2" in str(error)
else:
    raise AssertionError("same-class categories were not grouped by base class")

_unclosed_implementation_probe = """@implementation BrokenWidget
- (void)shared { }
@implementation FollowingWidget
- (void)shared { }
@end"""
try:
    objc_method(
        _unclosed_implementation_probe, "- (void)shared",
        class_name="BrokenWidget"
    )
except AssertionError as error:
    assert "unterminated Objective-C @implementation" in str(error)
else:
    raise AssertionError("unterminated implementation scope was accepted")

_unmatched_end_probe = """@end
@implementation AfterUnmatchedEnd
- (void)shared { }
@end"""
try:
    objc_method(_unmatched_end_probe, "- (void)shared")
except AssertionError as error:
    assert "unmatched Objective-C @end" in str(error)
else:
    raise AssertionError("unmatched @end was accepted")

_unterminated_interface_probe = """@interface MissingInterfaceEnd
@implementation FollowingImplementation
- (void)shared { }
@end"""
try:
    objc_method(
        _unterminated_interface_probe, "- (void)shared",
        class_name="FollowingImplementation"
    )
except AssertionError as error:
    assert "unterminated Objective-C @interface" in str(error)
else:
    raise AssertionError("unterminated @interface was accepted")

for _newline in ("\n", "\r\n", "\r"):
    _forward_protocol_scope_probe = (
        "@protocol FirstForward," + _newline
        + "    SecondForward;" + _newline
        + "@implementation ForwardProtocolOwner" + _newline
        + "- (void)shared { NSLog(@\"forward\"); }" + _newline
        + "@end"
    )
    assert 'NSLog(@"forward");' in objc_method(
        _forward_protocol_scope_probe, "- (void)shared",
        class_name="ForwardProtocolOwner"
    )

_eof_implementation_probe = """@implementation BrokenAtEOF
- (void)shared { }"""
try:
    objc_method(
        _eof_implementation_probe, "- (void)shared",
        class_name="BrokenAtEOF"
    )
except AssertionError as error:
    assert "unterminated Objective-C @implementation" in str(error)
else:
    raise AssertionError("implementation missing @end at EOF was accepted")
try:
    objc_method(_class_scope_probe, "- (void)shared")
except AssertionError as error:
    assert "found 2" in str(error)
else:
    raise AssertionError("unscoped duplicate selector implementations were not rejected")

# A continued // comment inside a method body must not close the extracted
# body early when its next physical line contains a brace.
_continued_comment_body_probe = r'''- (void)continuedComment {
    // this brace is still comment text \
    }
    NSLog(@"still inside method");
}'''
assert 'NSLog(@"still inside method");' in objc_method(
    _continued_comment_body_probe, "- (void)continuedComment"
)

# C/Objective-C line splicing happens before // comment recognition. A
# continued comment must not leak a fake selector into signature discovery.
_spliced_line_comment_probe = r'''// continued comment \
- (void)fakeSelector { }
- (void)actualSelector { }'''
assert method_signatures(_spliced_line_comment_probe) == ["- ( void ) actualSelector"]
assert "- (void)fakeSelector" not in code_only(_spliced_line_comment_probe)

_spliced_crlf_probe = "// continued CRLF comment \\\r\n- (void)hiddenSelector { }\r\n- (void)visibleSelector { }"
assert method_signatures(_spliced_crlf_probe) == ["- ( void ) visibleSelector"]
assert "- (void)hiddenSelector" not in code_only(_spliced_crlf_probe)

# Translation phase 2 also applies inside comment delimiters. A splice may
# split either delimiter character; all physical newline forms must preserve
# source offsets while the resulting comment is masked as one region.
for _newline in ("\n", "\r\n", "\r"):
    _split_line_comment_probe = (
        "/" + "\\" + _newline + "/ - (void)hiddenLine { }"
        + _newline + "- (void)visibleLine { }"
    )
    assert method_signatures(_split_line_comment_probe) == [
        "- ( void ) visibleLine"
    ]
    assert len(code_only(_split_line_comment_probe)) == len(_split_line_comment_probe)

    _split_block_open_probe = (
        "/" + "\\" + _newline + "* fake { }"
        + _newline + "*" + "\\" + _newline + "/"
        + _newline + "- (void)visibleAfterBlock { }"
    )
    assert method_signatures(_split_block_open_probe) == [
        "- ( void ) visibleAfterBlock"
    ]
    assert len(code_only(_split_block_open_probe)) == len(_split_block_open_probe)

    _split_block_close_probe = (
        "/* fake { } *" + "\\" + _newline + "/"
        + _newline + "- (void)visibleAfterClose { }"
    )
    assert method_signatures(_split_block_close_probe) == [
        "- ( void ) visibleAfterClose"
    ]
    assert len(code_only(_split_block_close_probe)) == len(_split_block_close_probe)

# A lone carriage return is also a valid physical line terminator in source
# text. It must end a // comment and start the next method declaration.
_lone_cr_comment_probe = (
    "// comment ends at CR"
    + "\r"
    + "- (void)visibleAfterCR { }"
    + "\r"
    + "- (void)secondVisibleMethod { }"
)
assert method_signatures(_lone_cr_comment_probe) == [
    "- ( void ) visibleAfterCR",
    "- ( void ) secondVisibleMethod",
]

_lone_cr_block_comment_probe = (
    "/* comment contains CR" + "\r" + "still a comment */"
    + "\r"
    + "- (void)afterCRBlockComment { }"
)
assert method_signatures(_lone_cr_block_comment_probe) == [
    "- ( void ) afterCRBlockComment"
]
_escaped_mask_source = r'''NSString *s = @"escaped \"quote\" and hiddenToken";'''
_escaped_mask_probe = code_only(_escaped_mask_source)
for _malformed_source in (
    "/* unterminated block comment",
    'NSString *value = @"unterminated string',
    "unichar quote = 'unterminated character",
):
    try:
        code_only(_malformed_source)
    except ValueError as error:
        assert "unterminated Objective-C" in str(error)
    else:
        raise AssertionError("unterminated Objective-C lexical region was accepted")
assert "hiddenToken" not in _escaped_mask_probe
assert len(_escaped_mask_probe) == len(_escaped_mask_source)

# Translation phase 2 removes the final backslash in a run before interpreting
# escapes in a string/character literal. Even and odd runs must therefore
# leave different quote-parity states after the splice.
for _newline in ("\n", "\r\n", "\r"):
    _two_slash_string = (
        'NSString *s = @"prefix ' + "\\" * 2 + _newline
        + '" - (void)hiddenInString { }";' + _newline
        + "- (void)visibleAfterString { }"
    )
    assert method_signatures(_two_slash_string) == [
        "- ( void ) visibleAfterString"
    ]
    assert len(code_only(_two_slash_string)) == len(_two_slash_string)

    _three_slash_string = (
        'NSString *s = @"prefix ' + "\\" * 3 + _newline
        + '";' + _newline + "- (void)visibleAfterOddRun { }"
    )
    assert method_signatures(_three_slash_string) == [
        "- ( void ) visibleAfterOddRun"
    ]
    assert len(code_only(_three_slash_string)) == len(_three_slash_string)

    _two_slash_character = (
        "int value = '" + "\\" * 2 + _newline
        + "' - (void)hiddenInCharacter ';" + _newline
        + "- (void)visibleAfterCharacter { }"
    )
    assert method_signatures(_two_slash_character) == [
        "- ( void ) visibleAfterCharacter"
    ]
    assert len(code_only(_two_slash_character)) == len(_two_slash_character)

assert "fakeSelector" not in _masked_probe
assert "realSelector" in _masked_probe
assert len(_masked_probe) == len('''/* fakeSelector */ NSString *s = @"fakeSelector"; // fakeSelector
- (void)realSelector { realSelector(); }''')
assert 'if (brace == \'}\') { NSLog' in _parser_body
assert 'comment with unmatched braces' in _parser_body
assert "unichar quote" in _parser_body
assert "ends in escaped slash" in _parser_body

# A fake method signature in a comment or literal must not shadow the real one.
_shadow_probe = r'''/* - (void)target { fake } */
NSString *text = @"- (void)target { not a method }";
- (void)target {
    NSLog(@"real method");
}'''
_shadow_body = objc_method(_shadow_probe, "- (void)target")
assert 'NSLog(@"real method");' in _shadow_body
assert "fake" not in _shadow_body

# Method declarations must be skipped when locating the implementation body.
_declaration_probe = """- (void)sample:(id)value;
- (void)sample:(id)value {
    NSLog(@"implementation");
}"""
assert 'NSLog(@"implementation");' in objc_method(_declaration_probe, "- (void)sample:")

# Parameter names in declarations and implementations are independent.
# Match both directions while retaining exact selector and parameter types.
_parameter_name_left = """@implementation ParameterNameOwner
- (void)acceptValue:(id)object { }
@end"""
_parameter_name_right = """@implementation ParameterNameOwner
- (void)acceptValue:(id)value { }
@end"""
assert len(_objc_method_definitions(
    _parameter_name_left, "- (void)acceptValue:(id)value", "ParameterNameOwner"
)) == 1
assert len(_objc_method_definitions(
    _parameter_name_right, "- (void)acceptValue:(id)object", "ParameterNameOwner"
)) == 1

# Every selector component and parameter type remains significant.
_multi_parameter_name_probe = """@implementation MultiParameterNameOwner
- (BOOL)moveItem:(id)object toIndex:(NSUInteger)destination animated:(BOOL)shouldAnimate { }
@end"""
assert len(_objc_method_definitions(
    _multi_parameter_name_probe,
    "- (BOOL)moveItem:(id)value toIndex:(NSUInteger)index animated:(BOOL)animated",
    "MultiParameterNameOwner",
)) == 1
assert not _objc_method_definitions(
    _multi_parameter_name_probe,
    "- (BOOL)moveItem:(NSString *)value toIndex:(NSUInteger)index animated:(BOOL)animated",
    "MultiParameterNameOwner",
)
assert not _objc_method_definitions(
    _multi_parameter_name_probe,
    "- (BOOL)moveItem:(id)value toIndex:(NSUInteger)index animated:(NSInteger)animated",
    "MultiParameterNameOwner",
)
# The final parameter's type must remain significant too.
assert not _objc_method_definitions(
    _multi_parameter_name_probe,
    "- (BOOL)moveItem:(id)value toIndex:(NSUInteger)index animated:(NSUInteger)animated",
    "MultiParameterNameOwner",
)

# Nested block parameter types are preserved while their outer argument name
# may differ between the declaration and implementation.
_block_parameter_name_probe = """@implementation BlockParameterNameOwner
- (void)perform:(void (^)(id<Worker>, NSArray<NSString *> *))handler { }
@end"""
assert len(_objc_method_definitions(
    _block_parameter_name_probe,
    "- (void)perform:(void (^)(id<Worker>, NSArray<NSString *> *))completion",
    "BlockParameterNameOwner",
)) == 1

# A requested selector prefix must resolve to exactly one implementation;
# duplicate bodies must not silently make the parser inspect only the first.
_duplicate_probe = """- (void)target { NSLog(@\"first\"); }
- (void)target { NSLog(@\"second\"); }"""
_prefix_probe = """- (void)targetExtra { NSLog(@\"wrong\"); }
- (void)target { NSLog(@\"right\"); }"""
assert 'NSLog(@"right");' in objc_method(_prefix_probe, "- (void)target")
try:
    objc_method(_duplicate_probe, "- (void)target")
except AssertionError as error:
    assert "found 2" in str(error)
else:
    raise AssertionError("duplicate Objective-C implementations were not rejected")

# Complex declarators must remain inside their parameter's balanced type
# parentheses. In particular, nested blocks, block return values, generic
# arguments, protocol-qualified objects, and parameter attributes must never
# be consumed as additional Objective-C selector pieces.
_complex_block_method_probes = (
    (
        "- (void)perform:(NS_NOESCAPE void (^)(id<Worker>, "
        "NSArray<NSString *> *))completion",
        "perform:",
    ),
    (
        "- (void)performNested:(void (^)(void (^)(id<Worker>), "
        "NSDictionary<NSString *, id<Worker>> *))completion",
        "performNested:",
    ),
    (
        "- (void)consumeFactory:(NSString * (^)(void (^)(id<Worker>)))factory",
        "consumeFactory:",
    ),
    (
        "- (void)consumeQualified:(const __kindof NSObject * _Nullable)object",
        "consumeQualified:",
    ),
    (
        "- (void)consumeAttributed:(NS_NOESCAPE void (^)(void))completion",
        "consumeAttributed:",
    ),
    (
        "- (void)performGNU:(__attribute__((noescape)) void "
        "(^)(id<Worker>))completion",
        "performGNU:",
    ),
    (
        "- (void)consumeQualifiedAttribute:(__attribute__((ns_consumed)) "
        "id<Worker>)object",
        "consumeQualifiedAttribute:",
    ),
)
for _complex_signature, _expected_selector in _complex_block_method_probes:
    assert _objc_method_selector(_complex_signature) == _expected_selector
    _method_kind, _return_type, _parameter_types = (
        _objc_method_type_signature(_complex_signature)
    )
    assert _method_kind == "-"
    assert _return_type
    assert len(_parameter_types) == 1

# NS_NOESCAPE and nested block/generic tokens belong to the parameter type,
# not to the method selector. The method-level Swift name is stripped before
# selector comparison and cannot become a phantom selector component.
_noescape_signature = _complex_block_method_probes[0][0]
_noescape_types = _objc_method_type_signature(_noescape_signature)[2][0]
assert "NS_NOESCAPE" in _noescape_types
assert "Worker" in _noescape_types and "NSString" in _noescape_types
_swift_named_method = (
    "- (void)perform:(void (^)(void))completion "
    "NS_SWIFT_NAME(perform(completion:))"
)
assert _objc_method_selector(
    _canonical_method_signature(_swift_named_method)
) == "perform:"

# Whitespace and all supported physical newline forms are irrelevant to
# selector extraction, including line breaks inside nested block types.
for _newline in ("\n", "\r\n", "\r"):
    _multiline_block_signature = (
        "- (void)performNested:(void (^)(void (^)(id<Worker>),"
        + _newline
        + "NSDictionary<NSString *, id<Worker>> *))completion"
    )
    assert _objc_method_selector(_multiline_block_signature) == "performNested:"
    assert len(_objc_method_type_signature(_multiline_block_signature)[2]) == 1

# The previous compiler failure came from using UIWindowScene.keyWindow while
# targeting iOS 14. The new implementation must not repeat that mistake.
assert "scene.keyWindow" not in core_code
assert "UIWindowScene.keyWindow" not in core_code

# The privacy-only setter must write its backing ivar directly. Assigning
# self.privacyOnly here would recursively invoke the same setter at runtime.
privacy_setter = objc_method(ui, "- (void)setPrivacyOnly:")
assert "_privacyOnly = privacyOnly;" in privacy_setter
assert "self.privacyOnly = privacyOnly;" not in privacy_setter

# Scene ownership and lifecycle.
for selector in (
    "sceneDidActivate:",
    "sceneWillDeactivate:",
    "sceneDidEnterBackground:",
    "sceneDidDisconnect:",
):
    assert selector in core_code, f"missing scene lifecycle handler: {selector}"
assert "NSMapTable<UIWindowScene *, ProtectedAppSceneSession *>" in core_code
assert "NSHashTable<UIWindow *>" in core_code
assert "UIWindowDidBecomeVisibleNotification" in core_code
assert "windowDidBecomeVisible:" in core_code
assert "windowDidBecomeKey:" in core_code
assert "UIWindowDidBecomeKeyNotification" in core_code
assert "keyApplicationWindow" in core_code
assert "[keyWindow makeKeyAndVisible]" in core_code
assert "window.hidden = hidden;" in core_code
internal_visibility_setter = objc_method(core, "- (void)setWindow:")
assert "PAInternalVisibilityMutationKey" in internal_visibility_setter
assert "window.hidden = hidden;" in internal_visibility_setter
assert "@try" in internal_visibility_setter and "@finally" in internal_visibility_setter
assert "unsignedIntegerValue" in internal_visibility_setter
assert "@(mutationDepth + 1)" in internal_visibility_setter
assert "if (mutationDepth > 0)" in internal_visibility_setter
assert "@(mutationDepth)" in internal_visibility_setter
assert "selector(setHidden:)" in core_code
assert "class_addMethod(UIWindow.class, @selector(setHidden:)" in core_code
install = objc_method(core, "+ (void)install")
assert "method_getImplementation(inheritedHidden)" in install
assert "method_getTypeEncoding(inheritedHidden)" in install
assert install.index("class_addMethod(UIWindow.class") < install.index("method_exchangeImplementations(hiddenOriginal, hiddenReplacement)")
assert "class_addMethod(UIWindow.class, @selector(makeKeyAndVisible)" in code_only(install)
assert "method_getImplementation(inheritedMakeKeyAndVisible)" in install
assert "method_getTypeEncoding(inheritedMakeKeyAndVisible)" in install
assert install.index("class_addMethod(UIWindow.class, @selector(makeKeyAndVisible)") < install.index("method_exchangeImplementations(original, replacement)")
assert "pa_protected_setHidden:" in core_code
assert "PAInternalVisibilityMutationKey" in core_code
assert "recordRequestedVisibility:hidden" in core_code
assert "hiddenForPrivacyGate" in core_code
assert "visibilityToRestore" in core_code
assert "weakToStrongObjectsMapTable" in core_code
cover = objc_method(core, "- (void)coverSession:")
assert "if (![session.visibilityToRestore objectForKey:window])" in cover
assert "[session.visibilityToRestore setObject:@(!window.hidden) forKey:window]" in cover
assert "[self setWindow:window hiddenForPrivacyGate:YES]" in cover
visibility_hook = objc_method(core, "- (void)pa_protected_setHidden:")
assert "PAOverlayWindowKey" in visibility_hook
assert "PAInternalVisibilityMutationKey" in visibility_hook
assert "prepareApplicationWindowForUnhide:self" in visibility_hook
assert visibility_hook.index("prepareApplicationWindowForUnhide:self") < visibility_hook.index("recordRequestedVisibility:hidden forWindow:self")
assert "recordRequestedVisibility:hidden forWindow:self" in visibility_hook
assert "[self pa_protected_setHidden:covered ? YES : hidden]" in visibility_hook
unhide_preflight = objc_method(core, "- (BOOL)prepareApplicationWindowForUnhide:")
assert "UIWindowLevelNormal" in unhide_preflight
assert "session.visibilityToRestore setObject:@YES forKey:window" in unhide_preflight
assert "if (window.isKeyWindow) session.keyApplicationWindow = window;" in unhide_preflight
assert "window.isKeyWindow || !session.keyApplicationWindow" not in unhide_preflight
assert "[self coverSession:session];" in unhide_preflight
assert "session.requiresPasscode = YES;" in unhide_preflight
make_key_hook = objc_method(core, "- (void)pa_protected_makeKeyAndVisible")
assert "prepareApplicationWindowForMakeKeyAndVisible:self" in make_key_hook
assert make_key_hook.index("prepareApplicationWindowForMakeKeyAndVisible:self") < make_key_hook.rindex("[self pa_protected_makeKeyAndVisible]")
assert make_key_hook.rindex("[self pa_protected_makeKeyAndVisible]") < make_key_hook.rindex("[coordinator handleApplicationWindow:self]")
assert "if ([coordinator prepareApplicationWindowForMakeKeyAndVisible:self]) {" in make_key_hook
assert "pa_protected_makeKeyAndVisible" in make_key_hook
assert make_key_hook.index("[self pa_protected_makeKeyAndVisible]") < make_key_hook.index("handleApplicationWindow:self")
assert "PAOverlayWindowKey" in make_key_hook
assert visibility_hook.index("recordRequestedVisibility:hidden forWindow:self") < visibility_hook.index("[self pa_protected_setHidden:covered ? YES : hidden]")
visibility_record = objc_method(core, "- (BOOL)recordRequestedVisibility:")
assert "[session.visibilityToRestore setObject:@(!hidden) forKey:window]" in visibility_record
assert "[session.applicationWindows containsObject:window]" in visibility_record
assert "[session.visibilityToRestore objectForKey:window]" in visibility_record
assert "return YES;" in visibility_record
release = objc_method(core, "- (void)releaseSession:")
assert "[[session.visibilityToRestore objectForKey:window] boolValue]" in release
assert "BOOL shouldBeVisible = [[session.visibilityToRestore objectForKey:window] boolValue];" in release
assert "[self setWindow:window hiddenForPrivacyGate:!shouldBeVisible]" in release
assert "[session.visibilityToRestore removeAllObjects];" in release
assert "(!session.scene && window.windowScene != nil)" in release
# Key-window handoff must hide the overlay, restore only same-session windows,
# clear the snapshot before re-keying, and never key a window that was meant
# to remain hidden.
assert release.index("session.lockWindow.hidden = YES;") < release.index("for (UIWindow *window in windows)")
assert release.index("[self setWindow:window hiddenForPrivacyGate:!shouldBeVisible]") < release.index("[session.visibilityToRestore removeAllObjects];")
assert release.index("[session.visibilityToRestore removeAllObjects];") < release.index("[keyWindow makeKeyAndVisible]")
assert "![session.applicationWindows containsObject:keyWindow]" in release
assert "![[session.visibilityToRestore objectForKey:keyWindow] boolValue]" in release
assert "(session.scene && keyWindow.windowScene != session.scene)" in release
assert "(!session.scene && keyWindow.windowScene != nil)" in release
# Sessions are isolated by UIWindowScene; their scene keys are retained until
# explicit disconnection, while app-window and remembered-key references are weak.
assert "_sceneSessions = [NSMapTable strongToStrongObjectsMapTable];" in core_code
assert "@property (nonatomic, weak) UIWindowScene *scene;" in core_code
assert "@property (nonatomic, weak) UIWindow *keyApplicationWindow;" in core_code
assert "_applicationWindows = [NSHashTable weakObjectsHashTable];" in core_code
assert "_visibilityToRestore = [NSMapTable weakToStrongObjectsMapTable];" in core_code
disconnect = objc_method(core, "- (void)sceneDidDisconnect:")
assert "[self.sceneSessions removeObjectForKey:scene]" in disconnect
assert disconnect.index("lockWindow.hidden = YES;") < disconnect.index("lockWindow.rootViewController = nil;")
assert disconnect.index("lockWindow.rootViewController = nil;") < disconnect.index("session.lockWindow = nil;")
assert disconnect.index("session.lockViewController = nil;") < disconnect.index("[self.sceneSessions removeObjectForKey:scene]")
# A hook cannot guarantee compatibility with arbitrary later swizzles or
# subclasses that bypass super; keep those limitations explicit.
assert "method_exchangeImplementations" in code_only(install)
assert "completely replaces makeKeyAndVisible:" in core
assert "cannot guarantee zero-frame exposure" in core
prepare_window = objc_method(core, "- (BOOL)prepareApplicationWindowForMakeKeyAndVisible:")
assert "session.visibilityToRestore setObject:@YES forKey:window" in prepare_window
assert "session.keyApplicationWindow = window;" in prepare_window
assert "[self handleApplicationWindow:window];" in prepare_window
assert "return YES;" in prepare_window
assert "session.privacyOnly" in prepare_window
assert "|| !window.rootViewController" not in prepare_window
assert "if (window.rootViewController)" in prepare_window
assert "Some apps make a window visible before assigning its root controller." in prepare_window
assert "[self coverSession:session];" in prepare_window
assert "session.requiresPasscode = YES;" in prepare_window
assert "if (!window) return;" in objc_method(core, "- (void)handleApplicationWindow:")
assert "if (![NSThread isMainThread])" in objc_method(core, "- (void)handleApplicationWindow:")
assert "if (!window.hidden && window.rootViewController" not in objc_method(core, "- (void)sceneDidActivate:")
assert "objc_setAssociatedObject(lockWindow" in core_code
assert "PAOverlayWindowKey" in core_code
assert "UIWindowDidBecomeVisibleNotification" in core_code
key_notification = objc_method(core, "- (void)windowDidBecomeKey:")
assert "PAOverlayWindowKey" in key_notification
assert "[session.applicationWindows containsObject:window]" in key_notification
assert "window.isKeyWindow" in key_notification
assert "session.keyApplicationWindow = window;" in key_notification
visible_notification = objc_method(core, "- (void)windowDidBecomeVisible:")
assert "handleApplicationWindow:window" in visible_notification
assert "window.hidden" in visible_notification
assert "PAOverlayWindowKey" in visible_notification
assert "A UIWindow subclass that completely replaces makeKeyAndVisible:" in core
assert "cannot guarantee zero-frame exposure" in core
assert "[session.lockViewController clearEntry]" in core_code

# Fail-closed coverage: app windows are hidden before the overlay is created.
# If UIWindow allocation fails, the early return must not undo that protection.
present_lock = objc_method(core, "- (void)presentLockWindowForSession:")
assert "if (!lockWindow) return;" in present_lock
assert "lockWindow.rootViewController = controller;" in present_lock
assert "objc_setAssociatedObject(lockWindow, &PAOverlayWindowKey, @YES" in present_lock
assert "session.lockWindow = lockWindow;" in present_lock
assert "session.lockViewController = controller;" in present_lock
assert "session.lockWindow.hidden = NO;" in present_lock
assert "[session.lockWindow makeKeyAndVisible];" in present_lock
assert present_lock.index("lockWindow.rootViewController = controller;") < present_lock.index("session.lockWindow = lockWindow;")
assert present_lock.index("session.lockWindow.hidden = NO;") < present_lock.index("[session.lockWindow makeKeyAndVisible];")
assert "for (UIWindow *window in session.applicationWindows.allObjects)" in cover
assert cover.index("[self setWindow:window hiddenForPrivacyGate:YES]") < cover.index("[self presentLockWindowForSession:session]")

# releaseSession iterates a stable strong snapshot, not the mutable weak hash
# table, and restores only windows that belong to this exact scene/session.
assert "NSArray<UIWindow *> *windows = session.applicationWindows.allObjects;" in release
assert release.count("for (UIWindow *window in windows)") == 2
assert "for (UIWindow *window in session.applicationWindows)" not in release
assert "if (session.scene && window.windowScene != session.scene) continue;" in release
assert "if (!session.scene && window.windowScene != nil) continue;" in release
assert release.index("NSArray<UIWindow *> *windows = session.applicationWindows.allObjects;") < release.index("for (UIWindow *window in windows)")

# Persist passcode, failure count, and lockout deadline as one defaults
# dictionary write. Timeout remains a separate validated scalar setting.
save_state = objc_method(core, "- (void)saveStoredState")
for stored_key in ('stored[@"passcode"]', 'stored[@"failedAttempts"]', 'stored[@"lockoutEndTime"]'):
    assert stored_key in save_state
assert save_state.count("[defaults setObject:stored forKey:PAStoredStateKey];") == 1
assert save_state.index('stored[@"passcode"]') < save_state.index("[defaults setObject:stored forKey:PAStoredStateKey];")
assert save_state.index('stored[@"failedAttempts"]') < save_state.index("[defaults setObject:stored forKey:PAStoredStateKey];")
assert save_state.index('stored[@"lockoutEndTime"]') < save_state.index("[defaults setObject:stored forKey:PAStoredStateKey];")
change_timeout = objc_method(core, "- (void)showChangeTimeoutForSession:")
assert "if (!strongSelf || !strongSession || !strongAlert || [strongSelf isLockedOut] ||" in change_timeout
assert "if (isfinite(value) && value >= 1.0 && value <= PAMaximumTimeout)" in change_timeout
assert change_timeout.index("if (isfinite(value)") < change_timeout.index("strongSelf.timeoutInterval = value;")
assert change_timeout.index("strongSelf.timeoutInterval = value;") < change_timeout.index("setDouble:value forKey:PATimeoutKey")
assert "strongSelf.failedAttempts = 0;" not in change_timeout
assert "strongSelf.lockoutEndDate = nil;" not in change_timeout

# Passcode compatibility and bounded lockout.
load_state = objc_method(core, "- (void)loadStoredState")
assert '@"com.tien0246.ProtectedApp"' in core
assert "BOOL validSavedPasscode = [self isValidPasscode:savedPasscode];" in core_code
assert "self.passcode = validSavedPasscode ? savedPasscode : @" in code_only(load_state)
assert '@"0000"' in load_state
assert "self.failedAttempts >= 5" in core_code
assert "PAMaximumLockout" in core_code
assert "PAMaximumTimeout" in core_code

# Lockout state must survive process restarts and remain consistent across scenes.
assert "id lockout = stored[" in code_only(load_state)
assert 'stored[@"lockoutEndTime"]' in load_state
assert "[lockout isKindOfClass:NSDate.class]" in core_code
assert "[lockout isKindOfClass:NSNumber.class]" in core_code
assert "isfinite(timestamp) && timestamp > 0" in core_code
assert "isfinite(remaining) && remaining > 0" in core_code
assert "MIN(remaining, PAMaximumLockout)" in core_code
assert 'stored[' in code_only(save_state) and 'stored[@"lockoutEndTime"]' in save_state
assert "for (ProtectedAppSceneSession *session in self.sceneSessions.objectEnumerator)" in core_code
assert "if (self.legacySession)" in core_code
assert "[self coverAllSessionsForLockout]" in core_code
assert "if (session.lockViewController.presentedViewController)" in core_code
assert "if (self.legacySession.lockViewController.presentedViewController)" in core_code
assert "dismissViewControllerAnimated:NO completion:nil" in core_code
assert "if ([self isLockedOut] || ![self canPresentInSession:session controller:session.lockViewController]) return;" in core_code
assert "if (!strongSelf || !strongSession || !strongAlert || [strongSelf isLockedOut] ||" in core_code
assert core_code.count("canPresentInSession:session controller:session.lockViewController") == 2
assert "self.failedAttempts = 0;" in core_code
assert "self.lockoutEndDate = nil;" in core_code
assert "60.0 * pow(2.0, exponent)" in core_code
assert "MIN(PAMaximumLockout" in core_code

# Every visible lock screen receives the same absolute lockout deadline.
assert "[session.lockViewController setLockoutUntil:[self isLockedOut] ? self.lockoutEndDate : nil];" in core_code
assert "self.lockoutDate = date;" in ui_code
assert "scheduledTimerWithTimeInterval:1.0 repeats:YES" in ui_code
assert "[self.countdownTimer invalidate]" in ui_code
assert "[self setKeypadEnabled:NO]" in ui_code
assert "NSUserDefaults.standardUserDefaults" in core_code
assert '[storedAttempts isKindOfClass:NSNumber.class]' in core_code
assert '[existingState isKindOfClass:NSDictionary.class]' in core_code
assert "if (![current isEqualToString:strongSelf.passcode])" in core_code
assert "if (![strongSelf isValidPasscode:next])" in core_code
assert "if (![next isEqualToString:confirm])" in core_code
assert "dispatch_async(dispatch_get_main_queue()" in core_code
assert "[presented dismissViewControllerAnimated:NO completion:presentMessage]" in core_code
assert "- (BOOL)canPresentInSession:(ProtectedAppSceneSession *)session controller:(ProtectedAppLockViewController *)controller" in core_code
assert "session.lockWindow.hidden" in core_code
assert "controller.viewIfLoaded.window != session.lockWindow" in core_code
assert "session.scene.activationState != UISceneActivationStateForegroundActive" in core_code
assert core_code.count("canPresentInSession:session controller:controller") == 3

# Settings and alert action handlers must not create ownership cycles.
# The coordinator/session/controller/alert graph is long-lived while a scene is
# active; action blocks therefore capture sessions and their alert weakly, then
# promote them only while the action is executing.
settings_menu = objc_method(core, "- (void)lockViewControllerDidRequestSettings:")
assert "__weak typeof(self) weakSelf = self;" in settings_menu
assert "__weak typeof(session) weakSession = session;" in settings_menu
assert settings_menu.count("ProtectedAppCoordinator *strongSelf = weakSelf;") == 2
assert settings_menu.count("ProtectedAppSceneSession *strongSession = weakSession;") == 2
assert "[strongSelf showChangePasscodeForSession:strongSession]" in settings_menu
assert "[strongSelf showChangeTimeoutForSession:strongSession]" in settings_menu
assert "[self showChangePasscodeForSession:strongSession]" not in settings_menu
assert "[self showChangeTimeoutForSession:strongSession]" not in settings_menu
assert 'message:@"设置 / Settings"' in settings_menu
assert 'alertControllerWithTitle:@"ProtectedAPP YikeShu中英文版密码锁"' in settings_menu
assert 'alertControllerWithTitle:@"ProtectedApp"' not in settings_menu
assert 'actionWithTitle:@"修改密码 / Change Passcode"' in settings_menu
assert 'actionWithTitle:@"修改超时 / Change Timeout"' in settings_menu
assert 'actionWithTitle:@"取消 / Cancel"' in settings_menu

assert "static void PAConfigureOpaqueAlertTextField(UITextField *field, NSString *placeholder)" in core
assert "field.backgroundColor = [UIColor colorWithRed:0.075 green:0.090 blue:0.140 alpha:1.0];" in core
assert "field.opaque = YES;" in core
assert "field.textColor = UIColor.whiteColor;" in core
assert "field.attributedPlaceholder" in core
assert "PAConfigureOpaqueAlertTextField(field, placeholder);" in objc_method(core, "- (void)showChangePasscodeForSession:")
assert "PAConfigureOpaqueAlertTextField(field, placeholder);" in objc_method(core, "- (void)showChangeTimeoutForSession:")

change_passcode = objc_method(core, "- (void)showChangePasscodeForSession:")
for localized_text in (
    'alertControllerWithTitle:@"修改密码 / Change Passcode"',
    '@"当前密码 / Current Passcode"',
    '@"新密码 / New Passcode"',
    '@"确认新密码 / Confirm New Passcode"',
    'actionWithTitle:@"取消 / Cancel"',
    'actionWithTitle:@"修改 / Change"',
    '@"当前密码错误 / Incorrect Current Passcode"',
    '@"新密码无效 / Invalid New Passcode"',
    '@"两次密码不一致 / Passcodes Do Not Match"',
    '@"修改成功 / Success"',
):
    assert localized_text in change_passcode, f"missing bilingual passcode UI text: {localized_text}"
assert "__weak typeof(session) weakSession = session;" in change_passcode
assert "__weak UIAlertController *weakAlert = alert;" in change_passcode
assert "ProtectedAppSceneSession *strongSession = weakSession;" in change_passcode
assert "UIAlertController *strongAlert = weakAlert;" in change_passcode
assert "strongAlert.textFields[0].text" in change_passcode
assert "strongAlert.textFields[1].text" in change_passcode
assert "strongAlert.textFields[2].text" in change_passcode
assert "alert.textFields[" not in change_passcode
assert "[strongSelf canPresentInSession:strongSession controller:strongSession.lockViewController]" in change_passcode
assert "[strongSelf showMessage:@" in change_passcode

change_timeout = objc_method(core, "- (void)showChangeTimeoutForSession:")
for localized_text in (
    'alertControllerWithTitle:@"修改超时 / Change Timeout"',
    '@"当前：%.0f秒 / Current: %.0f seconds"',
    'actionWithTitle:@"取消 / Cancel"',
    'actionWithTitle:@"保存 / Save"',
    '@"设置成功 / Success"',
    '@"超时时间无效 / Invalid Timeout"',
):
    assert localized_text in change_timeout, f"missing bilingual timeout UI text: {localized_text}"
assert "__weak typeof(session) weakSession = session;" in change_timeout
assert "__weak UIAlertController *weakAlert = alert;" in change_timeout
assert "ProtectedAppSceneSession *strongSession = weakSession;" in change_timeout
assert "UIAlertController *strongAlert = weakAlert;" in change_timeout
assert "strongAlert.textFields.firstObject.text" in change_timeout
assert "alert.textFields.firstObject.text" not in change_timeout
assert "[strongSelf canPresentInSession:strongSession controller:strongSession.lockViewController]" in change_timeout

# Scene deactivation invalidates transient UI and pending keypad submissions;
# disconnect additionally tears down the overlay and severs controller links.
for signature in ("- (void)sceneWillDeactivate:", "- (void)sceneDidEnterBackground:"):
    body = objc_method(core, signature)
    assert "presentedViewController" in body
    assert "dismissViewControllerAnimated:NO completion:nil" in body
    assert "[session.lockViewController clearEntry]" in body
disconnect = objc_method(core, "- (void)sceneDidDisconnect:")
assert "[session.lockViewController clearEntry]" in disconnect
assert "[session.lockViewController stopCountdown]" in disconnect
assert "lockWindow.rootViewController = nil;" in disconnect
assert "lockController.delegate = nil;" in disconnect
assert "session.lockWindow = nil;" in disconnect
assert "session.lockViewController = nil;" in disconnect
assert "[self.sceneSessions removeObjectForKey:scene]" in disconnect

# Delayed presentation callbacks revalidate the exact live session, controller,
# window and active scene before presenting any settings or status alert.
can_present = objc_method(core, "- (BOOL)canPresentInSession:")
assert "controller != session.lockViewController" in can_present
assert "controller.viewIfLoaded.window != session.lockWindow" in can_present
assert "session.scene.activationState != UISceneActivationStateForegroundActive" in can_present
assert "controller.presentedViewController" in objc_method(core, "- (void)showMessage:")

# Keypad input is serialized while a four-digit submission is pending.
# All keys (including delete) are disabled before the delayed delegate callback;
# clearing the entry invalidates any queued callback by advancing the generation.
tap = objc_method(ui, "- (void)keyButtonTapped:")
assert "if (self.lockoutDate && [self.lockoutDate timeIntervalSinceNow] > 0) return;" in tap
assert "if (digit.length != 1 || self.enteredCode.length >= 4) return;" in tap
assert tap.index("[self setKeypadEnabled:NO]") < tap.index("dispatch_after(")
assert "NSUInteger generation = ++self.submissionGeneration;" in tap
assert "strongSelf.submissionGeneration != generation" in tap
assert "[strongSelf.delegate lockViewController:strongSelf didSubmitPasscode:submitted];" in tap
assert "button.enabled = enabled" in objc_method(ui, "- (void)setKeypadEnabled:")
clear_entry = objc_method(ui, "- (void)clearEntry")
assert "self.submissionGeneration++;" in clear_entry
assert '[self.enteredCode setString:@""]' in clear_entry
assert "[self updateDots]" in clear_entry
assert "[self setKeypadEnabled:!(self.lockoutDate && [self.lockoutDate timeIntervalSinceNow] > 0)]" in clear_entry

# Lockout updates disable every key and the expiry path restores the keypad
# while invalidating the countdown timer.
set_lockout = objc_method(ui, "- (void)setLockoutUntil:")
assert "self.lockoutDate = date;" in set_lockout
assert "[self updateLockoutCountdown]" in set_lockout
assert "scheduledTimerWithTimeInterval:1.0 repeats:YES block:" in set_lockout
assert "[self stopCountdown]" in set_lockout
countdown = objc_method(ui, "- (void)updateLockoutCountdown")
assert "[self setKeypadEnabled:NO]" in countdown
assert "[self setKeypadEnabled:YES]" in countdown
assert "[self stopCountdown]" in countdown
stop_countdown = objc_method(ui, "- (void)stopCountdown")
assert "[self.countdownTimer invalidate]" in stop_countdown
assert "self.countdownTimer = nil;" in stop_countdown

# Error and scene/session clearing invalidate pending submissions before
# restoring the keypad according to the current lockout deadline.
show_error = objc_method(ui, "- (void)showErrorMessage:")
assert show_error.index("[self clearEntry]") < show_error.index("[self setBilingualChineseText:chineseMessage")
# Key feedback is driven by explicit UIControl touch events rather than
# relying on UIButton tracking overrides; the down event animates and vibrates,
# while inside/outside/cancel events always restore the button's appearance.
make_key_button = objc_method(ui, "- (ProtectedAppGlassButton *)makeKeyButton:")
assert "UIControlEventTouchDown" in make_key_button
assert "UIControlEventTouchUpInside | UIControlEventTouchUpOutside | UIControlEventTouchCancel" in make_key_button
assert "UIControlEventTouchUpInside" in make_key_button

touch_down = objc_method(ui, "- (void)keyButtonTouchDown:")
assert "self.lockoutDate" in touch_down
assert "[sender animatePress]" in touch_down
assert "[self.keyFeedbackGenerator impactOccurred]" in touch_down
assert "[self.keyFeedbackGenerator prepare]" in touch_down
touch_ended = objc_method(ui, "- (void)keyButtonTouchEnded:")
assert "[sender restoreScale]" in touch_ended

animate_press = objc_method(ui, "- (void)animatePress")
assert "UIViewAnimationOptionBeginFromCurrentState" in animate_press
assert "UIViewAnimationOptionAllowUserInteraction" in animate_press
assert "CGAffineTransformMakeScale(0.92, 0.92)" in animate_press
assert "self.materialView.alpha = 0.78" in animate_press
assert "self.sheenLayer.opacity = 0.48" in animate_press

restore_scale = objc_method(ui, "- (void)restoreScale")
assert "UIViewAnimationOptionBeginFromCurrentState" in restore_scale
assert "UIViewAnimationOptionAllowUserInteraction" in restore_scale
assert "self.transform = CGAffineTransformIdentity" in restore_scale
assert "self.materialView.alpha = 1.0" in restore_scale
assert "self.foregroundTitleLabel.alpha = 1.0" in restore_scale
assert "self.foregroundImageView.alpha = 1.0" in restore_scale
assert "usingSpringWithDamping" in restore_scale

assert "UIImpactFeedbackGenerator *keyFeedbackGenerator" in ui_code
assert "initWithStyle:UIImpactFeedbackStyleLight" in ui_code
assert "[self.keyFeedbackGenerator impactOccurred]" not in tap
assert "[self.keyFeedbackGenerator prepare]" not in tap
assert "beginTrackingWithTouch:" not in ui_code
assert "endTrackingWithTouch:" not in ui_code
assert "cancelTrackingWithEvent:" not in ui_code
for signature in ("- (void)layoutSubviews", "- (void)viewDidLoad", "- (void)viewDidLayoutSubviews"):
    body = objc_method(ui, signature)
    assert "[super " in body, f"missing superclass lifecycle call: {signature}"

# Native Liquid Glass APIs must each be isolated behind iOS 26 availability;
# older deployments must construct the system-material fallback instead.
glass_button_init = objc_method(ui, "- (instancetype)initWithTitle:")
assert "if (@available(iOS 26.0, *))" in glass_button_init
assert "UIGlassEffect" in glass_button_init
assert "UIBlurEffectStyleSystemMaterialDark" in glass_button_init
build_interface = objc_method(ui, "- (void)buildInterface")
assert "self.keypadContainerView = [[UIView alloc] initWithFrame:CGRectZero]" in build_interface
assert "[self.keypadContainerView addSubview:grid]" in build_interface
assert "UIGlassContainerEffect" not in build_interface
# Per-button Liquid Glass on iOS 26+, with system-material fallback on older iOS;
# the keypad layout itself must remain independent of the outer glass renderer.
assert "if (@available(iOS 26.0, *))" in ui_code
assert "UIGlassEffect" in ui_code
assert "UIGlassContainerEffect" not in ui_code
assert "UIBlurEffectStyleSystemMaterialDark" in ui_code
assert "CAGradientLayer" in ui_code and "CAShapeLayer" in ui_code
assert "beginTracking:" not in ui_code and "usingSpringWithDamping" in ui_code
assert "submissionGeneration != generation" in ui_code
assert "self.submissionGeneration++" in ui_code

inline_bilingual = objc_method(ui, "- (void)setInlineBilingualChineseText:")
assert 'stringWithFormat:@"%@  %@", chinese, english' in inline_bilingual
assert "label.numberOfLines = 1;" in inline_bilingual
assert "label.adjustsFontSizeToFitWidth = YES;" in inline_bilingual
assert "label.minimumScaleFactor = 0.85;" in inline_bilingual
build_interface = objc_method(ui, "- (void)buildInterface")
assert '[self setBilingualChineseText:@"输入密码解锁以继续"' in build_interface
assert 'englishText:@"Enter Passcode to Unlock"' in build_interface
assert "self.titleLabel.numberOfLines = 2;" in build_interface
assert "self.titleLabel.lineBreakMode = NSLineBreakByClipping;" in build_interface
assert "promptParagraphStyle.lineBreakMode = NSLineBreakByClipping;" in build_interface
assert "[self.contentStack addArrangedSubview:self.titleLabel]" in build_interface
assert "[self.titleLabel.widthAnchor constraintEqualToAnchor:self.contentStack.widthAnchor]" in build_interface
assert "self.statusLabel.hidden = YES;" in build_interface
assert "[self.contentStack addArrangedSubview:self.statusLabel]" in build_interface
assert "self.statusLabel.hidden = NO;" in objc_method(ui, "- (void)showErrorMessage:")
assert "self.statusLabel.hidden = NO;" in objc_method(ui, "- (void)updateLockoutCountdown")
assert "self.statusLabel.hidden = YES;" in objc_method(ui, "- (void)updateLockoutCountdown")

# Layout must not be based on a fixed screen-size calculation.
assert "UIScreen.mainScreen.bounds" not in core_code + ui_code
assert "safeAreaLayoutGuide" in ui_code
assert "buttonSizeConstraints" in ui_code
assert "UIScrollView *contentScrollView" in ui_code
assert "contentLayoutGuide" in ui_code and "frameLayoutGuide" in ui_code
assert "systemLayoutSizeFittingSize:UILayoutFittingCompressedSize" in ui_code
assert "self.contentTopConstraint.constant = centeredTopInset" in ui_code

# Settings presentation and every deferred alert action must remain tied to
# the live scene session and controller. Weak captures avoid retaining stale
# scene/controller graphs after a scene disconnects.
settings_request = objc_method(core, "- (void)lockViewControllerDidRequestSettings:")
assert "__weak typeof(self) weakSelf = self;" in settings_request
assert "__weak typeof(session) weakSession = session;" in settings_request
assert "if (!strongSelf || !strongSession) return;" in settings_request
for signature in ("- (void)showChangePasscodeForSession:", "- (void)showChangeTimeoutForSession:"):
    body = objc_method(core, signature)
    assert "__weak typeof(session) weakSession = session;" in body
    assert "__weak UIAlertController *weakAlert = alert;" in body
    assert "if (!strongSelf || !strongSession || !strongAlert || [strongSelf isLockedOut] ||" in body
    assert "![strongSelf canPresentInSession:strongSession controller:strongSession.lockViewController]" in body
    assert "dispatch_async(dispatch_get_main_queue(), ^{" in body
assert "controller.presentedViewController" in settings_request
assert "controller.viewIfLoaded.window != session.lockWindow" in objc_method(core, "- (BOOL)canPresentInSession:")

# Delayed keypad submission and countdown work must not keep a controller alive
# or act on it after its transient state has been invalidated.
keypad_submit = objc_method(ui, "- (void)keyButtonTapped:")
assert "__weak typeof(self) weakSelf = self;" in keypad_submit
assert "strongSelf.submissionGeneration != generation" in keypad_submit
assert "[self.countdownTimer invalidate]" in objc_method(ui, "- (void)stopCountdown")
assert "__weak typeof(self) weakSelf = self;" in objc_method(ui, "- (void)setLockoutUntil:")

# Transient settings must not survive scene deactivation or disconnection.
assert core_code.count("dismissViewControllerAnimated:NO completion:nil") >= 3
assert "sceneWillDeactivate:" in core_code and "sceneDidDisconnect:" in core_code
assert "applicationWillResignActive:" in core_code

# Repeated inactive notifications must not restart the privacy timeout clock.
scene_deactivate = objc_method(core, "- (void)sceneWillDeactivate:")
legacy_resign = objc_method(core, "- (void)applicationWillResignActive:")
assert "if (!session.lastInactiveDate) session.lastInactiveDate = [NSDate date];" in scene_deactivate
assert "if (!session.lastInactiveDate) session.lastInactiveDate = [NSDate date];" in legacy_resign
assert "if ([self hasConnectedSceneSessions]) return;" in legacy_resign

# Entering background is independently fail-closed even if lifecycle callback
# ordering omits or delays sceneWillDeactivate.
background = objc_method(core, "- (void)sceneDidEnterBackground:")
assert "if (!session) return;" in background
assert "if (!session.lastInactiveDate) session.lastInactiveDate = [NSDate date];" in background
assert "dismissViewControllerAnimated:NO completion:nil" in background
assert "[session.lockViewController clearEntry];" in background
assert "session.privacyOnly = YES;" in background
assert "session.requiresPasscode = YES;" in background
assert "[self coverSession:session];" in background

# Deferred presentation must re-check lockout and foreground state at execution time.
for signature in (
    "- (void)showChangePasscodeForSession:",
    "- (void)showChangeTimeoutForSession:",
    "- (void)showMessage:",
):
    body = objc_method(core, signature)
    assert "if ([self isLockedOut] || ![self canPresentInSession:session controller:controller] ||" in body
assert "UIApplication.sharedApplication.applicationState != UIApplicationStateActive" in core_code
assert "[session.applicationWindows addObject:window]" in core_code

# Scene activation must reconcile windows that already exist, not only
# depend on future makeKeyAndVisible / visibility notifications.
activate = objc_method(core, "- (void)sceneDidActivate:")
assert "NSArray<UIWindow *> *sceneWindows = [scene.windows copy];" in activate
assert "for (UIWindow *window in sceneWindows)" in activate
assert activate.index("[scene.windows copy]") < activate.index("for (UIWindow *window in sceneWindows)")
assert "for (UIWindow *window in scene.windows)" not in activate
assert "Covering the first app window can create the lock overlay in this" in activate
assert "if (window.rootViewController" not in activate
assert "fabs(window.windowLevel - UIWindowLevelNormal) <= 0.5" in activate
assert "fabs(window.windowLevel - UIWindowLevelNormal) > 0.5 || !window.rootViewController" not in objc_method(core, "- (void)handleApplicationWindow:")
assert "if (!window) return;" in objc_method(core, "- (void)handleApplicationWindow:")
assert "if (!window.hidden && window.rootViewController" not in activate
assert "fabs(window.windowLevel - UIWindowLevelNormal) <= 0.5" in activate
assert "[self handleApplicationWindow:window];" in activate

# Recreated scenes start with a fresh authentication session; disconnected
# overlays and timers are detached before the old scene session is removed.
disconnect = objc_method(core, "- (void)sceneDidDisconnect:")
assert "[session.lockViewController clearEntry]" in disconnect
assert "[session.lockViewController stopCountdown]" in disconnect
assert "lockWindow.hidden = YES;" in disconnect
assert "lockWindow.rootViewController = nil;" in disconnect
assert "lockController.delegate = nil;" in disconnect
assert "session.lockWindow = nil;" in disconnect
assert "session.lockViewController = nil;" in disconnect
assert "[session.applicationWindows removeAllObjects]" in disconnect
assert "[session.visibilityToRestore removeAllObjects]" in disconnect
assert "[self.sceneSessions removeObjectForKey:scene]" in disconnect
assert "session = [[ProtectedAppSceneSession alloc] init];" in core_code
assert "session.scene = scene;" in core_code
assert "[self loadStoredState];" in core_code

# Session release and scene teardown must invalidate transient controller state,
# detach delegates/windows, and discard per-scene window bookkeeping.
release = objc_method(core, "- (void)releaseSession:")
assert "[session.lockViewController clearEntry]" in release
assert "[session.lockViewController stopCountdown]" in release
assert "session.lockWindow.hidden = YES;" in release
assert "[session.visibilityToRestore removeAllObjects]" in release
disconnect = objc_method(core, "- (void)sceneDidDisconnect:")
assert "dismissViewControllerAnimated:NO completion:nil" in disconnect
assert "[session.lockViewController clearEntry]" in disconnect
assert "[session.lockViewController stopCountdown]" in disconnect
assert "lockController.delegate = nil;" in disconnect
assert "lockWindow.rootViewController = nil;" in disconnect
assert "session.lockWindow = nil;" in disconnect
assert "session.lockViewController = nil;" in disconnect
assert "[self.sceneSessions removeObjectForKey:scene]" in disconnect

# A global lockout must close transient settings UI in every scene and
# invalidate each scene's pending keypad input before presenting the lock gate.
global_lockout = objc_method(core, "- (void)coverAllSessionsForLockout")
assert "for (ProtectedAppSceneSession *session in self.sceneSessions.objectEnumerator)" in global_lockout
assert "session.requiresPasscode = YES;" in global_lockout
assert "session.privacyOnly = NO;" in global_lockout
assert "[session.lockViewController dismissViewControllerAnimated:NO completion:nil]" in global_lockout
assert "[session.lockViewController clearEntry]" in global_lockout
assert "[self coverSession:session]" in global_lockout
assert "if (self.legacySession)" in global_lockout
assert "[self.legacySession.lockViewController dismissViewControllerAnimated:NO completion:nil]" in global_lockout
assert "[self.legacySession.lockViewController clearEntry]" in global_lockout

# Settings confirmation handlers are bound to their original session and
# controller; delayed presentation revalidates that same session on the main queue.
for signature in ("- (void)showChangePasscodeForSession:", "- (void)showChangeTimeoutForSession:"):
    body = objc_method(core, signature)
    assert "__weak typeof(session) weakSession = session;" in body
    assert "ProtectedAppSceneSession *strongSession = weakSession;" in body
    assert "if (!strongSelf || !strongSession || !strongAlert || [strongSelf isLockedOut] ||" in body
    assert "![strongSelf canPresentInSession:strongSession controller:strongSession.lockViewController]" in body
    assert "dispatch_async(dispatch_get_main_queue(), ^{" in body
    assert "if ([self isLockedOut] || ![self canPresentInSession:session controller:controller] ||" in body

# Scene deactivation/backgrounding closes any settings sheet and clears transient
# input, so Cancel/Confirm from a stale presentation cannot mutate session state.
for signature in ("- (void)sceneWillDeactivate:", "- (void)sceneDidEnterBackground:"):
    body = objc_method(core, signature)
    assert "dismissViewControllerAnimated:NO completion:nil" in body
    assert "[session.lockViewController clearEntry]" in body

# When any scene observes natural expiry, all cached controller deadlines
# must be cleared immediately; do not rely on every scene's local timer firing.
expired_lockout = objc_method(core, "- (BOOL)isLockedOut")
assert "self.lockoutEndDate = nil;" in expired_lockout
assert "[self saveStoredState];" in expired_lockout
assert "for (ProtectedAppSceneSession *session in self.sceneSessions.objectEnumerator)" in expired_lockout
assert "[session.lockViewController clearEntry]" in expired_lockout
assert "[session.lockViewController setLockoutUntil:nil]" in expired_lockout
assert "[self.legacySession.lockViewController clearEntry]" in expired_lockout
assert "[self.legacySession.lockViewController setLockoutUntil:nil]" in expired_lockout
assert expired_lockout.index("[self saveStoredState];") < expired_lockout.index("[session.lockViewController setLockoutUntil:nil]")

# A fresh scene starts unauthenticated and is covered as soon as its first
# application window is registered; reactivation rechecks the shared lockout.
scene_factory = objc_method(core, "- (ProtectedAppSceneSession *)sessionForScene:")
assert "session = [[ProtectedAppSceneSession alloc] init];" in scene_factory
assert "session.hasAuthenticated" not in scene_factory
window_registration = objc_method(core, "- (void)handleApplicationWindow:")
assert "!session.hasAuthenticated" in window_registration
assert "[self coverSession:session];" in window_registration
scene_activate = objc_method(core, "- (void)sceneDidActivate:")
assert "[self isLockedOut]" in scene_activate
assert "NSArray<UIWindow *> *sceneWindows = [scene.windows copy];" in scene_activate

# Wrong-code callbacks are serialized on the main queue before touching the
# shared counter; the fifth attempt covers all sessions and invalidates input.
submit_ui = objc_method(ui, "- (void)keyButtonTapped:")
assert "dispatch_get_main_queue()" in submit_ui
assert "submissionGeneration" in submit_ui
failed_attempt = objc_method(core, "- (void)registerFailedAttemptForSession:")
assert "self.failedAttempts = MIN(20, self.failedAttempts + 1);" in failed_attempt
assert "[self saveStoredState];" in failed_attempt
assert "[self coverAllSessionsForLockout];" in failed_attempt
cover_all = objc_method(core, "- (void)coverAllSessionsForLockout")
assert "session.requiresPasscode = YES;" in cover_all
assert "[session.lockViewController clearEntry]" in cover_all
assert "[self coverSession:session]" in cover_all

# Clearing the coordinator-wide lockout must also clear every live controller's
# cached deadline; other scenes remain covered but their keypad state is re-enabled.
sync_lockout = objc_method(core, "- (void)synchronizeLockoutStateAcrossSessions")
assert "[self isLockedOut] ? self.lockoutEndDate : nil" in sync_lockout
assert "for (ProtectedAppSceneSession *session in self.sceneSessions.objectEnumerator)" in sync_lockout
assert "[session.lockViewController clearEntry]" in sync_lockout
assert "[session.lockViewController setLockoutUntil:lockoutDate]" in sync_lockout
assert "[self.legacySession.lockViewController clearEntry]" in sync_lockout
assert "[self.legacySession.lockViewController setLockoutUntil:lockoutDate]" in sync_lockout
assert "[self synchronizeLockoutStateAcrossSessions];" in objc_method(core, "- (void)lockViewController:(ProtectedAppLockViewController *)controller didSubmitPasscode:")
assert "[strongSelf synchronizeLockoutStateAcrossSessions];" in objc_method(core, "- (void)showChangePasscodeForSession:")

# A process relaunch restores durable security settings, but authentication
# remains session-local and must be required again for newly created scenes.
load_state = objc_method(core, "- (void)loadStoredState")
assert 'stored[@"passcode"]' in load_state
assert 'stored[@"failedAttempts"]' in load_state
assert 'stored[@"lockoutEndTime"]' in load_state
assert "PATimeoutKey" in load_state
assert "hasAuthenticated = YES" not in load_state
assert "requiresPasscode = YES" in objc_method(core, "- (void)sceneDidActivate:")

# The passcode, failure counter, and lockout deadline are loaded as one
# logical snapshot. Malformed fields are normalized and rewritten together.
load_state = objc_method(core, "- (void)loadStoredState")
assert "id storedObject = [defaults objectForKey:PAStoredStateKey];" in load_state
assert "BOOL normalizeStoredState = ![storedObject isKindOfClass:NSDictionary.class];" in load_state
assert "BOOL validSavedPasscode = [self isValidPasscode:savedPasscode];" in load_state
assert "if (!validSavedPasscode) normalizeStoredState = YES;" in load_state
assert "double attemptsValue = [storedAttempts doubleValue];" in load_state
assert "(attemptsValue >= 20 ? 20 :" in load_state
assert "attemptsValue != (double)attempts" in load_state
assert "if (isfinite(attemptsValue))" in load_state
assert "else {\n            normalizeStoredState = YES;" in load_state
assert "normalizeStoredLockout || normalizeStoredState" in load_state

# Persist security state as one dictionary snapshot, after all fields have
# been assembled; avoid separate writes that could split related transitions.
save_state = objc_method(core, "- (void)saveStoredState")
for key in ('stored[@"passcode"]', 'stored[@"failedAttempts"]', 'stored[@"lockoutEndTime"]'):
    assert key in save_state
assert save_state.count("[defaults setObject:stored forKey:PAStoredStateKey];") == 1
assert save_state.index('stored[@"passcode"]') < save_state.index("[defaults setObject:stored forKey:PAStoredStateKey];")
assert save_state.index('stored[@"failedAttempts"]') < save_state.index("[defaults setObject:stored forKey:PAStoredStateKey];")
assert save_state.index('stored[@"lockoutEndTime"]') < save_state.index("[defaults setObject:stored forKey:PAStoredStateKey];")

# Stored lockout deadlines are normalized once. An overlong future date is
# rewritten to the bounded absolute deadline, while expired or malformed dates
# are removed so repeated relaunches cannot renew the maximum interval.
load_state = objc_method(core, "- (void)loadStoredState")
assert "BOOL normalizeStoredLockout = lockout != nil;" in load_state
assert "NSTimeInterval boundedRemaining = MIN(remaining, PAMaximumLockout);" in load_state
assert "self.lockoutEndDate = [NSDate dateWithTimeIntervalSinceNow:boundedRemaining];" in load_state
assert "normalizeStoredLockout = remaining > PAMaximumLockout;" in load_state
assert "if (normalizeStoredLockout || normalizeStoredState) [self saveStoredState];" in load_state
assert load_state.index("self.timeoutInterval =") < load_state.index("[self saveStoredState]")
assert "if (isfinite(remaining) && remaining > 0)" in load_state

# Controller teardown cancels repeating timers before the scene releases its
# root controller; deferred passcode callbacks are weak and generation-guarded.
disconnect = objc_method(core, "- (void)sceneDidDisconnect:")
assert disconnect.index("[session.lockViewController stopCountdown]") < disconnect.index("lockWindow.rootViewController = nil;")
tap = objc_method(ui, "- (void)keyButtonTapped:")
assert "__weak typeof(self) weakSelf = self;" in tap
assert "strongSelf.submissionGeneration != generation" in tap
clear_entry = objc_method(ui, "- (void)clearEntry")
assert "self.submissionGeneration++;" in clear_entry
timer = objc_method(ui, "- (void)setLockoutUntil:")
assert "__weak typeof(self) weakSelf = self;" in timer
assert "[weakSelf updateLockoutCountdown]" in timer
assert "[self.countdownTimer invalidate]" in objc_method(ui, "- (void)stopCountdown")

# Passcode and lockout transitions are coordinated globally, while successful
# authentication releases only the scene that supplied it.
submit = objc_method(core, "- (void)lockViewController:(ProtectedAppLockViewController *)controller didSubmitPasscode:")
assert "self.failedAttempts = 0;" in submit
assert "self.lockoutEndDate = nil;" in submit
assert "[self saveStoredState];" in submit
assert "session.hasAuthenticated = YES;" in submit
assert "[self releaseSession:session];" in submit

failed = objc_method(core, "- (void)registerFailedAttemptForSession:")
assert "self.failedAttempts = MIN(20, self.failedAttempts + 1);" in failed
assert "self.lockoutEndDate = [NSDate dateWithTimeIntervalSinceNow:duration];" in failed
assert "[self coverAllSessionsForLockout];" in failed
assert "[self saveStoredState];" in failed

# Lockout expiry clears only the expired deadline. The failure count remains
# persisted so repeated lockout periods continue the bounded backoff sequence.
lockout_check = objc_method(core, "- (BOOL)isLockedOut")
assert "self.lockoutEndDate = nil;" in lockout_check
assert "[self saveStoredState];" in lockout_check
assert "self.failedAttempts = 0;" not in lockout_check

# Changing the passcode requires the old passcode and clears both counters
# only after the new passcode and confirmation have passed validation.
change_passcode = objc_method(core, "- (void)showChangePasscodeForSession:")
assert "if (![current isEqualToString:strongSelf.passcode])" in change_passcode
assert "if (![strongSelf isValidPasscode:next])" in change_passcode
assert "if (![next isEqualToString:confirm])" in change_passcode
assert "strongSelf.passcode = next;" in change_passcode
assert "strongSelf.failedAttempts = 0;" in change_passcode
assert "strongSelf.lockoutEndDate = nil;" in change_passcode
assert "[strongSelf saveStoredState];" in change_passcode

# The hook is installed by the dylib entry point and skips its own overlay.
assert "%ctor" in entry_code
assert "[ProtectedAppCoordinator install]" in entry_code
assert "PAOverlayWindowKey" in core_code
assert "method_exchangeImplementations" in core_code

# Build configuration includes every implementation unit and keeps iOS 14
# as the deployment floor. Higher APIs must remain availability-guarded.
for source in _required_implementation_sources:
    assert source in _makefile_source_files
assert "iphone:clang:latest:14.0" in makefile_code
assert "-fobjc-arc" in makefile_code
assert "ARCHS = arm64 arm64e" in makefile_code
assert _makefile_source_files == parse_static_makefile(makefile)
assert "ProtectedApp_FRAMEWORKS = UIKit Foundation QuartzCore" in makefile_code
assert "-fvisibility=hidden" not in makefile_code

# The new workflow is manual-only. No push, pull-request, or scheduled trigger.
on_block = re.search(r"(?ms)^on:\s*\n(.*?)(?=^\S|\Z)", workflow)
assert on_block, "workflow is missing its event configuration"
event_config = on_block.group(1)
assert re.search(r"(?m)^\s+workflow_dispatch:\s*$", event_config)
for forbidden in ("push:", "pull_request:", "schedule:", "workflow_run:"):
    assert forbidden not in event_config, f"automatic workflow event found: {forbidden}"
assert "confirm_build:" in workflow
assert "github.event.inputs.confirm_build == 'yes'" in workflow
assert "github.ref == 'refs/heads/main'" in workflow
assert "python3 rebuild/tests/verify_source.py" in workflow
assert "python3 -m unittest discover -s rebuild/tests -p 'test_*.py' -v" in workflow
setup_step = re.search(
    r"(?ms)^      - name: Set up Theos and iOS SDKs[ \t]*\n(.*?)(?=^      - name:|\Z)",
    workflow,
)
assert setup_step, "Theos setup step is missing"
setup_script = setup_step.group(1)
assert "brew install make ldid xz" in setup_script
assert 'make_bin="$(brew --prefix make)/libexec/gnubin"' in setup_script
assert 'export PATH="$make_bin:$PATH"' in setup_script
assert 'echo "PATH=$PATH" >> "$GITHUB_ENV"' in setup_script
assert "for tool in make ldid xz; do" in setup_script
assert 'command -v "$tool"' in setup_script
assert 'iphone_sdk="$(find "$THEOS/sdks" -maxdepth 1 -type d -name \'iPhoneOS*.sdk\' -print -quit)"' in setup_script
assert '[ -z "$iphone_sdk" ] || [ ! -f "$iphone_sdk/SDKSettings.plist" ]' in setup_script
assert "No valid iPhoneOS SDK was installed." in setup_script
assert "Installed iOS SDK candidate: %s" in setup_script
assert "print-selected-sdk:" in setup_script
assert 'THEOS_SYSROOT=%s\\nTHEOS_ISYSROOT=%s\\nTHEOS_SDK_VERSION=%s\\nTHEOS_INCLUDE_SDK_VERSION=%s\\n' in setup_script
assert 'selected_sysroot="$(printf' in setup_script
assert 'selected_isysroot="$(printf' in setup_script
assert 'selected_sdk_version="$(printf' in setup_script
assert 'selected_include_sdk_version="$(printf' in setup_script
assert "/usr/libexec/PlistBuddy -c 'Print :Version'" in setup_script
assert "Validated Theos SDK root:" in setup_script
assert 'old = \'command => join(" ", @ARGV)\'' in setup_script
assert 'new = \'arguments => [@ARGV]\'' in setup_script
assert 'Unexpected Theos gen-commands.pl format; refusing an unsafe patch.' in setup_script
assert 'Theos compile database will preserve exact compiler arguments.' in setup_script
assert 'echo "THEOS_SELECTED_SYSROOT=$selected_sysroot" >> "$GITHUB_ENV"' in setup_script
assert 'echo "THEOS_SELECTED_ISYSROOT=$selected_isysroot" >> "$GITHUB_ENV"' in setup_script
assert "xcrun --sdk iphoneos --show-sdk-version" in setup_script
assert "find \"$sdk_temp\" -type d -name '*.sdk' -prune -exec mv {} \"$THEOS/sdks/\" ';'" in setup_script
assert 'make -C rebuild THEOS_USE_PARALLEL_BUILDING=no ARCHS="$arch" FINALPACKAGE=1 STRIP=0 messages=yes commands 2>&1 | tee "$RUNNER_TEMP/ProtectedApp-$arch-build.log"' in workflow
assert 'rm -f rebuild/compile_commands.json' in workflow
assert '[ ! -s rebuild/compile_commands.json ]' in workflow
assert 'python3 rebuild/tests/verify_theos_sdk_commands.py' in workflow
assert '--compile-isysroot "$THEOS_SELECTED_ISYSROOT"' in workflow
assert '--link-sysroot "$THEOS_SELECTED_SYSROOT"' in workflow
assert "internal-library-compile" not in workflow
assert 'built="rebuild/.theos/obj/ProtectedApp.dylib"' in workflow
assert 'built="rebuild/.theos/obj/$arch/ProtectedApp.dylib"' not in workflow
assert 'if [ ! -f "$built" ]; then' in workflow
assert "signed ProtectedApp.dylib output" in workflow
assert 'copied="dist/ProtectedApp-$arch.dylib"' in workflow
assert 'cp "$built" "$copied"' in workflow
assert 'copied_archs="$(lipo -archs "$copied")"' in workflow
assert 'if [ "$copied_archs" != "$arch" ]; then' in workflow
assert "find rebuild/.theos/obj -type f -name ProtectedApp.dylib" not in workflow
assert "for arch in arm64 arm64e; do" in workflow
assert 'actual_archs="$(lipo -archs "$file")"' in workflow
assert 'if [ "$actual_archs" != "$arch" ]; then' in workflow
assert 'load_commands="$(otool -l "$file")"' in workflow
assert '[[ "$load_commands" != *"LC_CODE_SIGNATURE"* ]]' in workflow
assert "has no embedded code-signature load command" in workflow
assert 'signature_info="$(ldid -h "$file")"' in workflow
assert '[[ "$signature_info" != *"CodeDirectory v="* || "$signature_info" != *"CDHash="* ]]' in workflow
assert "has no readable embedded CodeDirectory" in workflow
assert 'linked_libraries="$(otool -L "$file")"' in workflow
assert 'grep -Eiq \'MobileSubstrate|Ellekit|libhooker\' <<< "$linked_libraries"' in workflow
assert 'undefined_symbols="$(nm -u "$file")"' in workflow
assert '[[ "$undefined_symbols" == *"MSHookMessageEx"* ]]' in workflow
assert "nm -u \"$file\" | grep" not in workflow
assert "MobileSubstrate|Ellekit|libhooker" in workflow
assert "unzip -t dist/ProtectedApp-Rebuild.zip" in workflow
assert 'archive_entries="$(unzip -Z1 dist/ProtectedApp-Rebuild.zip | LC_ALL=C sort)"' in workflow
assert "expected_entries=" in workflow
assert "The rebuild archive does not contain exactly the two expected architecture libraries." in workflow

print("PASS: scene ownership, privacy gate, passcode state, native glass fallback,")
print("      iOS 14 API compatibility guards, layout, and manual-only build workflow")
