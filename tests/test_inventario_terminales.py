"""Tests for herramientas/inventario-terminales.py (temporary directories only)."""
import importlib.util
import io
import json
import os
import stat
import tempfile
import unittest
from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "herramientas" / "inventario-terminales.py"


def load_module():
    spec = importlib.util.spec_from_file_location("inventario_terminales", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def make_exe(directory, name, body):
    path = Path(directory) / name
    path.write_text("#!/bin/sh\n" + body + "\n", encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path


class InventarioTerminalesTest(unittest.TestCase):
    def setUp(self):
        self.mod = load_module()
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.home = Path(self._tmp.name).resolve()
        self.bin = self.home / "bin"
        self.bin.mkdir()
        make_exe(self.bin, "claude", "echo '2.1.999 (Claude Code)'")
        make_exe(self.bin, "mcode", "echo '0.9.9'")
        make_exe(self.bin, "grok", "exec /bin/sleep 5")
        make_exe(self.bin, "codex", "exit 1")
        self.empty_orq = self.home / "orq-vacio"
        self.empty_orq.mkdir()
        self.old_env = os.environ.get("ORQUESTADOR_HOME")
        os.environ["ORQUESTADOR_HOME"] = str(self.empty_orq)
        self.addCleanup(self._restore_env)

    def _restore_env(self):
        if self.old_env is None:
            os.environ.pop("ORQUESTADOR_HOME", None)
        else:
            os.environ["ORQUESTADOR_HOME"] = self.old_env

    def inventory(self, timeout=1):
        return self.mod.build_inventory(
            path_extra=[str(self.bin)],
            timeout=timeout,
            search_path=str(self.home / "nada"),
            home=str(self.home),
        )

    def by_id(self, inv):
        return {t["id"]: t for t in inv["terminales"]}

    def run_main(self, argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = self.mod.main(
                argv, search_path=str(self.home / "nada"), home=str(self.home)
            )
        return code, out.getvalue(), err.getvalue()

    def test_found_terminal_with_version(self):
        t = self.by_id(self.inventory())["claude"]
        self.assertEqual(t["version"], "2.1.999 (Claude Code)")
        self.assertTrue(t["installed"])
        self.assertEqual(t["name"], "Claude Code")
        self.assertRegex(t["binary_mtime"], r"^\d{4}-\d{2}-\d{2}$")

    def test_minimax_detected_through_mcode(self):
        t = self.by_id(self.inventory())["minimax"]
        self.assertEqual(t["version"], "0.9.9")
        self.assertEqual(t["name"], "MiniMax Code")

    def test_missing_listed_as_not_installed(self):
        inv = self.inventory()
        self.assertIn("gemini", inv["no_instaladas"])
        self.assertNotIn("gemini", self.by_id(inv))
        self.assertNotIn("claude", inv["no_instaladas"])

    def test_version_timeout_is_unknown(self):
        self.assertEqual(self.by_id(self.inventory(timeout=1))["grok"]["version"], "desconocida")

    def test_failing_version_is_unknown(self):
        self.assertEqual(self.by_id(self.inventory())["codex"]["version"], "desconocida")

    def test_home_prefix_replaced_with_tilde(self):
        t = self.by_id(self.inventory())["claude"]
        self.assertEqual(t["path"], "~/bin/claude")
        self.assertNotIn(str(self.home), t["path"])

    def test_json_output_valid_with_node_block(self):
        code, out, _ = self.run_main(["--json", "--path-extra", str(self.bin), "--timeout", "1"])
        self.assertEqual(code, 0)
        data = json.loads(out)
        for key in ("hostname", "os", "os_version", "arch", "python", "generated"):
            self.assertIn(key, data["nodo"])
        self.assertIn("terminales", data)
        self.assertIn("herramientas_soporte", data)

    def test_escribir_writes_named_file_and_refuses_overwrite(self):
        dest = self.home / "salida"
        dest.mkdir()
        args = ["--escribir", str(dest), "--path-extra", str(self.bin), "--timeout", "1"]
        code, _, _ = self.run_main(args)
        self.assertEqual(code, 0)
        name = self.mod.node_filename()
        written = dest / name
        self.assertTrue(written.exists())
        text = written.read_text(encoding="utf-8")
        self.assertTrue(text.endswith("\n"))
        self.assertIn("nodo", json.loads(text))
        code, _, err = self.run_main(args)
        self.assertEqual(code, 1)
        self.assertTrue(err.strip())
        code, _, _ = self.run_main(args + ["--sobrescribir"])
        self.assertEqual(code, 0)

    def test_detector_cross_check_null_when_unavailable(self):
        for t in self.inventory()["terminales"]:
            self.assertIsNone(t["detectado_por_el_motor"])

    def test_detector_cross_check_true_false(self):
        orq = self.home / "orq"
        (orq / "bin").mkdir(parents=True)
        (orq / "bin" / "runtime_config.py").write_text(
            "print('claude\\tClaude Code\\t/x/claude')\n", encoding="utf-8"
        )
        os.environ["ORQUESTADOR_HOME"] = str(orq)
        by_id = self.by_id(self.inventory())
        self.assertTrue(by_id["claude"]["detectado_por_el_motor"])
        self.assertFalse(by_id["minimax"]["detectado_por_el_motor"])

    def test_no_write_without_escribir(self):
        before = sorted(p.name for p in self.home.rglob("*"))
        self.run_main(["--path-extra", str(self.bin), "--timeout", "1"])
        self.run_main(["--json", "--path-extra", str(self.bin), "--timeout", "1"])
        after = sorted(p.name for p in self.home.rglob("*"))
        self.assertEqual(before, after)

    def test_markdown_default_is_table_in_spanish(self):
        code, out, _ = self.run_main(["--path-extra", str(self.bin), "--timeout", "1"])
        self.assertEqual(code, 0)
        self.assertIn("|", out)
        self.assertIn("Claude Code", out)
        self.assertNotIn("Repositorios locales:", out)

    def test_repos_flag_lists_only_sorted_git_repo_basenames(self):
        proyectos = self.home / "proyectos"
        (proyectos / "zeta-web" / ".git").mkdir(parents=True)
        (proyectos / "alpha-app" / ".git").mkdir(parents=True)
        (proyectos / "carpeta-plana").mkdir(parents=True)
        (proyectos / ".oculto" / ".git").mkdir(parents=True)

        code_no_flag, out_no_flag, _ = self.run_main(
            ["--json", "--path-extra", str(self.bin), "--timeout", "1"]
        )
        self.assertEqual(code_no_flag, 0)
        self.assertNotIn("repositorios", json.loads(out_no_flag))

        code, out, _ = self.run_main(
            [
                "--json",
                "--path-extra",
                str(self.bin),
                "--repos",
                str(proyectos),
                "--timeout",
                "1",
            ]
        )
        self.assertEqual(code, 0)
        data = json.loads(out)
        self.assertEqual(data["repositorios"], ["alpha-app", "zeta-web"])
        self.assertNotIn(str(proyectos), json.dumps(data["repositorios"]))


if __name__ == "__main__":
    unittest.main()
