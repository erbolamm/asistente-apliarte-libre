"""Tests for herramientas/bienvenida_asistente.py (Lesson 137)."""
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MODULE_PATH = ROOT / "herramientas" / "bienvenida_asistente.py"

spec = importlib.util.spec_from_file_location("bienvenida_asistente", MODULE_PATH)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


class BienvenidaAsistenteTest(unittest.TestCase):
    def test_detects_missing_motor_apliarte_for_satellite_reonboarding(self):
        with tempfile.TemporaryDirectory() as tmp:
            trabajo = Path(tmp)
            (trabajo / "asistente-apliarte").mkdir()
            (trabajo / "orquestador-apliarte").mkdir()
            (trabajo / "erbolamm-trabajo").mkdir()

            info = mod.inspeccionar_pilares(trabajo)
            self.assertTrue(info["motor_apliarte_desconocido"])
            self.assertTrue(info["legado_erbolamm_trabajo"])
            self.assertTrue(info["requiere_reaprendizaje"])

    def test_detects_all_pillars_present_without_reonboarding(self):
        with tempfile.TemporaryDirectory() as tmp:
            trabajo = Path(tmp)
            (trabajo / "asistente-apliarte").mkdir()
            (trabajo / "orquestador-apliarte").mkdir()
            (trabajo / "motor-apliarte").mkdir()
            (trabajo / "proyectos" / "oficina-apliarte").mkdir(parents=True)

            info = mod.inspeccionar_pilares(trabajo)
            self.assertFalse(info["motor_apliarte_desconocido"])
            self.assertFalse(info["requiere_reaprendizaje"])
            self.assertTrue(all(info["pilares_presentes"].values()))

    def test_client_onboarding_questions_are_clean_of_personal_data(self):
        joined = " ".join(q["pregunta"].lower() for q in mod.PREGUNTAS_CLIENTE)
        self.assertNotIn("owner", joined)
        self.assertNotIn("erbolamm", joined)
        self.assertIn("sistema operativo", joined)
        self.assertIn("modulos", joined)
        self.assertIn("gratuitos", joined)

    def test_save_and_transfer_primary_role_to_satellite(self):
        with tempfile.TemporaryDirectory() as tmp:
            perfil_path = Path(tmp) / "asistente-perfil.json"
            trabajo = Path(tmp) / "trabajo"
            perfil = mod.construir_perfil(
                modo="ecosistema",
                rol="principal",
                titular="Titular",
                modulos=["motor-apliarte", "oficina-apliarte"],
                terminal="agy",
                trabajo_dir=trabajo,
            )
            mod.escribir_perfil(perfil_path, perfil)

            raw = perfil_path.read_bytes()
            self.assertFalse(raw.startswith(b"\xef\xbb\xbf"))

            updated = mod.transferir_rol(perfil_path, "satelite")
            self.assertEqual(updated["rol"], "satelite")
            reloaded = json.loads(perfil_path.read_text(encoding="utf-8"))
            self.assertEqual(reloaded["rol"], "satelite")
            self.assertEqual(reloaded["modo"], "ecosistema")
            self.assertEqual(reloaded["schema"], mod.SCHEMA_VERSION)


if __name__ == "__main__":
    unittest.main()
