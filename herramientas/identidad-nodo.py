#!/usr/bin/env python3
"""
identidad-nodo.py

Identidad del nodo del Asistente ApliArte. La fuente de verdad es calculada por
bin/detectar-entorno.py (id_asistente). El fichero local control-erbolamm/nodo.json
solo refleja ese valor: no es fuente de verdad ni control de seguridad.

Subcomandos:
  mostrar          imprime el nodo calculado y el estado de la cache (solo lectura)
  check            exit 0 ok o cache ausente; 1 cache distinta o ilegible; 2 nodo indetectable
  escribir-cache   crea la cache solo si no existe; nunca la reemplaza

Codigos de salida de check y escribir-cache: 0 ok, 1 conflicto (no se toca nada), 2 indetectable.
"""

import argparse
import importlib.util
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
DETECTOR = REPO_ROOT / "bin" / "detectar-entorno.py"
CACHE_DEFAULT = REPO_ROOT / "control-erbolamm" / "nodo.json"


def _cargar_detector():
    """bin/detectar-entorno.py tiene guion en el nombre: se carga por ruta."""
    spec = importlib.util.spec_from_file_location("detectar_entorno", DETECTOR)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def nodo_actual():
    """Id estable del nodo calculado por el detector, o None si no se puede determinar."""
    return _cargar_detector().detectar_sistema().get("id_asistente")


def leer_cache(ruta):
    """(estado, nodo): estado es 'ausente', 'ilegible' o 'ok'."""
    ruta = Path(ruta)
    if not ruta.exists():
        return "ausente", None
    try:
        datos = json.loads(ruta.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return "ilegible", None
    nodo = datos.get("id_asistente") if isinstance(datos, dict) else None
    if not isinstance(nodo, str) or not nodo:
        return "ilegible", None
    return "ok", nodo


def comprobar(ruta, nodo):
    """Devuelve (codigo, mensaje). Nunca modifica la cache."""
    if nodo is None:
        return 2, "No se puede determinar el nodo; no se comprueba nada."
    estado, en_cache = leer_cache(ruta)
    if estado == "ausente":
        return 0, f"Nodo calculado: {nodo}. Cache ausente (escribir-cache la crea si hace falta)."
    if estado == "ilegible":
        return 1, f"La cache existe pero no es legible: {ruta}. No se reemplaza. Revisa el fichero."
    if en_cache != nodo:
        return 1, (
            f"Conflicto de identidad: la cache dice {en_cache} y el nodo calculado es {nodo}. "
            "No se reemplaza. Decide tu cual es correcto antes de escribir nada."
        )
    return 0, f"Nodo calculado: {nodo}. Cache coincide."


def escribir_cache(ruta, nodo):
    """Crea la cache solo si no existe. Devuelve (codigo, mensaje)."""
    if nodo is None:
        return 2, "No se puede determinar el nodo; no se escribe la cache."
    ruta = Path(ruta)
    if ruta.exists():
        codigo, mensaje = comprobar(ruta, nodo)
        return (0, "La cache ya existe y coincide; no se toca.") if codigo == 0 else (1, mensaje)
    ruta.parent.mkdir(parents=True, exist_ok=True)
    contenido = json.dumps({"id_asistente": nodo}, indent=2, ensure_ascii=False) + "\n"
    try:
        with open(ruta, "x", encoding="utf-8") as handle:
            handle.write(contenido)
    except FileExistsError:
        return 1, "La cache aparecio mientras se creaba; no se reemplaza."
    return 0, f"Cache creada con {nodo}: {ruta}"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="orden", required=True)
    for nombre, ayuda in [
        ("mostrar", "Imprime el nodo calculado y el estado de la cache."),
        ("check", "Compara la cache con el nodo calculado (falla cerrado)."),
        ("escribir-cache", "Crea la cache si no existe."),
    ]:
        orden = sub.add_parser(nombre, help=ayuda)
        orden.add_argument(
            "--ruta-cache",
            default=str(CACHE_DEFAULT),
            help="Ruta de la cache (por defecto control-erbolamm/nodo.json).",
        )
    args = parser.parse_args(argv)

    nodo = nodo_actual()
    if args.orden == "mostrar":
        if nodo is None:
            print("Nodo calculado: indetectable")
            return 2
        estado, en_cache = leer_cache(args.ruta_cache)
        detalle = {"ausente": "ausente", "ilegible": "ilegible", "ok": f"{en_cache} ({'coincide' if en_cache == nodo else 'DISTINTA'})"}
        print(f"Nodo calculado: {nodo}")
        print(f"Cache: {detalle[estado]}")
        return 0
    if args.orden == "check":
        codigo, mensaje = comprobar(args.ruta_cache, nodo)
    else:
        codigo, mensaje = escribir_cache(args.ruta_cache, nodo)
    print(mensaje)
    return codigo


if __name__ == "__main__":
    sys.exit(main())
