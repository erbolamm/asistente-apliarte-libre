#!/usr/bin/env python3
"""Unit tests for herramientas/respaldar_gitignore_drive.py (isolated temporary directories only)."""

from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path

from herramientas import respaldar_gitignore_drive as rgd


class TestRespaldarGitignoreDrive(unittest.TestCase):
    def _init_repo(self, root: Path) -> None:
        subprocess.run(["git", "-C", str(root), "init", "-q", "-b", "main"], check=True)
        (root / ".gitignore").write_text(
            "control-erbolamm/\nmemoria/\nmodulos-activos.json\n.env\n__pycache__/\nbuild/\n",
            encoding="utf-8",
        )
        (root / "README.md").write_text("# Demo\n", encoding="utf-8")
        env = {
            **dict(__import__("os").environ),
            "GIT_AUTHOR_NAME": "Test",
            "GIT_AUTHOR_EMAIL": "test@example.com",
            "GIT_COMMITTER_NAME": "Test",
            "GIT_COMMITTER_EMAIL": "test@example.com",
        }
        subprocess.run(["git", "-C", str(root), "add", ".gitignore", "README.md"], check=True, env=env)
        subprocess.run(["git", "-C", str(root), "commit", "-q", "-m", "init"], check=True, env=env)

    def test_copies_gitignored_user_state_and_skips_caches_and_secrets(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            repo = base / "asistente-demo"
            drive = base / "drive-privado"
            repo.mkdir()
            drive.mkdir()
            self._init_repo(repo)

            # Valid gitignored user state that MUST be backed up to Drive
            (repo / "control-erbolamm").mkdir()
            (repo / "control-erbolamm" / "ficha.md").write_text("Ficha propia\n", encoding="utf-8")
            (repo / "memoria").mkdir()
            (repo / "memoria" / "notas.md").write_text("Notas privadas del titular\n", encoding="utf-8")
            (repo / "modulos-activos.json").write_text('{"conectados":["charla"]}\n', encoding="utf-8")

            # Ephemeral caches & raw secrets that MUST be excluded
            (repo / "__pycache__").mkdir()
            (repo / "__pycache__" / "x.pyc").write_bytes(b"\x00\x01")
            (repo / ".env").write_text("API_KEY=super_secret_value_12345\n", encoding="utf-8")
            (repo / "memoria" / "inline_secret.txt").write_text(
                "API_KEY=another_secret_value_987654\n", encoding="utf-8"
            )

            res1 = rgd.backup_gitignored_to_drive(repo, drive, node_id="nodo-mac", dry_run=True)
            self.assertEqual(
                sorted(res1["copiados"]),
                ["control-erbolamm/ficha.md", "memoria/notas.md", "modulos-activos.json"],
            )
            target_dir = drive / "asistente-demo" / "nodo-mac" / "gitignore"
            self.assertFalse(target_dir.exists())

            res2 = rgd.backup_gitignored_to_drive(repo, drive, node_id="nodo-mac", dry_run=False)
            self.assertEqual(len(res2["copiados"]), 3)
            self.assertTrue((target_dir / "control-erbolamm" / "ficha.md").is_file())
            self.assertTrue((target_dir / "memoria" / "notas.md").is_file())
            self.assertTrue((target_dir / "modulos-activos.json").is_file())
            self.assertFalse((target_dir / ".env").exists())
            self.assertFalse((target_dir / "memoria" / "inline_secret.txt").exists())

            # Second pass without changes reports unchanged
            res3 = rgd.backup_gitignored_to_drive(repo, drive, node_id="nodo-mac", dry_run=False)
            self.assertEqual(res3["copiados"], [])
            self.assertEqual(len(res3["sin_cambios"]), 3)

    def test_install_pre_push_hook_is_idempotent_and_chains_existing_hook(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo-hook"
            repo.mkdir()
            self._init_repo(repo)
            existing_hook = repo / ".git" / "hooks" / "pre-push"
            existing_hook.write_text("#!/usr/bin/env sh\necho existing\n", encoding="utf-8")

            hook_path = rgd.install_pre_push_hook(repo, Path(rgd.__file__))
            content1 = hook_path.read_text(encoding="utf-8")
            self.assertIn("echo existing", content1)
            self.assertIn(rgd.HOOK_MARKER, content1)
            self.assertTrue((repo / ".git" / "hooks" / "post-merge").is_file())

            rgd.install_pre_push_hook(repo, Path(rgd.__file__))
            content2 = hook_path.read_text(encoding="utf-8")
            self.assertEqual(content1, content2)

    def test_sanitizes_node_id_against_path_traversal(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            repo = base / "repo-san"
            drive = base / "drive-san"
            repo.mkdir()
            drive.mkdir()
            self._init_repo(repo)
            (repo / "memoria").mkdir()
            (repo / "memoria" / "nota.md").write_text("ok\n", encoding="utf-8")

            res = rgd.backup_gitignored_to_drive(repo, drive, node_id="../../escape", dry_run=False)
            self.assertNotIn("..", res["nodo"])
            self.assertTrue(Path(res["destino_drive"]).resolve().is_relative_to((drive / "repo-san").resolve()))

    def test_rejects_drive_dest_equal_to_repo_parent_or_non_git_dir(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            repo = base / "tareas-apliarte"
            repo.mkdir()
            self._init_repo(repo)
            # Setting drive_base to repo.parent would make target_root fall INSIDE repo!
            with self.assertRaises(ValueError):
                rgd.backup_gitignored_to_drive(repo, base, node_id="demo", dry_run=True)

            # Non-git directory must fail closed, never copy all files
            non_git = base / "no-git"
            drive = base / "drive-ok"
            non_git.mkdir()
            drive.mkdir()
            (non_git / "archivo.txt").write_text("hola\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                rgd.backup_gitignored_to_drive(non_git, drive, dry_run=True)

    def test_skips_json_secrets_pfx_npmrc_untrusted_binaries_and_unsafe_hooks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            repo = base / "repo-sec"
            drive = base / "drive-sec"
            repo.mkdir()
            drive.mkdir()
            self._init_repo(repo)
            (repo / "memoria").mkdir()
            (repo / "memoria" / "json_secret.json").write_text(
                '{"api_key": "super_secret_token_value_12345"}\n',
                encoding="utf-8",
            )
            (repo / "memoria" / "camel_secret.json").write_text(
                '{"apiKey": "camel_secret_token_value_12345"}\n',
                encoding="utf-8",
            )
            (repo / "memoria" / "secrets").mkdir()
            (repo / "memoria" / "secrets" / "config.json").write_text('{"mode": "prod"}\n', encoding="utf-8")
            (repo / "memoria" / "bad_utf8.dat").write_bytes(b"\xff\xfe\xfd\x80\x90")
            (repo / "memoria" / "cert.pfx").write_text("dummy", encoding="utf-8")
            (repo / "memoria" / ".npmrc").write_text("//registry.npmjs.org/:_authToken=abc", encoding="utf-8")
            (repo / "memoria" / "blob.bin").write_bytes(b"\x00\x01\x02\x03")
            (repo / "memoria" / "diagrama.png").write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00")

            res = rgd.backup_gitignored_to_drive(repo, drive, node_id="mac-1", dry_run=False)
            self.assertEqual(res["copiados"], ["memoria/diagrama.png"])

            # Existing failing shell hook MUST preserve its non-zero exit code after chaining
            failing_hook = repo / ".git" / "hooks" / "pre-push"
            failing_hook.write_text("#!/usr/bin/env sh\nfalse\n", encoding="utf-8")
            rgd.install_pre_push_hook(repo, Path(rgd.__file__))
            proc = subprocess.run(["sh", str(failing_hook)], capture_output=True, check=False)
            self.assertNotEqual(proc.returncode, 0)

            # Non-shell Python hook must be rejected instead of corrupted
            py_hook = repo / ".git" / "hooks" / "pre-push"
            py_hook.write_text("#!/usr/bin/env python3\nimport sys\nsys.exit(0)\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                rgd.install_pre_push_hook(repo, Path(rgd.__file__))


if __name__ == "__main__":
    unittest.main()
