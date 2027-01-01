import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

SETUP_AGENT = Path(__file__).resolve().parent / "setup-agent.py"
SPEC = importlib.util.spec_from_file_location("setup_agent", SETUP_AGENT)
assert SPEC is not None
assert SPEC.loader is not None
setup_agent = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(setup_agent)


class TestWowModelRendering(unittest.TestCase):
    def test_renders_strata_template_without_placeholders(self):
        template = Path(__file__).resolve().parents[2] / "strata" / "templates" / "pi_models.json.template"
        with tempfile.TemporaryDirectory() as tmp:
            wow_dir = Path(tmp) / "wow"
            setup_agent.render_wow_models(
                template,
                wow_dir,
                "default",
                "http://127.0.0.1:8080/v1",
                "none",
                "strata",
                "262144",
                "32768",
                True,
            )
            models = json.loads((wow_dir / "models.json").read_text())
            provider = models["providers"]["default"]
            self.assertEqual(provider["baseUrl"], "http://127.0.0.1:8080/v1")
            self.assertEqual(provider["models"][0]["id"], "strata")
            self.assertEqual(provider["models"][0]["contextWindow"], 262144)
            self.assertNotIn("${STRATA_", (wow_dir / "models.json").read_text())

    def test_disabled_images_use_text_only(self):
        template = Path(__file__).resolve().parents[2] / "strata" / "templates" / "pi_models.json.template"
        with tempfile.TemporaryDirectory() as tmp:
            wow_dir = Path(tmp) / "wow"
            setup_agent.render_wow_models(template, wow_dir, "default", "http://localhost/v1", "none", "model", "1000", "100", False)
            models = json.loads((wow_dir / "models.json").read_text())
            self.assertEqual(models["providers"]["default"]["models"][0]["input"], ["text"])


if __name__ == "__main__":
    unittest.main()
