"""Tests for scripts/setup.py and scripts/backend_util.py config helpers.

Run with:  python3 -m unittest tests/test_setup.py -v
"""
from __future__ import annotations

import io
import json
import pathlib
import sys
import tempfile
import unittest
from unittest.mock import patch

REPO_ROOT = pathlib.Path(__file__).parent.parent
SCRIPTS = REPO_ROOT / "scripts"
# Import the same top-level modules the CLI scripts use (avoid scripts.* dual import).
sys.path.insert(0, str(SCRIPTS))

import backend_util as bu  # noqa: E402
import setup  # noqa: E402


# ---------------------------------------------------------------------------
# Config helpers (backend_util)
# ---------------------------------------------------------------------------

class TestConfigHelpers(unittest.TestCase):

    def test_save_and_load_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            cfg_path = pathlib.Path(tmpdir) / "sub" / "config.json"
            with patch.object(bu, "CONFIG_PATH", cfg_path):
                cfg = {"preferred_remote": "groq", "remote_models": {"groq": "llama-3.3-70b"}}
                bu.save_config(cfg)
                loaded = bu.load_config()
            self.assertEqual(loaded, cfg)

    def test_load_returns_empty_when_no_file(self):
        with patch.object(bu, "CONFIG_PATH", pathlib.Path("/no/such/config.json")):
            self.assertEqual(bu.load_config(), {})

    def test_load_returns_empty_on_corrupt_json(self):
        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
            f.write("{bad json")
            tmp = pathlib.Path(f.name)
        try:
            with patch.object(bu, "CONFIG_PATH", tmp):
                self.assertEqual(bu.load_config(), {})
        finally:
            tmp.unlink()

    def test_save_creates_parent_directories(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            cfg_path = pathlib.Path(tmpdir) / "a" / "b" / "config.json"
            with patch.object(bu, "CONFIG_PATH", cfg_path):
                bu.save_config({"x": 1})
            self.assertTrue(cfg_path.exists())

    def test_save_sets_owner_only_permissions(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            cfg_path = pathlib.Path(tmpdir) / "config.json"
            with patch.object(bu, "CONFIG_PATH", cfg_path):
                bu.save_config({"api_keys": {"groq": "secret"}})
            mode = cfg_path.stat().st_mode & 0o777
            self.assertEqual(mode, 0o600)


# ---------------------------------------------------------------------------
# pick_local_model
# ---------------------------------------------------------------------------

class TestPickLocalModel(unittest.TestCase):

    def test_prefers_explicit_preferred(self):
        models = ["nomic-embed-text", "llama3:8b", "gemma2:2b"]
        self.assertEqual(bu.pick_local_model(models, preferred="llama3:8b"), "llama3:8b")

    def test_skips_embedding_models(self):
        models = ["nomic-embed-text", "llama3.2:3b"]
        self.assertEqual(bu.pick_local_model(models), "llama3.2:3b")

    def test_prefers_instruct_and_smaller(self):
        models = ["llama3:70b", "llama3:8b-instruct", "mistral:7b"]
        self.assertEqual(bu.pick_local_model(models), "llama3:8b-instruct")

    def test_falls_back_when_all_non_chat(self):
        models = ["nomic-embed-text", "whisper"]
        chosen = bu.pick_local_model(models)
        self.assertIn(chosen, models)


# ---------------------------------------------------------------------------
# cmd_prefer_remote
# ---------------------------------------------------------------------------

class TestCmdPreferRemote(unittest.TestCase):

    def test_valid_provider_saves_preference(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            cfg_path = pathlib.Path(tmpdir) / "config.json"
            with patch.object(bu, "CONFIG_PATH", cfg_path):
                result = setup.cmd_prefer_remote("groq")
            self.assertEqual(result, 0)
            saved = json.loads(cfg_path.read_text())
            self.assertEqual(saved["preferred_remote"], "groq")

    def test_invalid_provider_returns_1(self):
        result = setup.cmd_prefer_remote("nonexistent-llm")
        self.assertEqual(result, 1)

    def test_preserves_existing_config_fields(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            cfg_path = pathlib.Path(tmpdir) / "config.json"
            cfg_path.write_text(json.dumps({"remote_models": {"groq": "custom"}}))
            with patch.object(bu, "CONFIG_PATH", cfg_path):
                setup.cmd_prefer_remote("together")
                loaded = json.loads(cfg_path.read_text())
            self.assertEqual(loaded["preferred_remote"], "together")
            self.assertEqual(loaded["remote_models"]["groq"], "custom")


# ---------------------------------------------------------------------------
# cmd_remote_model
# ---------------------------------------------------------------------------

class TestCmdRemoteModel(unittest.TestCase):

    def test_valid_provider_and_model_saves(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            cfg_path = pathlib.Path(tmpdir) / "config.json"
            with patch.object(bu, "CONFIG_PATH", cfg_path):
                result = setup.cmd_remote_model("gemini", "gemini-2.0-flash-lite")
            self.assertEqual(result, 0)
            saved = json.loads(cfg_path.read_text())
            self.assertEqual(saved["remote_models"]["gemini"], "gemini-2.0-flash-lite")

    def test_invalid_provider_returns_1(self):
        result = setup.cmd_remote_model("notreal", "some-model")
        self.assertEqual(result, 1)

    def test_can_override_multiple_providers(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            cfg_path = pathlib.Path(tmpdir) / "config.json"
            with patch.object(bu, "CONFIG_PATH", cfg_path):
                setup.cmd_remote_model("groq", "model-a")
                setup.cmd_remote_model("openai", "model-b")
                loaded = json.loads(cfg_path.read_text())
            self.assertEqual(loaded["remote_models"]["groq"], "model-a")
            self.assertEqual(loaded["remote_models"]["openai"], "model-b")


# ---------------------------------------------------------------------------
# cmd_prefer_local_model
# ---------------------------------------------------------------------------

class TestCmdPreferLocalModel(unittest.TestCase):

    def test_saves_preferred_local_model(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            cfg_path = pathlib.Path(tmpdir) / "config.json"
            with patch.object(bu, "CONFIG_PATH", cfg_path):
                result = setup.cmd_prefer_local_model("llama3.2:3b")
            self.assertEqual(result, 0)
            saved = json.loads(cfg_path.read_text())
            self.assertEqual(saved["preferred_local_model"], "llama3.2:3b")


# ---------------------------------------------------------------------------
# cmd_set_api_key / unset
# ---------------------------------------------------------------------------

class TestCmdApiKey(unittest.TestCase):

    def test_set_and_unset_api_key(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            cfg_path = pathlib.Path(tmpdir) / "config.json"
            with patch.object(bu, "CONFIG_PATH", cfg_path):
                self.assertEqual(setup.cmd_set_api_key("groq", "gsk_test"), 0)
                saved = json.loads(cfg_path.read_text())
                self.assertEqual(saved["api_keys"]["groq"], "gsk_test")
                self.assertEqual(cfg_path.stat().st_mode & 0o777, 0o600)

                self.assertEqual(setup.cmd_unset_api_key("groq"), 0)
                saved = json.loads(cfg_path.read_text())
                self.assertNotIn("api_keys", saved)

    def test_set_api_key_invalid_provider(self):
        self.assertEqual(setup.cmd_set_api_key("nope", "x"), 1)

    def test_show_config_redacts_keys(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            cfg_path = pathlib.Path(tmpdir) / "config.json"
            cfg_path.write_text(json.dumps({"api_keys": {"groq": "secret"}}))
            buf = io.StringIO()
            with patch.object(bu, "CONFIG_PATH", cfg_path), \
                 patch("sys.stdout", buf):
                setup.cmd_show_config()
            self.assertIn("***", buf.getvalue())
            self.assertNotIn("secret", buf.getvalue())


# ---------------------------------------------------------------------------
# cmd_show_config
# ---------------------------------------------------------------------------

class TestCmdShowConfig(unittest.TestCase):

    def test_exits_0_when_no_config(self):
        with patch.object(bu, "CONFIG_PATH", pathlib.Path("/no/such/config.json")):
            result = setup.cmd_show_config()
        self.assertEqual(result, 0)

    def test_exits_0_with_config(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            cfg_path = pathlib.Path(tmpdir) / "config.json"
            cfg_path.write_text(json.dumps({"preferred_remote": "groq"}))
            with patch.object(bu, "CONFIG_PATH", cfg_path):
                result = setup.cmd_show_config()
        self.assertEqual(result, 0)


if __name__ == "__main__":
    unittest.main()
