#!/usr/bin/env python3
"""
bienvenida_asistente.py

Gestion determinista del perfil del Asistente ApliArte (Leccion 137):
- Rol transferible: principal vs satelite (permite migrar el Asistente Principal a un equipo nuevo).
- Modo de operacion: ecosistema (nodos propios) vs cliente (asistente comercial limpio y autoadaptable).
- Deteccion de reaprendizaje en nodos satelite que aun desconocen motor-apliarte.

Solo biblioteca estandar de Python. Cero red, cero llamadas a modelos.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import socket
import sys
from datetime import datetime, timezone
from pathlib import Path

SCHEMA_VERSION = "apliarte.asistente-perfil/1"
PERFIL_DEFAULT = Path.home() / ".erbolamm" / "asistente-perfil.json"
MODOS_VALIDOS = ("ecosistema", "cliente")
ROLES_VALIDOS = ("principal", "satelite")
TERMINALES_VALIDAS = ("auto", "gemini", "claude", "grok", "codex", "agy", "opencode", "pi")

PREGUNTAS_CLIENTE = [
    {
        "id": "titular",
        "pregunta": "Nombre de la persona o empresa titular del asistente",
        "obligatoria": True,
    },
    {
        "id": "sistema_operativo",
        "pregunta": "Confirmar el sistema operativo detectado en este equipo",
        "obligatoria": True,
    },
    {
        "id": "modulos_contratados",
        "pregunta": "Que modulos contratados se activan en local (por ejemplo restaurante-apliarte, gestoria o autonomos)",
        "obligatoria": True,
    },
    {
        "id": "terminal_preferida",
        "pregunta": "Que terminal prefieres usar (se admiten planes gratuitos de Antigravity, Codex o Grok, modelos locales o suscripciones como Claude Pro)",
        "obligatoria": True,
    },
    {
        "id": "carpeta_trabajo",
        "pregunta": "Ruta local de trabajo donde viviran el motor y los modulos activados",
        "obligatoria": True,
    },
]

PREGUNTAS_ECOSISTEMA = [
    {
        "id": "rol",
        "pregunta": "Este equipo opera como asistente principal o como nodo satelite",
        "obligatoria": True,
    },
    {
        "id": "motor_apliarte",
        "pregunta": "Confirmar presencia y actualizacion de motor-apliarte frente al enlace heredado erbolamm-trabajo",
        "obligatoria": True,
    },
    {
        "id": "terminal_preferida",
        "pregunta": "Terminal principal configurada en este nodo",
        "obligatoria": True,
    },
]


def detectar_sistema_operativo() -> str:
    sys_name = platform.system().lower()
    if sys_name == "darwin":
        return "macos"
    if sys_name == "windows":
        return "windows"
    if sys_name == "linux":
        return "linux"
    return sys_name or "desconocido"


def inspeccionar_pilares(trabajo_dir: Path) -> dict:
    """Comprueba presencia local de los cuatro pilares y si el nodo desconoce motor-apliarte."""
    trabajo = Path(trabajo_dir)
    proyectos = trabajo / "proyectos"
    rutas = {
        "asistente-apliarte": trabajo / "asistente-apliarte",
        "orquestador-apliarte": trabajo / "orquestador-apliarte",
        "motor-apliarte": trabajo / "motor-apliarte",
        "oficina-apliarte": proyectos / "oficina-apliarte",
    }
    presentes = {nombre: ruta.exists() for nombre, ruta in rutas.items()}
    legado_erbolamm_trabajo = (trabajo / "erbolamm-trabajo").exists()
    motor_desconocido = not presentes["motor-apliarte"]
    requiere_reaprendizaje = motor_desconocido or not presentes["orquestador-apliarte"]
    return {
        "trabajo_dir": str(trabajo),
        "pilares_presentes": presentes,
        "legado_erbolamm_trabajo": legado_erbolamm_trabajo,
        "motor_apliarte_desconocido": motor_desconocido,
        "requiere_reaprendizaje": requiere_reaprendizaje,
    }


def leer_perfil(ruta: Path) -> dict | None:
    ruta = Path(ruta)
    if not ruta.exists():
        return None
    try:
        data = json.loads(ruta.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def escribir_perfil(ruta: Path, datos: dict) -> Path:
    ruta = Path(ruta)
    ruta.parent.mkdir(parents=True, exist_ok=True)
    tmp = ruta.with_suffix(ruta.suffix + ".tmp")
    contenido = json.dumps(datos, indent=2, ensure_ascii=False) + "\n"
    tmp.write_text(contenido, encoding="utf-8")
    tmp.replace(ruta)
    if os.name == "posix":
        try:
            os.chmod(ruta, 0o600)
        except OSError:
            pass
    return ruta


def construir_perfil(
    modo: str,
    rol: str,
    titular: str,
    modulos: list[str],
    terminal: str,
    trabajo_dir: Path,
) -> dict:
    if modo not in MODOS_VALIDOS:
        raise ValueError(f"Modo no valido: {modo}")
    if rol not in ROLES_VALIDOS:
        raise ValueError(f"Rol no valido: {rol}")
    if terminal not in TERMINALES_VALIDAS:
        raise ValueError(f"Terminal no valida: {terminal}")
    if not titular.strip():
        raise ValueError("El titular no puede estar vacio.")
    return {
        "schema": SCHEMA_VERSION,
        "modo": modo,
        "rol": rol,
        "titular": titular.strip(),
        "sistema_operativo": detectar_sistema_operativo(),
        "hostname": socket.gethostname(),
        "modulos_activos": sorted({m.strip() for m in modulos if m.strip()}),
        "terminal_preferida": terminal,
        "trabajo_dir": str(Path(trabajo_dir)),
        "actualizado_en": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }


def obtener_estado(perfil_path: Path, trabajo_dir: Path) -> dict:
    perfil = leer_perfil(perfil_path)
    pilares = inspeccionar_pilares(trabajo_dir)
    return {
        "sistema_operativo": detectar_sistema_operativo(),
        "hostname": socket.gethostname(),
        "perfil_path": str(perfil_path),
        "perfil_configurado": perfil is not None,
        "perfil": perfil,
        "pilares": pilares,
    }


def transferir_rol(perfil_path: Path, nuevo_rol: str) -> dict:
    if nuevo_rol not in ROLES_VALIDOS:
        raise ValueError(f"Rol no valido: {nuevo_rol}")
    perfil = leer_perfil(perfil_path)
    if perfil is None:
        raise FileNotFoundError(f"No existe perfil en {perfil_path}")
    perfil["rol"] = nuevo_rol
    perfil["actualizado_en"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    escribir_perfil(perfil_path, perfil)
    return perfil


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Perfil transferible y bienvenida autoadaptable del Asistente ApliArte."
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_est = sub.add_parser("estado", help="Muestra estado del nodo, perfil y presencia de pilares.")
    p_est.add_argument("--perfil", type=Path, default=PERFIL_DEFAULT)
    p_est.add_argument("--trabajo", type=Path, default=Path.home() / "trabajo")
    p_est.add_argument("--json", action="store_true")

    p_preg = sub.add_parser("preguntas", help="Lista las preguntas de entrevista inicial segun modo.")
    p_preg.add_argument("--modo", choices=MODOS_VALIDOS, required=True)
    p_preg.add_argument("--json", action="store_true")

    p_gua = sub.add_parser("guardar", help="Guarda el perfil local del asistente.")
    p_gua.add_argument("--modo", choices=MODOS_VALIDOS, required=True)
    p_gua.add_argument("--rol", choices=ROLES_VALIDOS, default="principal")
    p_gua.add_argument("--titular", required=True)
    p_gua.add_argument("--modulos", default="")
    p_gua.add_argument("--terminal", choices=TERMINALES_VALIDAS, default="auto")
    p_gua.add_argument("--trabajo", type=Path, default=Path.home() / "trabajo")
    p_gua.add_argument("--perfil", type=Path, default=PERFIL_DEFAULT)

    p_tr = sub.add_parser("transferir-rol", help="Cambia el rol del nodo entre principal y satelite.")
    p_tr.add_argument("--nuevo-rol", choices=ROLES_VALIDOS, required=True)
    p_tr.add_argument("--perfil", type=Path, default=PERFIL_DEFAULT)

    args = parser.parse_args(argv)

    if args.cmd == "estado":
        est = obtener_estado(args.perfil, args.trabajo)
        if args.json:
            print(json.dumps(est, indent=2, ensure_ascii=False))
        else:
            print(f"Sistema: {est['sistema_operativo']} ({est['hostname']})")
            print(f"Perfil configurado: {'si' if est['perfil_configurado'] else 'no'}")
            if est["perfil"]:
                p = est["perfil"]
                print(f"Modo: {p.get('modo')} | Rol: {p.get('rol')} | Titular: {p.get('titular')}")
            pil = est["pilares"]
            print(f"motor-apliarte detectado: {'no' if pil['motor_apliarte_desconocido'] else 'si'}")
            print(f"Requiere reaprendizaje: {'si' if pil['requiere_reaprendizaje'] else 'no'}")
        return 0

    if args.cmd == "preguntas":
        lista = PREGUNTAS_CLIENTE if args.modo == "cliente" else PREGUNTAS_ECOSISTEMA
        if args.json:
            print(json.dumps({"modo": args.modo, "preguntas": lista}, indent=2, ensure_ascii=False))
        else:
            for idx, item in enumerate(lista, 1):
                print(f"{idx}. {item['pregunta']}")
        return 0

    if args.cmd == "guardar":
        modulos = [m.strip() for m in args.modulos.split(",") if m.strip()]
        perfil = construir_perfil(
            modo=args.modo,
            rol=args.rol,
            titular=args.titular,
            modulos=modulos,
            terminal=args.terminal,
            trabajo_dir=args.trabajo,
        )
        escribir_perfil(args.perfil, perfil)
        print(json.dumps(perfil, indent=2, ensure_ascii=False))
        return 0

    if args.cmd == "transferir-rol":
        perfil = transferir_rol(args.perfil, args.nuevo_rol)
        print(json.dumps(perfil, indent=2, ensure_ascii=False))
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
