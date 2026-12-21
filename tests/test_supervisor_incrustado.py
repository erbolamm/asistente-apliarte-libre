#!/usr/bin/env python3
"""Unit tests for Supervisor ApliArte (Edicion Libre) using synthetic RFC 5737 fixtures only."""

from __future__ import annotations

import importlib.util
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _load(rel_path: str, module_name: str):
    spec = importlib.util.spec_from_file_location(module_name, ROOT / rel_path)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


class TestSupervisorLibre(unittest.TestCase):
    def setUp(self) -> None:
        self.auditor = _load("herramientas/auditar_repositorio.py", "auditar_repositorio")
        self.launcher = _load("herramientas/arrancar_supervisor.py", "arrancar_supervisor")

    def test_clean_repo_with_rfc5737_example_ip_passes_strict_public_audit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            (repo / ".gitignore").write_text(".env\ncontrol-erbolamm/\n", encoding="utf-8")
            (repo / "README.md").write_text(
                "Servidor de documentacion en 192.0.2.15 y contacto user@example.com\n",
                encoding="utf-8",
            )
            report = self.auditor.scan_repository(repo, estricto_publico=True)
            self.assertEqual(report["veredicto"], "Aprobado")
            self.assertEqual(report["hallazgos"], [])

    def test_strict_public_audit_catches_rfc1918_ip_and_custom_home_path(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            (repo / ".gitignore").write_text(".env\n", encoding="utf-8")
            synthetic_ip = ".".join(["10", "44", "55", "66"])
            synthetic_home = "/" + "Users" + "/alice_custom_dev/secret.txt"
            (repo / "config.txt").write_text(
                f"internal={synthetic_ip}\npath={synthetic_home}\n",
                encoding="utf-8",
            )
            report = self.auditor.scan_repository(repo, estricto_publico=True)
            self.assertEqual(report["veredicto"], "Requiere ajustes")
            rules = {h["regla"] for h in report["hallazgos"]}
            self.assertIn("private_10_ip", rules)
            self.assertIn("personal_home_path", rules)

    def test_launcher_enforces_readonly_flags_for_claude_codex_and_agy(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp)
            cl_cmd = self.launcher.build_supervisor_command("claude", proj, model="opus", effort="max")
            self.assertIn("--permission-mode", cl_cmd)
            self.assertIn("plan", cl_cmd)
            self.assertIn("--effort", cl_cmd)

            co_cmd = self.launcher.build_supervisor_command("codex", proj, effort="high")
            self.assertIn("--sandbox", co_cmd)
            self.assertIn("read-only", co_cmd)

            ag_cmd = self.launcher.build_supervisor_command("agy", proj)
            self.assertEqual(ag_cmd[:3], ["agy", "--mode", "plan"])
            self.assertTrue(self.launcher.is_readonly_enforced("claude"))
            self.assertTrue(self.launcher.is_readonly_enforced("codex"))
            self.assertFalse(self.launcher.is_readonly_enforced("opencode"))
            self.assertFalse(self.launcher.is_readonly_enforced("pi"))
            self.assertEqual(
                self.launcher.main(["--motor", "opencode", "--proyecto", str(proj)]),
                3,
            )

            with self.assertRaises(ValueError):
                self.launcher.build_supervisor_command("motor-inexistente", proj)

    def test_auditor_rejects_symlinks_inside_repo(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            (repo / ".gitignore").write_text(".env\n", encoding="utf-8")
            (repo / "escape_link.txt").symlink_to("/etc/hosts")
            report = self.auditor.scan_repository(repo, estricto_publico=True)
            self.assertEqual(report["veredicto"], "Requiere ajustes")
            self.assertIn("symlink_present", {h["regla"] for h in report["hallazgos"]})

    def test_blind_brief_contains_mandatory_sections(self) -> None:
        brief = self.auditor.build_blind_brief("demo-app", "verify clean-room release")
        self.assertIn("Strict read-only audit", brief)
        self.assertIn("Binary Verdict", brief)


if __name__ == "__main__":
    unittest.main()
