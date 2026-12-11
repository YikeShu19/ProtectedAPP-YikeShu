"""Synthetic tests for fail-closed Theos SDK command verification."""
import unittest

from verify_theos_sdk_commands import VerificationError, verify_compile_database, verify_link_log


SDK = "/Xcode/Platforms/iPhoneOS.platform/Developer/SDKs/iPhoneOS26.5.sdk"


def compile_entry(command=None, arguments=None, file="Source.m", directory="/workspace/rebuild"):
    entry = {"directory": directory, "file": file}
    if command is not None:
        entry["command"] = command
    if arguments is not None:
        entry["arguments"] = arguments
    return entry


def compile_arguments(source, arch="arm64"):
    compiler_input = (
        f"/workspace/rebuild/.theos/obj/{arch}/{source}.mm"
        if source.endswith(".xm") else source
    )
    return [
        "/usr/bin/clang", "-c", "-isysroot", SDK,
        compiler_input, "-o", "output.o",
    ]


def link_line(extra=""):
    return (
        '(printf "\\e[0;3%im==> \\e[1;39m%s…\\e[m\\n" 3 '
        '"Linking library ProtectedApp (arm64)"); '
        'set -o pipefail; (/usr/bin/clang++ -dynamiclib '
        f'-isysroot "{SDK}" {extra} '
        '-o "/workspace/rebuild/.theos/obj/arm64/ProtectedApp.dylib" input.o)'
    )


class CompileCommandTests(unittest.TestCase):
    def test_command_string_from_theos(self):
        command = (
            f'/usr/bin/clang -c Source.m -isysroot {SDK} '
            r'-D THEOS_PACKAGE_INSTALL_PREFIX="\\"\\"" -o Source.o'
        )
        self.assertEqual(verify_compile_database([compile_entry(command=command)], SDK), 1)

    def test_arguments_preserve_space_in_sysroot(self):
        spaced = "/Xcode SDKs/iPhoneOS.sdk"
        entry = compile_entry(arguments=[
            "/usr/bin/clang", "-c", "Source.m", "-isysroot", spaced, "-o", "Source.o"
        ])
        self.assertEqual(verify_compile_database([entry], spaced), 1)

    def test_theos_flattened_space_sysroot_fails_closed(self):
        # gen-commands.pl joins argv after shell quote removal, so a path that
        # contained spaces becomes indistinguishable from several arguments.
        command = "/usr/bin/clang -c Source.m -isysroot /Xcode SDKs/iPhoneOS.sdk"
        with self.assertRaisesRegex(VerificationError, "SDK mismatch"):
            verify_compile_database([compile_entry(command=command)], "/Xcode SDKs/iPhoneOS.sdk")

    def test_theos_path_metadata_with_space_fails_closed(self):
        item = compile_entry(command=f"/usr/bin/clang -c Source.m -isysroot {SDK}")
        item["directory"] = "/workspace with space/rebuild"
        with self.assertRaisesRegex(VerificationError, "metadata directory contains whitespace"):
            verify_compile_database([item], SDK)

    def test_missing_isysroot(self):
        with self.assertRaisesRegex(VerificationError, "found 0"):
            verify_compile_database(
                [compile_entry(command="/usr/bin/clang -c Source.m")], SDK
            )

    def test_isysroot_without_operand(self):
        with self.assertRaisesRegex(VerificationError, "no valid operand"):
            verify_compile_database(
                [compile_entry(command="/usr/bin/clang -c Source.m -isysroot")], SDK
            )

    def test_joined_isysroot_form_is_rejected(self):
        with self.assertRaisesRegex(VerificationError, "joined -isysroot"):
            verify_compile_database(
                [compile_entry(command=f"/usr/bin/clang -c Source.m -isysroot={SDK}")], SDK
            )

    def test_duplicate_isysroot(self):
        command = f"/usr/bin/clang -c Source.m -isysroot {SDK} -isysroot {SDK}"
        with self.assertRaisesRegex(VerificationError, "found 2"):
            verify_compile_database([compile_entry(command=command)], SDK)

    def test_mismatched_isysroot(self):
        command = "/usr/bin/clang -c Source.m -isysroot /Other/SDK"
        with self.assertRaisesRegex(VerificationError, "SDK mismatch"):
            verify_compile_database([compile_entry(command=command)], SDK)

    def test_non_compile_entry_is_rejected(self):
        command = f"/usr/bin/clang Source.m -isysroot {SDK}"
        with self.assertRaisesRegex(VerificationError, "exactly one -c"):
            verify_compile_database([compile_entry(command=command)], SDK)

    def test_expected_source_coverage(self):
        files = [
            "Tweak.xm",
            "ProtectedAppCore.m",
            "ProtectedAppLockViewController.m",
        ]
        entries = [
            compile_entry(
                arguments=compile_arguments(name),
                file=name,
            )
            for name in files
        ]
        self.assertEqual(
            verify_compile_database(entries, SDK, files, expected_arch="arm64", expected_directory="/workspace/rebuild"), 3
        )

    def test_missing_expected_source_is_rejected(self):
        files = [
            "Tweak.xm",
            "ProtectedAppCore.m",
            "ProtectedAppLockViewController.m",
        ]
        entries = [
            compile_entry(
                arguments=compile_arguments(name),
                file=name,
            )
            for name in files[:2]
        ]
        with self.assertRaisesRegex(VerificationError, "missing expected sources.*ProtectedAppLockViewController"):
            verify_compile_database(entries, SDK, files, expected_arch="arm64", expected_directory="/workspace/rebuild")

    def test_duplicate_expected_source_is_rejected(self):
        files = ["Tweak.xm", "ProtectedAppCore.m"]
        entries = [
            compile_entry(
                arguments=compile_arguments(name),
                file=name,
            )
            for name in ["Tweak.xm", "Tweak.xm", "ProtectedAppCore.m"]
        ]
        with self.assertRaisesRegex(VerificationError, "duplicate source path 'Tweak.xm'"):
            verify_compile_database(entries, SDK, files, expected_arch="arm64", expected_directory="/workspace/rebuild")

    def test_unexpected_source_is_rejected(self):
        files = ["Tweak.xm", "ProtectedAppCore.m"]
        entry = compile_entry(
            arguments=compile_arguments("Extra.m"),
            file="Extra.m",
        )
        with self.assertRaisesRegex(VerificationError, "unexpected source path 'Extra.m'"):
            verify_compile_database([entry], SDK, files, expected_arch="arm64", expected_directory="/workspace/rebuild")

    def test_same_basename_in_another_directory_is_rejected(self):
        files = ["Tweak.xm", "ProtectedAppCore.m"]
        for source in ("/tmp/elsewhere/Tweak.xm", "subdir/Tweak.xm"):
            entry = compile_entry(
                arguments=compile_arguments(source),
                file=source,
            )
            with self.subTest(source=source):
                with self.assertRaisesRegex(VerificationError, "unexpected source path"):
                    verify_compile_database([entry], SDK, files, expected_arch="arm64", expected_directory="/workspace/rebuild")

    def test_expected_source_paths_must_be_unambiguous_relative_paths(self):
        for files in (["Tweak.xm", "../Tweak.xm"], ["/workspace/Tweak.xm"]):
            with self.subTest(files=files):
                with self.assertRaisesRegex(VerificationError, "unique relative paths"):
                    verify_compile_database(
                        [compile_entry(arguments=compile_arguments("Tweak.xm"))],
                        SDK,
                        files,
                        expected_arch="arm64", expected_directory="/workspace/rebuild",
                    )

    def test_expected_source_checks_require_exact_arguments_array(self):
        entry = compile_entry(
            command=f"/usr/bin/clang -c Source.m -isysroot {SDK} -o Source.o",
            file="Source.m",
        )
        with self.assertRaisesRegex(VerificationError, "exact arguments array is required"):
            verify_compile_database(
                [entry], SDK, ["Source.m"], expected_arch="arm64", expected_directory="/workspace/rebuild"
            )

    def test_null_arguments_array_is_rejected_in_expected_source_mode(self):
        entry = compile_entry(
            command=f"/usr/bin/clang -c Source.m -isysroot {SDK} -o Source.o",
            file="Source.m",
        )
        entry["arguments"] = None
        with self.assertRaisesRegex(VerificationError, "exact arguments array is required"):
            verify_compile_database(
                [entry], SDK, ["Source.m"],
                expected_arch="arm64", expected_directory="/workspace/rebuild",
            )

    def test_compiler_input_must_match_source_metadata(self):
        entry = compile_entry(
            arguments=[
                "/usr/bin/clang", "-c", "-isysroot", SDK,
                "Different.m", "-o", "ProtectedAppCore.o",
            ],
            file="ProtectedAppCore.m",
        )
        with self.assertRaisesRegex(VerificationError, "does not match source metadata"):
            verify_compile_database(
                [entry], SDK, ["ProtectedAppCore.m"], expected_arch="arm64", expected_directory="/workspace/rebuild"
            )

    def test_logos_input_must_be_the_architecture_specific_generated_file(self):
        entry = compile_entry(
            arguments=compile_arguments("Tweak.xm", arch="arm64e"),
            file="Tweak.xm",
        )
        with self.assertRaisesRegex(VerificationError, "must resolve to"):
            verify_compile_database(
                [entry], SDK, ["Tweak.xm"], expected_arch="arm64", expected_directory="/workspace/rebuild"
            )

    def test_logos_generated_input_matches_original_metadata(self):
        entry = compile_entry(
            arguments=compile_arguments("Tweak.xm", arch="arm64e"),
            file="Tweak.xm",
        )
        self.assertEqual(
            verify_compile_database(
                [entry], SDK, ["Tweak.xm"], expected_arch="arm64e", expected_directory="/workspace/rebuild"
            ),
            1,
        )

    def test_logos_relative_generated_input_resolves_from_compile_directory(self):
        entry = compile_entry(
            arguments=[
                "/usr/bin/clang", "-c", "-isysroot", SDK,
                ".theos/obj/arm64/Tweak.xm.mm", "-o", "Tweak.o",
            ],
            file="Tweak.xm",
        )
        self.assertEqual(
            verify_compile_database(
                [entry], SDK, ["Tweak.xm"], expected_arch="arm64", expected_directory="/workspace/rebuild"
            ),
            1,
        )

    def test_expected_source_checks_require_project_directory(self):
        entry = compile_entry(
            arguments=compile_arguments("ProtectedAppCore.m"),
            file="ProtectedAppCore.m",
        )
        with self.assertRaisesRegex(VerificationError, "expected project directory"):
            verify_compile_database(
                [entry], SDK, ["ProtectedAppCore.m"], expected_arch="arm64"
            )

    def test_compile_database_directory_must_match_project_root(self):
        entry = compile_entry(
            arguments=compile_arguments("ProtectedAppCore.m"),
            file="ProtectedAppCore.m",
            directory="/workspace/another-project",
        )
        with self.assertRaisesRegex(VerificationError, "does not match expected project directory"):
            verify_compile_database(
                [entry], SDK, ["ProtectedAppCore.m"],
                expected_arch="arm64", expected_directory="/workspace/rebuild",
            )

    def test_logos_input_must_resolve_inside_compile_directory(self):
        entry = compile_entry(
            arguments=[
                "/usr/bin/clang", "-c", "-isysroot", SDK,
                "/tmp/.theos/obj/arm64/Tweak.xm.mm", "-o", "Tweak.o",
            ],
            file="Tweak.xm",
        )
        with self.assertRaisesRegex(VerificationError, "must resolve to"):
            verify_compile_database(
                [entry], SDK, ["Tweak.xm"], expected_arch="arm64", expected_directory="/workspace/rebuild"
            )

    def test_empty_database_is_rejected(self):
        with self.assertRaisesRegex(VerificationError, "empty"):
            verify_compile_database([], SDK)


class LinkCommandTests(unittest.TestCase):
    def test_link_sysroot(self):
        self.assertEqual(verify_link_log(link_line(), SDK), SDK)

    def test_status_line_is_not_mistaken_for_a_command(self):
        log = link_line() + "\n\x1b[0;33m==> Linking library ProtectedApp (arm64)…\x1b[m"
        self.assertEqual(verify_link_log(log, SDK), SDK)

    def test_arm64e_link_output(self):
        line = link_line().replace("ProtectedApp (arm64)", "ProtectedApp (arm64e)")
        line = line.replace("/obj/arm64/", "/obj/arm64e/")
        self.assertEqual(verify_link_log(line, SDK), SDK)

    def test_duplicate_link_sysroot(self):
        line = link_line(f'-isysroot "{SDK}"')
        with self.assertRaisesRegex(VerificationError, "found 2"):
            verify_link_log(line, SDK)

    def test_link_sysroot_mismatch(self):
        line = link_line().replace(SDK, "/Other/SDK")
        with self.assertRaisesRegex(VerificationError, "SDK mismatch"):
            verify_link_log(line, SDK)

    def test_compile_command_is_not_accepted_as_link(self):
        line = link_line().replace("-dynamiclib", "-c")
        with self.assertRaisesRegex(VerificationError, "compile, not a link"):
            verify_link_log(line, SDK)

    def test_wrong_architecture_output_is_rejected(self):
        line = link_line().replace("/obj/arm64/ProtectedApp.dylib", "/obj/arm64e/ProtectedApp.dylib")
        with self.assertRaisesRegex(VerificationError, "does not match arm64"):
            verify_link_log(line, SDK)

    def test_wrong_output_is_rejected(self):
        line = link_line().replace("ProtectedApp.dylib", "Other.dylib")
        with self.assertRaisesRegex(VerificationError, "does not match arm64"):
            verify_link_log(line, SDK)

    def test_multiple_link_lines_are_rejected(self):
        with self.assertRaisesRegex(VerificationError, "found 2"):
            verify_link_log(link_line() + "\n" + link_line(), SDK)

    def test_missing_command_boundary_is_rejected(self):
        line = 'Linking library ProtectedApp (arm64) /usr/bin/clang++ -isysroot "' + SDK + '"'
        with self.assertRaisesRegex(VerificationError, "found 0"):
            verify_link_log(line, SDK)


if __name__ == "__main__":
    unittest.main(verbosity=2)
