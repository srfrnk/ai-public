import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SETUP_AGENT = Path(__file__).resolve().parent / "setup-agent.py"


class TestSetupAgentVisionConfig(unittest.TestCase):
    def _run_setup(self, extra_env=None):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        home = Path(tmp.name)
        env = os.environ.copy()
        for k in list(env):
            if k.startswith("INFERENCE_") or k.startswith("HERMES_"):
                del env[k]
        env.update(
            {
                "HOME": str(home),
                "INFERENCE_PROVIDER": "default",
                "INFERENCE_MODEL": "strata",
                "INFERENCE_BASE_URL": "http://172.17.0.1:18080/v1",
                "INFERENCE_CONTEXT_WINDOW": "262144",
                "INFERENCE_MAX_TOKENS": "32768",
                "INFERENCE_API_KEY": "none",
            }
        )
        if extra_env:
            env.update(extra_env)
        res = subprocess.run(
            [sys.executable, str(SETUP_AGENT)],
            env=env,
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertEqual(res.returncode, 0)
        return home

    def test_vision_enabled_by_default_for_crush_and_pi(self):
        home = self._run_setup()
        crushrc = (home / ".config" / "crush" / "crushrc").read_text()
        self.assertIn("--supports-images true", crushrc)

        pi_models = json.loads((home / ".pi" / "agent" / "models.json").read_text())
        model_entry = pi_models["providers"]["default"]["models"][0]
        self.assertEqual(model_entry.get("input"), ["text", "image"])

    def test_vision_can_be_disabled_via_env(self):
        home = self._run_setup({"INFERENCE_SUPPORTS_IMAGES": "false"})
        crushrc = (home / ".config" / "crush" / "crushrc").read_text()
        self.assertIn("--supports-images false", crushrc)

        pi_models = json.loads((home / ".pi" / "agent" / "models.json").read_text())
        model_entry = pi_models["providers"]["default"]["models"][0]
        self.assertEqual(model_entry.get("input"), ["text"])

    def test_entrypoint_unsets_inference_supports_images(self):
        entrypoint = (SETUP_AGENT.parent / "entrypoint.sh").read_text()
        unset_lines = [
            line for line in entrypoint.splitlines()
            if line.strip().startswith("unset ") and "INFERENCE_PROVIDER" in line
        ]
        self.assertTrue(unset_lines, "Expected unset INFERENCE_PROVIDER line in entrypoint.sh")
        self.assertIn("INFERENCE_SUPPORTS_IMAGES", unset_lines[0])


if __name__ == "__main__":
    unittest.main()
