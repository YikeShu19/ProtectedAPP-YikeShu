"""Synthetic tests for fail-closed Theos source-list verification."""
import unittest

from verify_makefile_sources import (
    SourceListError,
    parse_static_makefile,
    verify_makefile_sources,
)


VALID = """LIBRARY_NAME = ProtectedApp
ProtectedApp_FILES = Tweak.xm ProtectedAppCore.m ProtectedAppLockViewController.m
.PHONY: print-protectedapp-files
print-protectedapp-files:
	@printf '%s\n' "$(ProtectedApp_FILES)"
"""


class MakefileSourceListTests(unittest.TestCase):
    def test_literal_source_list(self):
        self.assertEqual(
            parse_static_makefile(VALID),
            ["Tweak.xm", "ProtectedAppCore.m", "ProtectedAppLockViewController.m"],
        )

    def test_make_expansion_must_match_static_list(self):
        self.assertEqual(
            verify_makefile_sources(
                VALID,
                "Tweak.xm ProtectedAppCore.m ProtectedAppLockViewController.m\n",
            ),
            ["Tweak.xm", "ProtectedAppCore.m", "ProtectedAppLockViewController.m"],
        )

    def test_missing_assignment_is_rejected(self):
        with self.assertRaisesRegex(SourceListError, "exactly one"):
            parse_static_makefile("LIBRARY_NAME = ProtectedApp\n")

    def test_duplicate_assignment_is_rejected(self):
        with self.assertRaisesRegex(SourceListError, "exactly one"):
            parse_static_makefile(VALID + "ProtectedApp_FILES = Extra.m\n")

    def test_append_assignment_is_rejected(self):
        with self.assertRaisesRegex(SourceListError, "plain"):
            parse_static_makefile(VALID + "ProtectedApp_FILES += Extra.m\n")

    def test_override_assignment_is_rejected(self):
        with self.assertRaisesRegex(SourceListError, "plain"):
            parse_static_makefile(VALID + "override ProtectedApp_FILES = Extra.m\n")

    def test_define_source_list_is_rejected(self):
        with self.assertRaisesRegex(SourceListError, "multi-line"):
            parse_static_makefile("define ProtectedApp_FILES\nTweak.xm\nendef\n")

    def test_override_define_is_rejected(self):
        with self.assertRaisesRegex(SourceListError, "multi-line"):
            parse_static_makefile(
                "override define ProtectedApp_FILES\nExtra.m\nendef\n"
                "ProtectedApp_FILES = Tweak.xm\n"
            )

    def test_eval_function_is_rejected(self):
        for expression in (
            "$(eval ProtectedApp_FILES += Extra.m)",
            "$( eval ProtectedApp_FILES += Extra.m )",
            "${eval ProtectedApp_FILES += Extra.m}",
        ):
            with self.subTest(expression=expression):
                with self.assertRaisesRegex(SourceListError, "eval is unsupported"):
                    parse_static_makefile(
                        "ProtectedApp_FILES = Tweak.xm\n" + expression + "\n"
                    )

    def test_conditional_source_list_is_rejected(self):
        with self.assertRaisesRegex(SourceListError, "conditional"):
            parse_static_makefile("ifeq ($(ARCHS),arm64)\nProtectedApp_FILES = Tweak.xm\nendif\n")

    def test_conditional_assignment_is_rejected(self):
        with self.assertRaisesRegex(SourceListError, "plain"):
            parse_static_makefile(VALID + "ProtectedApp_FILES ?= Extra.m\n")

    def test_immediate_assignment_is_rejected(self):
        with self.assertRaisesRegex(SourceListError, "plain"):
            parse_static_makefile("ProtectedApp_FILES := Tweak.xm\n")

    def test_variable_expansion_is_rejected(self):
        with self.assertRaisesRegex(SourceListError, "unsupported source-list syntax"):
            parse_static_makefile("ProtectedApp_FILES = $(SOURCES)\n")

    def test_continuation_is_rejected(self):
        continuation = (
            "ProtectedApp_FILES = Tweak.xm " + chr(92) + "\n"
            + " ProtectedAppCore.m\n"
        )
        with self.assertRaisesRegex(SourceListError, "continuations"):
            parse_static_makefile(continuation)

    def test_unsupported_extension_is_rejected(self):
        with self.assertRaisesRegex(SourceListError, "only relative .m and .xm"):
            parse_static_makefile("ProtectedApp_FILES = Tweak.xm Helper.c\n")

    def test_duplicate_source_is_rejected(self):
        with self.assertRaisesRegex(SourceListError, "duplicate"):
            parse_static_makefile("ProtectedApp_FILES = Tweak.xm Tweak.xm\n")

    def test_unsafe_path_is_rejected(self):
        with self.assertRaisesRegex(SourceListError, "unsafe source path"):
            parse_static_makefile("ProtectedApp_FILES = ../Outside.m\n")

    def test_expanded_list_mismatch_is_rejected(self):
        with self.assertRaisesRegex(SourceListError, "does not exactly match"):
            verify_makefile_sources(VALID, "Tweak.xm ProtectedAppCore.m\n")

    def test_extra_theos_source_category_is_rejected(self):
        with self.assertRaisesRegex(SourceListError, "does not exactly match"):
            verify_makefile_sources(
                VALID,
                "Tweak.xm ProtectedAppCore.m ProtectedAppLockViewController.m Hidden.m\n",
            )

    def test_expanded_output_with_extra_lines_is_rejected(self):
        with self.assertRaisesRegex(SourceListError, "exactly one"):
            verify_makefile_sources(VALID, "Theos diagnostic\nTweak.xm\n")


if __name__ == "__main__":
    unittest.main()
