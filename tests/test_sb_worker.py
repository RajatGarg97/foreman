"""Tests for scripts/sb_worker.py

Run with:  python3 -m unittest tests/test_sb_worker.py -v
"""
from __future__ import annotations

import json
import os
import pathlib
import sys
import tempfile
import unittest
from unittest.mock import patch

REPO_ROOT = pathlib.Path(__file__).parent.parent
SCRIPTS = REPO_ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))

import sb_worker as sw  # noqa: E402


# ---------------------------------------------------------------------------
# extract_code
# ---------------------------------------------------------------------------

class TestExtractCode(unittest.TestCase):

    def test_extracts_simple_python_block(self):
        response = "Here is the code:\n```python\ndef hello():\n    return 42\n```\n"
        code = sw.extract_code(response, "python")
        self.assertEqual(code, "def hello():\n    return 42")

    def test_extracts_block_without_language_tag(self):
        response = "```\ndef hello():\n    pass\n```"
        code = sw.extract_code(response, None)
        self.assertIsNotNone(code)
        self.assertIn("def hello", code)

    def test_rejects_wrong_language_fence(self):
        # Expected python but model wrote javascript fence.
        response = "```javascript\nconsole.log('hi');\n```"
        code = sw.extract_code(response, "python")
        self.assertIsNone(code)

    def test_accepts_no_lang_fence_even_with_expected_lang(self):
        # A fence with no language tag should always be accepted.
        response = "```\ndef foo(): pass\n```"
        code = sw.extract_code(response, "python")
        self.assertIsNotNone(code)

    def test_handles_four_backtick_fence(self):
        # Four-backtick fence used when code itself contains triple backticks.
        inner = "x = '```'\nprint(x)"
        response = f"````python\n{inner}\n````"
        code = sw.extract_code(response, "python")
        self.assertEqual(code, inner)

    def test_returns_none_when_no_fence_present(self):
        response = "Here is your code: def hello(): return 1"
        self.assertIsNone(sw.extract_code(response, "python"))

    def test_returns_none_for_empty_response(self):
        self.assertIsNone(sw.extract_code("", "python"))

    def test_picks_first_matching_block_when_multiple_present(self):
        response = "```python\ndef first(): pass\n```\n```python\ndef second(): pass\n```"
        code = sw.extract_code(response, "python")
        self.assertIn("first", code)

    def test_language_alias_matching(self):
        # "py" is an alias for python.
        response = "```py\ndef foo(): pass\n```"
        code = sw.extract_code(response, "python")
        self.assertIsNotNone(code)

    def test_extracts_block_without_newline_before_closing_fence(self):
        # Models often omit the newline before the closing fence.
        response = "```python\nx = 1```"
        code = sw.extract_code(response, "python")
        self.assertEqual(code, "x = 1")

    def test_extracts_block_with_crlf_line_endings(self):
        response = "```python\r\ndef hello():\r\n    return 1\r\n```"
        code = sw.extract_code(response, "python")
        self.assertIsNotNone(code)
        self.assertIn("def hello", code)


# ---------------------------------------------------------------------------
# _chat_url — remote/local URL construction
# ---------------------------------------------------------------------------

class TestChatUrl(unittest.TestCase):

    def test_local_ollama_appends_v1_chat_completions(self):
        url = sw._chat_url({
            "endpoint": "http://localhost:11434",
            "is_local": True,
        })
        self.assertEqual(url, "http://localhost:11434/v1/chat/completions")

    def test_local_lmstudio_appends_v1_chat_completions(self):
        url = sw._chat_url({"endpoint": "http://localhost:1234"})
        self.assertEqual(url, "http://localhost:1234/v1/chat/completions")

    def test_local_llamacpp_appends_v1_chat_completions(self):
        url = sw._chat_url({"endpoint": "http://localhost:8080"})
        self.assertEqual(url, "http://localhost:8080/v1/chat/completions")

    def test_groq_does_not_double_v1(self):
        url = sw._chat_url({"endpoint": "https://api.groq.com/openai/v1"})
        self.assertEqual(url, "https://api.groq.com/openai/v1/chat/completions")

    def test_together_does_not_double_v1(self):
        url = sw._chat_url({"endpoint": "https://api.together.xyz/v1"})
        self.assertEqual(url, "https://api.together.xyz/v1/chat/completions")

    def test_openai_does_not_double_v1(self):
        url = sw._chat_url({"endpoint": "https://api.openai.com/v1"})
        self.assertEqual(url, "https://api.openai.com/v1/chat/completions")

    def test_gemini_openai_compat_path(self):
        url = sw._chat_url({
            "endpoint": "https://generativelanguage.googleapis.com/v1beta/openai",
        })
        self.assertEqual(
            url,
            "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
        )

    def test_strips_trailing_slash_on_endpoint(self):
        url = sw._chat_url({"endpoint": "https://api.openai.com/v1/"})
        self.assertEqual(url, "https://api.openai.com/v1/chat/completions")


# ---------------------------------------------------------------------------
# check_expect_pattern
# ---------------------------------------------------------------------------

class TestCheckExpectPattern(unittest.TestCase):

    def test_matches_valid_regex(self):
        self.assertTrue(sw.check_expect_pattern("def parse_args(argv):", r"def \w+"))

    def test_fails_when_pattern_absent(self):
        self.assertFalse(sw.check_expect_pattern("class Foo: pass", r"def \w+"))

    def test_falls_back_to_literal_on_invalid_regex(self):
        # "[invalid" is not valid regex — should be treated as literal string.
        code = "x = [invalid"
        self.assertTrue(sw.check_expect_pattern(code, "[invalid"))

    def test_literal_string_match(self):
        self.assertTrue(sw.check_expect_pattern("class Parser:", "class Parser"))

    def test_literal_string_no_match(self):
        self.assertFalse(sw.check_expect_pattern("class Foo:", "class Parser"))


# ---------------------------------------------------------------------------
# validate_python
# ---------------------------------------------------------------------------

class TestValidatePython(unittest.TestCase):

    def test_valid_python_returns_none(self):
        code = "def hello():\n    return 42\n"
        self.assertIsNone(sw.validate_python(code))

    def test_syntax_error_returns_message(self):
        code = "def hello(\n    return 42\n"  # missing closing paren
        result = sw.validate_python(code)
        self.assertIsNotNone(result)
        self.assertIsInstance(result, str)
        self.assertTrue(len(result) > 0)

    def test_empty_file_is_valid(self):
        self.assertIsNone(sw.validate_python(""))

    def test_valid_class_returns_none(self):
        code = "class Foo:\n    def __init__(self):\n        self.x = 1\n"
        self.assertIsNone(sw.validate_python(code))


# ---------------------------------------------------------------------------
# validate_bash
# ---------------------------------------------------------------------------

class TestValidateBash(unittest.TestCase):

    def test_valid_bash_returns_none(self):
        import shutil
        if not shutil.which("bash"):
            self.skipTest("bash not available")
        code = "#!/usr/bin/env bash\necho hello\n"
        self.assertIsNone(sw.validate_bash(code))

    def test_syntax_error_returns_message(self):
        import shutil
        if not shutil.which("bash"):
            self.skipTest("bash not available")
        code = "if [ -z $VAR\necho bad\n"  # missing 'then' and 'fi'
        result = sw.validate_bash(code)
        self.assertIsNotNone(result)


# ---------------------------------------------------------------------------
# write_atomic
# ---------------------------------------------------------------------------

class TestWriteAtomic(unittest.TestCase):

    def test_creates_file_with_correct_content(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            out = pathlib.Path(tmpdir) / "output.py"
            sw.write_atomic(out, "print('hello')")
            self.assertTrue(out.exists())
            self.assertEqual(out.read_text(), "print('hello')")

    def test_creates_bak_when_file_exists(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            out = pathlib.Path(tmpdir) / "output.py"
            out.write_text("old content")
            sw.write_atomic(out, "new content", backup=True)
            bak = out.with_suffix(".py.bak")
            self.assertTrue(bak.exists())
            self.assertEqual(bak.read_text(), "old content")
            self.assertEqual(out.read_text(), "new content")

    def test_no_bak_when_backup_false(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            out = pathlib.Path(tmpdir) / "output.py"
            out.write_text("old content")
            sw.write_atomic(out, "new content", backup=False)
            bak = out.with_suffix(".py.bak")
            self.assertFalse(bak.exists())

    def test_creates_parent_directories(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            out = pathlib.Path(tmpdir) / "a" / "b" / "output.py"
            sw.write_atomic(out, "x = 1")
            self.assertTrue(out.exists())

    def test_no_bak_when_file_does_not_exist(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            out = pathlib.Path(tmpdir) / "fresh.py"
            sw.write_atomic(out, "x = 1", backup=True)
            bak = out.with_suffix(".py.bak")
            self.assertFalse(bak.exists())


# ---------------------------------------------------------------------------
# run_worker — retry logic
# ---------------------------------------------------------------------------

class TestRunWorkerRetry(unittest.TestCase):
    """Test the retry loop without any network calls."""

    def _make_args(self, tmpdir: str, expect: str | None = None,
                   stream: bool = False, no_validate: bool = True,
                   no_backup: bool = True) -> sw.argparse.Namespace:
        spec = pathlib.Path(tmpdir) / "spec.md"
        spec.write_text("# Task: test")
        out = pathlib.Path(tmpdir) / "output.py"
        return sw.parse_args([
            "--task", str(spec),
            "--out", str(out),
            *(["--expect", expect] if expect else []),
            *(["--stream"] if stream else []),
            *(["--no-validate"] if no_validate else []),
            *(["--no-backup"] if no_backup else []),
        ])

    def _fake_backend(self):
        return {
            "name": "test-ollama",
            "endpoint": "http://localhost:11434",
            "model": "llama3:8b",
            "api_type": "openai",
            "is_local": True,
        }

    def test_exits_0_on_first_success(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            args = self._make_args(tmpdir)
            good_response = "```python\ndef hello(): return 1\n```"
            with patch.object(sw, "detect_backend", return_value=self._fake_backend()), \
                 patch.object(sw, "call_model", return_value=(good_response, {})):
                code = sw.run_worker(args)
            self.assertEqual(code, 0)

    def test_exits_1_after_max_retries_with_no_code_block(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            args = self._make_args(tmpdir)
            bad_response = "I cannot write that code."
            with patch.object(sw, "detect_backend", return_value=self._fake_backend()), \
                 patch.object(sw, "call_model", return_value=(bad_response, {})):
                code = sw.run_worker(args)
            self.assertEqual(code, 1)

    def test_exits_5_after_max_retries_with_missing_expect(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            args = self._make_args(tmpdir, expect="def parse_args")
            bad_response = "```python\ndef something_else(): pass\n```"
            with patch.object(sw, "detect_backend", return_value=self._fake_backend()), \
                 patch.object(sw, "call_model", return_value=(bad_response, {})):
                code = sw.run_worker(args)
            self.assertEqual(code, 5)

    def test_retries_on_missing_expect_pattern_then_succeeds(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            args = self._make_args(tmpdir, expect="def parse_args")
            bad_response = "```python\ndef something_else(): pass\n```"
            good_response = "```python\ndef parse_args(argv): pass\n```"
            responses = iter([(bad_response, {}), (good_response, {})])
            with patch.object(sw, "detect_backend", return_value=self._fake_backend()), \
                 patch.object(sw, "call_model", side_effect=lambda *a, **kw: next(responses)):
                code = sw.run_worker(args)
            self.assertEqual(code, 0)

    def test_exits_2_when_no_backend_found(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            args = self._make_args(tmpdir)
            with patch.object(sw, "detect_backend",
                              side_effect=sw.WorkerError("no backend", exit_code=2)):
                code = sw.run_worker(args)
            self.assertEqual(code, 2)

    def test_exits_2_when_spec_file_missing(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            args = self._make_args(tmpdir)
            # Delete the spec file after creating args.
            pathlib.Path(args.task).unlink()
            code = sw.run_worker(args)
            self.assertEqual(code, 2)

    def test_retry_includes_previous_error_in_messages(self):
        """Verify the retry prompt includes the failure reason."""
        with tempfile.TemporaryDirectory() as tmpdir:
            args = self._make_args(tmpdir, expect="def target")
            bad = "```python\ndef wrong(): pass\n```"
            good = "```python\ndef target(): pass\n```"
            captured_messages: list[list] = []
            responses = iter([bad, good])
            responses = iter([(bad, {}), (good, {})])

            def capture_call(backend, messages, stream=False, timeout=120):
                captured_messages.append(list(messages))
                return next(responses)

            with patch.object(sw, "detect_backend", return_value=self._fake_backend()), \
                 patch.object(sw, "call_model", side_effect=capture_call):
                code = sw.run_worker(args)

            self.assertEqual(code, 0)
            # Second call should have the error in the messages.
            self.assertGreater(len(captured_messages), 1)
            retry_messages = captured_messages[1]
            last_user_msg = next(
                m["content"] for m in reversed(retry_messages) if m["role"] == "user"
            )
            self.assertIn("rejected", last_user_msg)


# ---------------------------------------------------------------------------
# _format_context_snippet  — HIGH bug #3 regression
# ---------------------------------------------------------------------------

class TestFormatContextSnippet(unittest.TestCase):

    def test_uses_equals_delimiters_not_backticks(self):
        result = sw._format_context_snippet("foo.py", "some code")
        self.assertNotIn("```", result)
        self.assertIn("=== Context: foo.py ===", result)
        self.assertIn("=== End: foo.py ===", result)

    def test_content_with_triple_backticks_does_not_affect_delimiter(self):
        """Context containing ``` must not break code extraction regex."""
        content = "Here is a ```code``` example"
        result = sw._format_context_snippet("doc.md", content)
        # The === delimiters must still be intact.
        self.assertTrue(result.startswith("=== Context: doc.md ==="))
        self.assertTrue(result.endswith("=== End: doc.md ==="))
        # The content is preserved verbatim.
        self.assertIn(content, result)

    def test_context_snippet_not_matched_by_extract_code(self):
        """extract_code must not extract from === context delimiters.

        The === markers themselves do not look like code fences. If the context
        file content happens to contain backtick fences those are real fences
        and will be found — but the === wrapper itself must not create a match.
        """
        # Context file with NO backtick fences — only the === delimiters.
        snippet = sw._format_context_snippet("ctx.py", "plain text content only")
        # extract_code must return None: no backtick fence present.
        self.assertIsNone(sw.extract_code(snippet, "python"))

    def test_equals_delimiters_do_not_create_extra_code_block(self):
        """When a real model response has both the context echoed back and a
        real code block, extract_code must return the FIRST real fence,
        which comes from the model's actual output, not from === markers."""
        context_section = sw._format_context_snippet("ctx.py", "plain context")
        real_code_block = "```python\ndef real_impl(): return 42\n```"
        # Simulate a model response that echoes context first then gives real code.
        full_response = context_section + "\n" + real_code_block
        code = sw.extract_code(full_response, "python")
        self.assertIsNotNone(code)
        self.assertIn("real_impl", code)

    def test_run_worker_uses_safe_context_injection(self):
        """Verify run_worker builds context snippets with _format_context_snippet."""
        with tempfile.TemporaryDirectory() as tmpdir:
            # Spec file
            spec = pathlib.Path(tmpdir) / "spec.md"
            spec.write_text("# Task: test")
            # Context file containing triple backticks
            ctx = pathlib.Path(tmpdir) / "ctx.md"
            ctx.write_text("See ```code``` here")
            out = pathlib.Path(tmpdir) / "output.py"

            args = sw.parse_args([
                "--task", str(spec),
                "--out", str(out),
                "--context", str(ctx),
                "--no-validate", "--no-backup",
            ])

            good_response = "```python\ndef hello(): return 1\n```"
            captured_messages: list[list] = []

            def capture_call(backend, messages, stream=False, timeout=120):
                captured_messages.append(list(messages))
                return good_response, {}

            backend = {
                "name": "test", "endpoint": "http://localhost:11434",
                "model": "llama3:8b", "api_type": "openai", "is_local": True,
            }
            with patch.object(sw, "detect_backend", return_value=backend), \
                 patch.object(sw, "call_model", side_effect=capture_call):
                sw.run_worker(args)

            # The user message must not contain raw backtick fences wrapping the context.
            user_msg = captured_messages[0][1]["content"]
            # === delimiters must be present.
            self.assertIn("=== Context: ctx.md ===", user_msg)
            # Triple-backtick fences must NOT wrap the context.
            # (The response itself may contain them, but the context injection should not.)
            # We check that the context section uses === not ```.
            ctx_section_start = user_msg.index("=== Context: ctx.md ===")
            ctx_section_end = user_msg.index("=== End: ctx.md ===") + len("=== End: ctx.md ===")
            ctx_section = user_msg[ctx_section_start:ctx_section_end]
            # No standalone ``` lines acting as fences in our delimiter block.
            lines = ctx_section.splitlines()
            fence_lines = [l for l in lines if l.strip() in ("```", "````")]
            self.assertEqual(fence_lines, [])


# ---------------------------------------------------------------------------
# detect_backend — in-process detection
# ---------------------------------------------------------------------------

class TestDetectBackend(unittest.TestCase):

    def test_returns_valid_backend(self):
        with patch.object(sw.detect_worker, "detect", return_value={
            "name": "ollama", "endpoint": "http://localhost:11434",
            "model": "llama3:8b", "api_type": "openai", "is_local": True,
        }), patch.object(sw, "load_config", return_value={}):
            backend = sw.detect_backend()
        self.assertEqual(backend["model"], "llama3:8b")

    def test_raises_worker_error_when_model_is_none(self):
        """model=None must raise WorkerError, not return silently."""
        with patch.object(sw.detect_worker, "detect", return_value={
            "name": "ollama", "endpoint": "http://localhost:11434",
            "model": None, "api_type": "openai", "is_local": True,
            "error": "No models installed on ollama. Install one and retry.",
        }), patch.object(sw, "load_config", return_value={}), \
             self.assertRaises(sw.WorkerError) as ctx:
            sw.detect_backend()
        self.assertEqual(ctx.exception.exit_code, 2)
        self.assertIn("No models installed", str(ctx.exception))

    def test_raises_worker_error_when_error_key_set_without_model(self):
        with patch.object(sw.detect_worker, "detect", return_value={
            "name": "ollama", "endpoint": "http://localhost:11434",
            "model": None, "api_type": "openai", "is_local": True,
            "error": "some error",
        }), patch.object(sw, "load_config", return_value={}), \
             self.assertRaises(sw.WorkerError):
            sw.detect_backend()

    def test_raises_when_no_backend(self):
        with patch.object(sw.detect_worker, "detect", return_value=None), \
             patch.object(sw, "load_config", return_value={}), \
             self.assertRaises(sw.WorkerError):
            sw.detect_backend()

    def test_strips_api_key_from_result(self):
        with patch.object(sw.detect_worker, "detect", return_value={
            "name": "groq", "endpoint": "https://api.groq.com/openai/v1",
            "model": "llama-3.1-8b-instant", "api_type": "openai",
            "is_local": False, "api_key": "secret",
        }), patch.object(sw, "load_config", return_value={}):
            backend = sw.detect_backend()
        self.assertNotIn("api_key", backend)


# ---------------------------------------------------------------------------
# _auth_header — HIGH bug #2 regression
# ---------------------------------------------------------------------------

class TestAuthHeader(unittest.TestCase):

    def test_returns_empty_for_local_backend(self):
        backend = {"is_local": True, "name": "ollama"}
        self.assertEqual(sw._auth_header(backend), {})

    def test_reads_key_from_env_var(self):
        backend = {"is_local": False, "name": "groq"}
        with patch.dict(os.environ, {"GROQ_API_KEY": "gsk_test123"}):
            header = sw._auth_header(backend)
        self.assertEqual(header, {"Authorization": "Bearer gsk_test123"})

    def test_falls_back_to_config_when_env_var_absent(self):
        """HIGH bug #2: config-stored keys must also be found."""
        backend = {"is_local": False, "name": "groq"}
        config = {"api_keys": {"groq": "gsk_from_config"}}
        with patch.dict(os.environ, {}, clear=True), \
             patch.object(sw, "_load_config", return_value=config):
            header = sw._auth_header(backend)
        self.assertEqual(header, {"Authorization": "Bearer gsk_from_config"})

    def test_env_var_takes_priority_over_config(self):
        """Env var should win when both env var and config key are present."""
        backend = {"is_local": False, "name": "groq"}
        config = {"api_keys": {"groq": "gsk_from_config"}}
        with patch.dict(os.environ, {"GROQ_API_KEY": "gsk_from_env"}), \
             patch.object(sw, "_load_config", return_value=config):
            header = sw._auth_header(backend)
        self.assertEqual(header, {"Authorization": "Bearer gsk_from_env"})

    def test_raises_when_no_key_anywhere(self):
        backend = {"is_local": False, "name": "groq"}
        with patch.dict(os.environ, {}, clear=True), \
             patch.object(sw, "_load_config", return_value={}), \
             self.assertRaises(sw.WorkerError) as ctx:
            sw._auth_header(backend)
        self.assertEqual(ctx.exception.exit_code, 2)
        self.assertIn("GROQ_API_KEY", str(ctx.exception))

    def test_raises_with_clear_message_for_unknown_provider(self):
        backend = {"is_local": False, "name": "unknown_provider"}
        with self.assertRaises(sw.WorkerError) as ctx:
            sw._auth_header(backend)
        self.assertIn("unknown_provider", str(ctx.exception))
        self.assertEqual(ctx.exception.exit_code, 2)


# ---------------------------------------------------------------------------
# Agent integration tests — stdin, --json-output, context size warning, --root
# ---------------------------------------------------------------------------

class TestStdinSpec(unittest.TestCase):

    def _fake_backend(self):
        return {
            "name": "ollama", "endpoint": "http://localhost:11434",
            "model": "llama3:8b", "api_type": "openai", "is_local": True,
        }

    def test_stdin_spec_accepted_when_task_is_dash(self):
        import io
        with tempfile.TemporaryDirectory() as tmpdir:
            out = pathlib.Path(tmpdir) / "output.py"
            args = sw.parse_args(["--task", "-", "--out", str(out), "--no-validate", "--no-backup"])
            good_response = "```python\ndef hello(): return 1\n```"

            fake_stdin = io.StringIO("# Task: hello world")
            with patch.object(sw, "detect_backend", return_value=self._fake_backend()), \
                 patch.object(sw, "call_model", return_value=(good_response, {})), \
                 patch.object(sw.sys, "stdin", fake_stdin):
                exit_code = sw.run_worker(args)
            self.assertEqual(exit_code, 0)
            self.assertTrue(out.exists())

    def test_stdin_spec_content_passed_to_model(self):
        import io
        with tempfile.TemporaryDirectory() as tmpdir:
            out = pathlib.Path(tmpdir) / "output.py"
            args = sw.parse_args(["--task", "-", "--out", str(out), "--no-validate", "--no-backup"])
            spec_content = "# Task: build a rocket\n## Output file\noutput.py"
            good_response = "```python\npass\n```"
            captured: list[list] = []

            def cap(backend, messages, **kw):
                captured.append(messages)
                return good_response, {}

            fake_stdin = io.StringIO(spec_content)
            with patch.object(sw, "detect_backend", return_value=self._fake_backend()), \
                 patch.object(sw, "call_model", side_effect=cap), \
                 patch.object(sw.sys, "stdin", fake_stdin):
                sw.run_worker(args)

            user_msg = captured[0][1]["content"]
            self.assertIn("build a rocket", user_msg)


class TestJsonOutput(unittest.TestCase):

    def _fake_backend(self):
        return {
            "name": "groq", "endpoint": "https://api.groq.com/openai/v1",
            "model": "llama-3.1-8b-instant", "api_type": "openai", "is_local": False,
        }

    def test_json_output_written_to_stdout_on_success(self):
        import io
        with tempfile.TemporaryDirectory() as tmpdir:
            spec = pathlib.Path(tmpdir) / "spec.md"
            spec.write_text("# Task: test")
            out = pathlib.Path(tmpdir) / "output.py"
            args = sw.parse_args([
                "--task", str(spec), "--out", str(out),
                "--no-validate", "--no-backup", "--json-output",
            ])
            good_response = "```python\ndef hello(): return 1\n```"
            stdout_capture = io.StringIO()

            with patch.object(sw, "detect_backend", return_value=self._fake_backend()), \
                 patch.object(sw, "call_model", return_value=(good_response, {})), \
                 patch("sys.stdout", stdout_capture):
                exit_code = sw.run_worker(args)

            self.assertEqual(exit_code, 0)
            output = stdout_capture.getvalue().strip()
            data = json.loads(output)
            self.assertTrue(data["success"])
            self.assertIn("file", data)
            self.assertIn("worker", data)
            self.assertEqual(data["worker"]["name"], "groq")
            self.assertEqual(data["attempts"], 1)
            self.assertEqual(data["retries"], [])

    def test_json_output_includes_error_on_failure(self):
        import io
        with tempfile.TemporaryDirectory() as tmpdir:
            spec = pathlib.Path(tmpdir) / "spec.md"
            spec.write_text("# Task: test")
            out = pathlib.Path(tmpdir) / "output.py"
            args = sw.parse_args([
                "--task", str(spec), "--out", str(out),
                "--no-validate", "--no-backup", "--json-output",
            ])
            bad_response = "I cannot write that code."
            stdout_capture = io.StringIO()

            with patch.object(sw, "detect_backend", return_value=self._fake_backend()), \
                 patch.object(sw, "call_model", return_value=(bad_response, {})), \
                 patch("sys.stdout", stdout_capture):
                exit_code = sw.run_worker(args)

            self.assertEqual(exit_code, 1)
            data = json.loads(stdout_capture.getvalue().strip())
            self.assertFalse(data["success"])
            self.assertIn("error", data)


class TestContextSizeWarning(unittest.TestCase):

    def test_warning_printed_when_context_exceeds_threshold(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            spec = pathlib.Path(tmpdir) / "spec.md"
            spec.write_text("# Task: test")
            # Create a context file larger than 32KB
            big_ctx = pathlib.Path(tmpdir) / "big.py"
            big_ctx.write_text("x = 1\n" * 10000)  # ~60KB
            out = pathlib.Path(tmpdir) / "output.py"
            args = sw.parse_args([
                "--task", str(spec), "--out", str(out),
                "--context", str(big_ctx),
                "--no-validate", "--no-backup",
            ])
            good_response = "```python\npass\n```"
            stderr_lines: list[str] = []

            def fake_backend():
                return {
                    "name": "ollama", "endpoint": "http://localhost:11434",
                    "model": "llama3:8b", "api_type": "openai", "is_local": True,
                }

            import io
            stderr_cap = io.StringIO()
            with patch.object(sw, "detect_backend", return_value=fake_backend()), \
                 patch.object(sw, "call_model", return_value=(good_response, {})), \
                 patch("sys.stderr", stderr_cap):
                sw.run_worker(args)

            self.assertIn("WARNING", stderr_cap.getvalue())
            self.assertIn("context size", stderr_cap.getvalue())


class TestRootFlag(unittest.TestCase):

    def test_root_flag_resolves_relative_paths(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = pathlib.Path(tmpdir)
            tasks = root / "tasks"
            tasks.mkdir()
            spec = tasks / "spec.md"
            spec.write_text("# Task: test")
            out_relative = "src/output.py"

            args = sw.parse_args([
                "--task", "tasks/spec.md",
                "--out", out_relative,
                "--root", str(root),
                "--no-validate", "--no-backup",
            ])
            good_response = "```python\ndef hello(): return 1\n```"

            def fake_backend():
                return {
                    "name": "ollama", "endpoint": "http://localhost:11434",
                    "model": "llama3:8b", "api_type": "openai", "is_local": True,
                }

            with patch.object(sw, "detect_backend", return_value=fake_backend()), \
                 patch.object(sw, "call_model", return_value=(good_response, {})):
                exit_code = sw.run_worker(args)

            self.assertEqual(exit_code, 0)
            self.assertTrue((root / out_relative).exists())


class TestUtf8Reads(unittest.TestCase):

    def test_binary_context_exits_2(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            spec = pathlib.Path(tmpdir) / "spec.md"
            spec.write_text("# Task: test", encoding="utf-8")
            ctx = pathlib.Path(tmpdir) / "blob.bin"
            ctx.write_bytes(b"\xff\xfe binary \x00 data")
            out = pathlib.Path(tmpdir) / "output.py"
            args = sw.parse_args([
                "--task", str(spec),
                "--out", str(out),
                "--context", str(ctx),
                "--no-validate", "--no-backup",
            ])
            exit_code = sw.run_worker(args)
            self.assertEqual(exit_code, 2)


# ---------------------------------------------------------------------------
# TestCostTracking — estimate_cost, append_usage_log, json-output usage field
# ---------------------------------------------------------------------------

class TestCostTracking(unittest.TestCase):

    def _fake_local_backend(self):
        return {
            "name": "ollama", "endpoint": "http://localhost:11434",
            "model": "llama3:8b", "api_type": "openai", "is_local": True,
        }

    def _fake_remote_backend(self):
        return {
            "name": "groq", "endpoint": "https://api.groq.com/openai/v1",
            "model": "llama-3.1-8b-instant", "api_type": "openai", "is_local": False,
        }

    # --- estimate_cost ---

    def test_estimate_cost_local_is_always_zero(self):
        usage = {"prompt_tokens": 1000, "completion_tokens": 500}
        cost = sw.estimate_cost(self._fake_local_backend(), usage)
        self.assertEqual(cost, 0.0)

    def test_estimate_cost_groq_known_model(self):
        # groq / llama-3.1-8b-instant: $0.05/1M in, $0.08/1M out
        usage = {"prompt_tokens": 1_000_000, "completion_tokens": 1_000_000}
        cost = sw.estimate_cost(self._fake_remote_backend(), usage)
        self.assertAlmostEqual(cost, 0.13, places=5)

    def test_estimate_cost_unknown_model_returns_zero(self):
        backend = {
            "name": "unknown_provider", "model": "some-model",
            "is_local": False, "endpoint": "http://example.com",
        }
        cost = sw.estimate_cost(backend, {"prompt_tokens": 1000, "completion_tokens": 500})
        self.assertEqual(cost, 0.0)

    def test_estimate_cost_zero_tokens_is_zero(self):
        cost = sw.estimate_cost(self._fake_remote_backend(), {})
        self.assertEqual(cost, 0.0)

    # --- append_usage_log ---

    def test_append_usage_log_writes_valid_jsonl(self):
        import os
        with tempfile.TemporaryDirectory() as tmpdir:
            log_path = pathlib.Path(tmpdir) / "usage.jsonl"
            entry = {"ts": "2026-07-26T10:00:00Z", "provider": "groq",
                     "model": "llama-3.1-8b-instant", "cost_usd": 0.0001}
            # Temporarily redirect USAGE_LOG_PATH
            import scripts.sb_worker as sw2
            orig = sw2.USAGE_LOG_PATH
            sw2.USAGE_LOG_PATH = log_path
            try:
                sw2.append_usage_log(entry)
            finally:
                sw2.USAGE_LOG_PATH = orig
            self.assertTrue(log_path.exists())
            lines = log_path.read_text().strip().splitlines()
            self.assertEqual(len(lines), 1)
            parsed = json.loads(lines[0])
            self.assertEqual(parsed["provider"], "groq")

    def test_append_usage_log_never_raises_on_bad_path(self):
        import scripts.sb_worker as sw2
        orig = sw2.USAGE_LOG_PATH
        # Point at a path that cannot be created (file where dir should be)
        sw2.USAGE_LOG_PATH = pathlib.Path("/dev/null/impossible/path/usage.jsonl")
        try:
            sw2.append_usage_log({"ts": "x"})  # must not raise
        finally:
            sw2.USAGE_LOG_PATH = orig

    # --- run_worker json-output includes usage ---

    def test_json_output_includes_usage_field(self):
        import io
        with tempfile.TemporaryDirectory() as tmpdir:
            spec = pathlib.Path(tmpdir) / "spec.md"
            spec.write_text("# Task: test")
            out = pathlib.Path(tmpdir) / "output.py"
            args = sw.parse_args([
                "--task", str(spec), "--out", str(out),
                "--no-validate", "--no-backup", "--json-output",
            ])
            good_response = "```python\ndef hello(): return 1\n```"
            fake_usage = {"prompt_tokens": 100, "completion_tokens": 50, "total_tokens": 150}
            stdout_cap = io.StringIO()

            with patch.object(sw, "detect_backend", return_value=self._fake_remote_backend()), \
                 patch.object(sw, "call_model", return_value=(good_response, fake_usage)), \
                 patch.object(sw, "append_usage_log", return_value=None), \
                 patch("sys.stdout", stdout_cap):
                exit_code = sw.run_worker(args)

            self.assertEqual(exit_code, 0)
            data = json.loads(stdout_cap.getvalue().strip())
            self.assertIn("usage", data)
            self.assertEqual(data["usage"]["prompt_tokens"], 100)
            self.assertEqual(data["usage"]["completion_tokens"], 50)
            self.assertIn("cost_usd", data["usage"])


if __name__ == "__main__":
    unittest.main()
