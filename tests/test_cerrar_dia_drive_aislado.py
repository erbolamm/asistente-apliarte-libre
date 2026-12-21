"""La copia del relevo a Drive queda aislada del cierre simulado.

copiar_relevo_a_drive solo deja salir un relevo hacia la carpeta destino por
defecto (la Drive real) cuando el relevo vive en la carpeta memoria real del
repositorio. Con la memoria simulada en una carpeta temporal, el cierre deja
la carpeta de destino intacta; simulando el repositorio real, el relevo si se
copia.

Ninguna prueba escribe en la Drive real: el destino siempre es una carpeta
temporal y el marcador de cierre tambien.
"""

import contextlib
import importlib.util
import io
import json
import os
import tempfile
import types
import unittest
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent


def load(name):
    spec = importlib.util.spec_from_file_location(
        name.replace("-", "_"), ROOT / "herramientas" / f"{name}.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


cerrar = load("cerrar-dia")


@contextmanager
def identidad_de(modulo, nodo_id):
    """Simula el equipo con identidad calculada nodo_id, sin APLIARTE_NODE_ID en el entorno."""
    fake = types.SimpleNamespace(nodo_actual=lambda: nodo_id)
    base = {k: v for k, v in os.environ.items() if k != "APLIARTE_NODE_ID"}
    with mock.patch.object(modulo, "_identidad", return_value=fake), \
            mock.patch.dict("os.environ", base, clear=True):
        yield


class CopiaRelevoDriveAisladaTests(unittest.TestCase):
    """El cierre con memoria simulada no puede dejar nada en la carpeta de destino."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.memoria = self.root / "memoria"
        self.memoria.mkdir()
        self.drive = self.root / "drive"
        self.drive.mkdir()
        self.estado = self.root / "estado.json"
        self.estado.write_text(json.dumps([{
            "proyecto": "calca",
            "estado": "limpio",
            "pendiente": "Tarea 02",
            "siguiente": "Primer paso",
        }]), encoding="utf-8")

    def cerrar(self, memoria, repo_root=None):
        """Cierra el dia con la memoria y la Drive simuladas. Devuelve (codigo, salida)."""
        args = ["--ejecutar", "--nodo", "mac", "--estado", str(self.estado),
                "--engram-id", "11786", "--siguiente", "primer paso",
                "--marca-cierre", str(self.root / "dia-cerrado.json")]
        buf = io.StringIO()
        with contextlib.ExitStack() as pila:
            pila.enter_context(identidad_de(cerrar, "asistente-mac"))
            pila.enter_context(mock.patch.object(cerrar, "MEMORIA", memoria))
            pila.enter_context(mock.patch.object(cerrar, "DRIVE_RELEVOS_DIR", self.drive))
            pila.enter_context(mock.patch.object(cerrar, "list_panes", return_value=[]))
            pila.enter_context(mock.patch.object(cerrar, "run_cmd", return_value=(0, "")))
            if repo_root is not None:
                pila.enter_context(mock.patch.object(cerrar, "REPO_ROOT", repo_root))
            with contextlib.redirect_stdout(buf):
                codigo = cerrar.main(args)
        return codigo, buf.getvalue()

    def test_con_la_memoria_simulada_la_carpeta_de_destino_se_queda_vacia(self):
        """La memoria simulada no puede dejar un relevo en la carpeta de destino."""
        codigo, salida = self.cerrar(self.memoria)
        self.assertEqual(sorted(p.name for p in self.drive.iterdir()), [])
        self.assertIn("no vive en la carpeta memoria del repositorio", salida)
        # El relevo si se escribe en la memoria simulada: lo que no sale es la copia.
        self.assertTrue((self.memoria / cerrar.relevo_name(date.today(), "mac")).exists())

    def test_simulando_el_repositorio_real_el_relevo_si_se_copia(self):
        """Con la memoria en la carpeta real del repositorio, el relevo se copia."""
        repo = self.root / "repo"
        memoria = repo / "memoria"
        memoria.mkdir(parents=True)
        codigo, salida = self.cerrar(memoria, repo_root=repo)
        self.assertEqual(
            sorted(p.name for p in self.drive.iterdir()),
            [cerrar.relevo_name(date.today(), "mac")],
        )
        self.assertIn("copiado", salida)

    def test_la_guardia_esta_en_la_funcion_y_no_solo_en_main(self):
        """Un relevo fuera de la memoria real no sale hacia la carpeta de destino."""
        fuera = self.root / "otro"
        fuera.mkdir()
        relevo = fuera / "relevo-cierre-2026-11-13-mac.md"
        relevo.write_text("contenido\n", encoding="utf-8")
        with mock.patch.object(cerrar, "DRIVE_RELEVOS_DIR", self.drive):
            mensaje = cerrar.copiar_relevo_a_drive(relevo)
        self.assertEqual(sorted(p.name for p in self.drive.iterdir()), [])
        self.assertIn("no vive en la carpeta memoria del repositorio", mensaje)


if __name__ == "__main__":
    unittest.main()
