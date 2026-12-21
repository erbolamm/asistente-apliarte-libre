"""Identidad del nodo: calculada por bin/detectar-entorno.py, cache solo espejo.

Todas las rutas de cache usan directorios temporales; nunca se toca
control-erbolamm/ ni memoria/ reales.
"""

import contextlib
import importlib.util
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent


def load(name, folder="herramientas"):
    spec = importlib.util.spec_from_file_location(
        name.replace("-", "_"), ROOT / folder / f"{name}.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


identidad = load("identidad-nodo")
cerrar = load("cerrar-dia")


def run_cli(argv):
    salida = io.StringIO()
    with contextlib.redirect_stdout(salida):
        codigo = identidad.main(argv)
    return codigo, salida.getvalue()


def patch_platform(system, node="estacion", release="6.1.0"):
    return mock.patch.multiple(
        "platform",
        system=mock.Mock(return_value=system),
        node=mock.Mock(return_value=node),
        release=mock.Mock(return_value=release),
    )


class NodoActualTests(unittest.TestCase):
    def test_calculates_node_from_detector(self):
        with patch_platform("Darwin"):
            self.assertEqual(identidad.nodo_actual(), "asistente-mac")
        with patch_platform("Windows"):
            self.assertEqual(identidad.nodo_actual(), "asistente-windows")
        with patch_platform("Linux", node="vps-node"), mock.patch.dict("os.environ", {}, clear=True):
            self.assertEqual(identidad.nodo_actual(), "asistente-vps")

    def test_undetectable_platform_returns_none(self):
        with patch_platform("FreeBSD"):
            self.assertIsNone(identidad.nodo_actual())


class CheckTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cache = Path(self.tmp.name) / "control-erbolamm" / "nodo.json"

    def tearDown(self):
        self.tmp.cleanup()

    def write_cache(self, nodo):
        self.cache.parent.mkdir(parents=True, exist_ok=True)
        self.cache.write_text(json.dumps({"id_asistente": nodo}), encoding="utf-8")
        return self.cache.read_bytes()

    def test_absent_cache_is_not_created_by_check(self):
        with patch_platform("Darwin"):
            codigo, _ = run_cli(["check", "--ruta-cache", str(self.cache)])
        self.assertEqual(codigo, 0)
        self.assertFalse(self.cache.exists())

    def test_matching_cache_passes_and_is_untouched(self):
        antes = self.write_cache("asistente-mac")
        with patch_platform("Darwin"):
            codigo, _ = run_cli(["check", "--ruta-cache", str(self.cache)])
        self.assertEqual(codigo, 0)
        self.assertEqual(self.cache.read_bytes(), antes)

    def test_other_node_cache_fails_closed_without_replacing_it(self):
        antes = self.write_cache("asistente-linux")
        with patch_platform("Darwin"):
            codigo, salida = run_cli(["check", "--ruta-cache", str(self.cache)])
        self.assertEqual(codigo, 1)
        self.assertIn("asistente-linux", salida)
        self.assertIn("asistente-mac", salida)
        self.assertEqual(self.cache.read_bytes(), antes)

    def test_corrupt_cache_fails_closed_without_replacing_it(self):
        self.cache.parent.mkdir(parents=True, exist_ok=True)
        self.cache.write_text("{no es json", encoding="utf-8")
        antes = self.cache.read_bytes()
        with patch_platform("Darwin"):
            codigo, _ = run_cli(["check", "--ruta-cache", str(self.cache)])
        self.assertEqual(codigo, 1)
        self.assertEqual(self.cache.read_bytes(), antes)

    def test_undetectable_node_exits_2(self):
        with patch_platform("FreeBSD"):
            codigo, _ = run_cli(["check", "--ruta-cache", str(self.cache)])
        self.assertEqual(codigo, 2)


class EscribirCacheTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cache = Path(self.tmp.name) / "control-erbolamm" / "nodo.json"

    def tearDown(self):
        self.tmp.cleanup()

    def test_creates_cache_only_when_absent(self):
        with patch_platform("Darwin"):
            codigo, _ = run_cli(["escribir-cache", "--ruta-cache", str(self.cache)])
        self.assertEqual(codigo, 0)
        self.assertEqual(json.loads(self.cache.read_text(encoding="utf-8")), {"id_asistente": "asistente-mac"})
        antes = self.cache.read_bytes()
        with patch_platform("Darwin"):
            codigo, _ = run_cli(["escribir-cache", "--ruta-cache", str(self.cache)])
        self.assertEqual(codigo, 0)
        self.assertEqual(self.cache.read_bytes(), antes)

    def test_never_replaces_a_different_existing_cache(self):
        self.cache.parent.mkdir(parents=True, exist_ok=True)
        self.cache.write_text(json.dumps({"id_asistente": "asistente-vps"}), encoding="utf-8")
        antes = self.cache.read_bytes()
        with patch_platform("Darwin"):
            codigo, _ = run_cli(["escribir-cache", "--ruta-cache", str(self.cache)])
        self.assertEqual(codigo, 1)
        self.assertEqual(self.cache.read_bytes(), antes)

    def test_undetectable_node_writes_nothing(self):
        with patch_platform("FreeBSD"):
            codigo, _ = run_cli(["escribir-cache", "--ruta-cache", str(self.cache)])
        self.assertEqual(codigo, 2)
        self.assertFalse(self.cache.exists())


class MostrarTests(unittest.TestCase):
    def test_prints_calculated_node(self):
        with patch_platform("Darwin"):
            codigo, salida = run_cli(["mostrar", "--ruta-cache", str(Path(tempfile.gettempdir()) / "no-existe-nodo.json")])
        self.assertEqual(codigo, 0)
        self.assertIn("asistente-mac", salida)


class SingleSourceTests(unittest.TestCase):
    def test_cerrar_dia_follows_the_same_detector(self):
        with mock.patch.dict("os.environ", {}, clear=True), \
                patch_platform("Linux", node="vps-node"):
            self.assertEqual(cerrar.detect_node_suffix(), "vps")
        with mock.patch.dict("os.environ", {}, clear=True), patch_platform("FreeBSD"):
            self.assertIsNone(cerrar.detect_node_suffix())


if __name__ == "__main__":
    unittest.main()
