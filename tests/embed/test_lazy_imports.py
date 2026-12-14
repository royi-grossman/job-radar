"""The heavy packages are imported only when the real model is loaded."""

import subprocess
import sys

from tests.conftest import ROOT


def test_importing_the_embed_api_and_the_web_app_does_not_load_the_model_packages() -> None:
    code = (
        "import sys\n"
        "import job_radar.embed.api, job_radar.api.app, job_radar.cli\n"
        "heavy = ('onnxruntime', 'tokenizers')\n"
        "print(sorted(m for m in sys.modules if m.split('.')[0] in heavy))\n"
    )
    done = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, cwd=ROOT, check=False
    )
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "[]", done.stdout


def test_the_env_example_names_the_cv_variable_as_empty_or_commented() -> None:
    lines = (ROOT / ".env.example").read_text(encoding="utf-8").splitlines()
    assert any(line.strip() in ("RADAR_CV_PATH=", "# RADAR_CV_PATH=") for line in lines)
