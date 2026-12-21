"""Tests para el perfilador de hardware y fallback nativo de telemetria."""

import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


perfilador = load_module("perfilador_hardware", ROOT / "herramientas" / "perfilador-hardware.py")
detectar = load_module("detectar_entorno", ROOT / "bin" / "detectar-entorno.py")


class PerfiladorHardwareTests(unittest.TestCase):
    def test_obtener_telemetria_nativa_estructura(self):
        telemetria = perfilador.obtener_telemetria_nativa()
        self.assertIn("Host", telemetria)
        self.assertIn("OS", telemetria)
        self.assertIn("CPU", telemetria)
        self.assertIn("Memory", telemetria)
        self.assertIn("Swap", telemetria)
        self.assertIn("GPU", telemetria)
        self.assertIsInstance(telemetria["Memory"]["total"], int)
        self.assertGreaterEqual(telemetria["Memory"]["total"], 0)

    def test_extraer_perfil_hardware_con_telemetria_nativa(self):
        telemetria = perfilador.obtener_telemetria_nativa()
        perfil = perfilador.extraer_perfil_hardware(telemetria)
        self.assertIn("hostname", perfil)
        self.assertIn("os", perfil)
        self.assertIn("cpu_name", perfil)
        self.assertIn("ram_total_gib", perfil)
        self.assertGreaterEqual(perfil["ram_total_gib"], 0)


class DetectarEntornoRepositoriosTests(unittest.TestCase):
    def test_repositorios_esperados_segun_nodo(self):
        # Linux nativo debe esperar unicamente repositorios de anfitrion
        res_linux = detectar.comprobar_repositorios({"tipo_entorno": "linux-nativo"})
        repos_linux = res_linux.get("repos", {})
        self.assertIn("asistente-apliarte", repos_linux)
        self.assertIn("orquestador-apliarte", repos_linux)
        self.assertIn("motor-apliarte", repos_linux)
        self.assertNotIn("app-demo", repos_linux)
        self.assertNotIn("desktop-demo", repos_linux)

        # Mac espera aplicaciones de producto y desarrollo movil
        res_mac = detectar.comprobar_repositorios({"es_mac": True})
        repos_mac = res_mac.get("repos", {})
        self.assertIn("app-demo", repos_mac)
        self.assertIn("tareas-apliarte", repos_mac)

        # VPS espera bot exclusivamente
        res_vps = detectar.comprobar_repositorios({"tipo_entorno": "vps-linux"})
        repos_vps = res_vps.get("repos", {})
        self.assertEqual(list(repos_vps.keys()), ["asistente-apliarte", "motor-apliarte"])


if __name__ == "__main__":
    unittest.main()
