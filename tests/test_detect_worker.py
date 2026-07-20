"""Tests for scripts/detect_worker.py

Run with:  python3 -m unittest tests/test_detect_worker.py -v
"""
from __future__ import annotations

import json
import os
import pathlib
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

REPO_ROOT = pathlib.Path(__file__).parent.parent
SCRIPTS = REPO_ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))

import backend_util as bu  # noqa: E402
import detect_worker as dw  # noqa: E402


def _make_urlopen_response(body: bytes):
    mock = MagicMock()
    mock.read.return_value = body
    mock.__enter__ = lambda s: mock
    mock.__exit__ = MagicMock(return_value=False)
    return mock


class TestGetJson(unittest.TestCase):

    def test_returns_parsed_dict_on_success(self):
        resp = _make_urlopen_response(b'{"ok": true}')
        with patch("urllib.request.urlopen", return_value=resp):
            result = bu.get_json("http://localhost:11434/api/tags")
        self.assertEqual(result, {"ok": True})

    def test_returns_none_on_url_error(self):
        import urllib.error
        with patch("urllib.request.urlopen", side_effect=urllib.error.URLError("refused")):
            self.assertIsNone(bu.get_json("http://localhost:11434/api/tags"))

    def test_returns_none_on_timeout(self):
        import socket
        with patch("urllib.request.urlopen", side_effect=socket.timeout()):
            self.assertIsNone(bu.get_json("http://localhost:11434/api/tags"))

    def test_returns_none_on_invalid_json(self):
        resp = _make_urlopen_response(b"not json")
        with patch("urllib.request.urlopen", return_value=resp):
            self.assertIsNone(bu.get_json("http://localhost:11434/api/tags"))


class TestDetectLocal(unittest.TestCase):

    def test_picks_ollama_when_running_with_models(self):
        with patch.object(dw, "list_models_ollama", return_value=["llama3:8b", "gemma:2b"]), \
             patch.object(dw, "list_models_openai", return_value=None), \
             patch.object(dw, "load_config", return_value={}):
            result = dw.detect_local()
        self.assertIsNotNone(result)
        self.assertEqual(result["name"], "ollama")
        self.assertEqual(result["model"], "gemma:2b")
        self.assertTrue(result["is_local"])
        self.assertEqual(result["api_type"], "openai")

    def test_skips_ollama_when_not_running_falls_to_lmstudio(self):
        def side_effect(url, *a, **kw):
            if "11434" in url:
                return None
            return ["mistral"]

        with patch.object(dw, "list_models_ollama", return_value=None), \
             patch.object(dw, "list_models_openai", side_effect=side_effect), \
             patch.object(dw, "load_config", return_value={}):
            result = dw.detect_local()
        self.assertIsNotNone(result)
        self.assertEqual(result["name"], "lmstudio")

    def test_returns_none_when_no_local_servers_running(self):
        with patch.object(dw, "list_models_ollama", return_value=None), \
             patch.object(dw, "list_models_openai", return_value=None):
            self.assertIsNone(dw.detect_local())

    def test_returns_error_entry_when_server_running_but_no_models(self):
        with patch.object(dw, "list_models_ollama", return_value=[]), \
             patch.object(dw, "list_models_openai", return_value=None):
            result = dw.detect_local()
        self.assertIsNotNone(result)
        self.assertIsNone(result["model"])
        self.assertIn("error", result)

    def test_respects_preferred_local_model_from_config(self):
        fake_config = {"preferred_local_model": "gemma:2b"}
        with patch.object(dw, "list_models_ollama", return_value=["llama3:8b", "gemma:2b"]), \
             patch.object(dw, "list_models_openai", return_value=None), \
             patch.object(dw, "load_config", return_value=fake_config):
            result = dw.detect_local()
        self.assertEqual(result["model"], "gemma:2b")

    def test_falls_back_to_heuristic_when_preferred_not_installed(self):
        fake_config = {"preferred_local_model": "nonexistent:7b"}
        with patch.object(dw, "list_models_ollama", return_value=["llama3:8b", "nomic-embed-text"]), \
             patch.object(dw, "list_models_openai", return_value=None), \
             patch.object(dw, "load_config", return_value=fake_config):
            result = dw.detect_local()
        self.assertEqual(result["model"], "llama3:8b")

    def test_skips_embedding_models_by_default(self):
        with patch.object(dw, "list_models_ollama",
                          return_value=["nomic-embed-text", "llama3.2:3b-instruct"]), \
             patch.object(dw, "list_models_openai", return_value=None), \
             patch.object(dw, "load_config", return_value={}):
            result = dw.detect_local()
        self.assertEqual(result["model"], "llama3.2:3b-instruct")


class TestDetectRemote(unittest.TestCase):

    def test_returns_none_when_no_env_vars_set(self):
        with patch.dict(os.environ, {}, clear=True), \
             patch.object(dw, "load_config", return_value={}):
            self.assertIsNone(dw.detect_remote())

    def test_picks_first_available_provider(self):
        env = {"GROQ_API_KEY": "gsk_test", "GEMINI_API_KEY": "gai_test"}
        with patch.dict(os.environ, env, clear=True), \
             patch.object(dw, "load_config", return_value={}):
            result = dw.detect_remote()
        self.assertEqual(result["name"], "groq")
        self.assertFalse(result["is_local"])

    def test_respects_preferred_provider(self):
        env = {"GROQ_API_KEY": "gsk_test", "GEMINI_API_KEY": "gai_test"}
        with patch.dict(os.environ, env, clear=True), \
             patch.object(dw, "load_config", return_value={}):
            result = dw.detect_remote(preferred_provider="gemini")
        self.assertEqual(result["name"], "gemini")

    def test_skips_preferred_when_key_missing(self):
        env = {"GROQ_API_KEY": "gsk_test"}
        with patch.dict(os.environ, env, clear=True), \
             patch.object(dw, "load_config", return_value={}):
            result = dw.detect_remote(preferred_provider="together")
        self.assertEqual(result["name"], "groq")

    def test_uses_model_override_from_config(self):
        env = {"GROQ_API_KEY": "gsk_test"}
        cfg = {"remote_models": {"groq": "llama-3.3-70b-versatile"}}
        with patch.dict(os.environ, env, clear=True), \
             patch.object(dw, "load_config", return_value=cfg):
            result = dw.detect_remote()
        self.assertEqual(result["model"], "llama-3.3-70b-versatile")

    def test_uses_config_api_key_when_env_absent(self):
        cfg = {"api_keys": {"groq": "gsk_from_config"}}
        with patch.dict(os.environ, {}, clear=True), \
             patch.object(dw, "load_config", return_value=cfg):
            result = dw.detect_remote()
        self.assertEqual(result["name"], "groq")
        self.assertEqual(result["api_key"], "gsk_from_config")


class TestDetect(unittest.TestCase):

    def test_local_takes_priority_over_remote(self):
        local_result = {"name": "ollama", "endpoint": "http://localhost:11434",
                        "model": "llama3:8b", "api_type": "openai",
                        "is_local": True, "available_models": ["llama3:8b"]}
        with patch.object(dw, "detect_local", return_value=local_result), \
             patch.object(dw, "detect_remote") as mock_remote:
            result = dw.detect()
        mock_remote.assert_not_called()
        self.assertEqual(result["name"], "ollama")

    def test_falls_back_to_remote_when_no_local(self):
        remote_result = {"name": "groq", "endpoint": "https://api.groq.com/openai/v1",
                         "model": "llama-3.1-8b-instant", "api_type": "openai",
                         "is_local": False}
        with patch.object(dw, "detect_local", return_value=None), \
             patch.object(dw, "detect_remote", return_value=remote_result):
            result = dw.detect()
        self.assertEqual(result["name"], "groq")

    def test_require_local_returns_none_when_only_remote_available(self):
        with patch.object(dw, "detect_local", return_value=None), \
             patch.object(dw, "detect_remote") as mock_remote:
            result = dw.detect(require_local=True)
        mock_remote.assert_not_called()
        self.assertIsNone(result)

    def test_returns_none_when_nothing_available(self):
        with patch.object(dw, "detect_local", return_value=None), \
             patch.object(dw, "detect_remote", return_value=None):
            self.assertIsNone(dw.detect())


class TestCmdDetect(unittest.TestCase):

    def test_exits_1_when_local_server_has_no_models(self):
        empty = {
            "name": "ollama",
            "endpoint": "http://localhost:11434",
            "model": None,
            "api_type": "openai",
            "is_local": True,
            "available_models": [],
            "error": "No models installed on ollama.",
        }
        with patch.object(dw, "detect", return_value=empty), \
             patch.object(dw, "load_config", return_value={}):
            code = dw._cmd_detect(require_local=False)
        self.assertEqual(code, 1)

    def test_exits_0_when_usable_backend_found(self):
        ok = {
            "name": "ollama",
            "endpoint": "http://localhost:11434",
            "model": "llama3:8b",
            "api_type": "openai",
            "is_local": True,
        }
        with patch.object(dw, "detect", return_value=ok), \
             patch.object(dw, "load_config", return_value={}):
            code = dw._cmd_detect(require_local=False)
        self.assertEqual(code, 0)


class TestLoadConfig(unittest.TestCase):

    def test_returns_empty_dict_when_no_config_file(self):
        with patch.object(bu, "CONFIG_PATH", pathlib.Path("/nonexistent/path/config.json")):
            self.assertEqual(bu.load_config(), {})

    def test_loads_valid_config(self):
        cfg = {"preferred_remote": "groq", "remote_models": {"groq": "custom-model"}}
        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
            json.dump(cfg, f)
            tmp = pathlib.Path(f.name)
        try:
            with patch.object(bu, "CONFIG_PATH", tmp):
                result = bu.load_config()
            self.assertEqual(result, cfg)
        finally:
            tmp.unlink()

    def test_returns_empty_dict_on_corrupt_json(self):
        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
            f.write("{ not valid json }")
            tmp = pathlib.Path(f.name)
        try:
            with patch.object(bu, "CONFIG_PATH", tmp):
                self.assertEqual(bu.load_config(), {})
        finally:
            tmp.unlink()


if __name__ == "__main__":
    unittest.main()
