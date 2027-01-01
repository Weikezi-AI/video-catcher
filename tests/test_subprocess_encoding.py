from __future__ import annotations

import ast
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import doctor
import selftest
import verifier
import ytdlp_downloader


class SubprocessUtf8EncodingTests(unittest.TestCase):
    def test_all_text_mode_subprocess_calls_specify_utf8_replace(self) -> None:
        missing: list[str] = []
        for path in sorted(SCRIPTS_DIR.glob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call):
                    continue
                func = node.func
                is_subproc = (
                    isinstance(func, ast.Attribute)
                    and isinstance(func.value, ast.Name)
                    and func.value.id == "subprocess"
                    and func.attr in {"run", "Popen"}
                )
                if not is_subproc:
                    continue
                kw = {k.arg: k.value for k in node.keywords if k.arg is not None}
                text_kw = kw.get("text") or kw.get("universal_newlines")
                if isinstance(text_kw, ast.Constant) and text_kw.value is True:
                    enc = kw.get("encoding")
                    errs = kw.get("errors")
                    enc_ok = isinstance(enc, ast.Constant) and enc.value == "utf-8"
                    err_ok = isinstance(errs, ast.Constant) and errs.value == "replace"
                    if not (enc_ok and err_ok):
                        missing.append(f"{path.name}:{node.lineno}")
        self.assertEqual(missing, [], f"text=True subprocess calls missing encoding='utf-8', errors='replace': {missing}")

    def test_runtime_subprocess_wrappers_pass_utf8_encoding(self) -> None:
        captured: list[dict[str, object]] = []

        def fake_run(*args, **kwargs):
            captured.append(dict(kwargs))
            return subprocess.CompletedProcess(args[0], 0, stdout="v22.0.0\n", stderr="")

        with tempfile.TemporaryDirectory() as td:
            sample = Path(td) / "demo.mp4"
            sample.write_bytes(b"0000")
            with mock.patch("subprocess.run", side_effect=fake_run):
                selftest.run([sys.executable, "--version"])
                with mock.patch.object(doctor.shutil, "which", return_value="node"):
                    doctor.node_major()
                with mock.patch.object(verifier, "find_executable", return_value="ffprobe"):
                    verifier.verify_video(sample)
                with mock.patch.object(ytdlp_downloader, "_base_cmd", return_value=["yt-dlp"]):
                    ytdlp_downloader._run_ytdlp_args(["--version"], timeout=10)

        self.assertEqual(len(captured), 4)
        for kwargs in captured:
            self.assertEqual(kwargs.get("encoding"), "utf-8")
            self.assertEqual(kwargs.get("errors"), "replace")


if __name__ == "__main__":
    unittest.main()
