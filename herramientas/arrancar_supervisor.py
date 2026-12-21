#!/usr/bin/env python3
"""Cross-platform read-only launcher for Supervisor ApliArte (Edicion Libre)."""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Iterable

READONLY_ENGINES: dict[str, list[str]] = {
    "claude": ["claude", "--permission-mode", "plan"],
    "codex": ["codex", "--no-daemon", "--sandbox", "read-only"],
    "agy": ["agy", "--mode", "plan"],
    "grok": ["grok", "--permission-mode", "plan"],
}

UNSANDBOXED_ENGINES: dict[str, list[str]] = {
    "opencode": ["opencode"],
    "pi": ["pi"],
}

ALL_ENGINES: dict[str, list[str]] = {**READONLY_ENGINES, **UNSANDBOXED_ENGINES}


def is_readonly_enforced(engine: str) -> bool:
    if engine not in ALL_ENGINES:
        valid = ", ".join(sorted(ALL_ENGINES))
        raise ValueError(f"Motor no soportado: {engine}. Validos: {valid}")
    return engine in READONLY_ENGINES


def build_supervisor_command(
    engine: str,
    project_dir: Path,
    *,
    model: str | None = None,
    effort: str | None = None,
) -> list[str]:
    if engine not in ALL_ENGINES:
        valid = ", ".join(sorted(ALL_ENGINES))
        raise ValueError(f"Motor no soportado: {engine}. Validos: {valid}")
    cmd = list(ALL_ENGINES[engine])
    if engine == "claude":
        cmd.extend(["--add-dir", str(Path(project_dir).resolve())])
        if effort:
            cmd.extend(["--effort", effort])
        if model:
            cmd.extend(["--model", model])
    elif engine == "codex":
        if effort:
            cmd.extend(["-c", f'model_reasoning_effort="{effort}"'])
        if model:
            cmd.extend(["--model", model])
    elif engine == "agy":
        if effort:
            cmd.extend(["--effort", effort])
        if model:
            cmd.extend(["--model", model])
    elif model:
        cmd.extend(["--model", model])
    return cmd


def main(argv: Iterable[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Lanzador en modo estricto de solo lectura del Supervisor ApliArte.")
    parser.add_argument("--motor", required=True, choices=sorted(ALL_ENGINES), help="Terminal de IA a utilizar.")
    parser.add_argument("--proyecto", type=Path, default=Path.cwd(), help="Directorio del proyecto a auditar.")
    parser.add_argument("--modelo", default=None, help="Modelo opcional del motor elegido.")
    parser.add_argument("--esfuerzo", choices=["low", "medium", "high", "max"], default=None, help="Nivel de esfuerzo opcional.")
    parser.add_argument(
        "--permitir-sin-sandbox",
        action="store_true",
        help="Requerido para ejecutar motores sin bandera CLI de solo lectura (opencode, pi).",
    )
    parser.add_argument("--dry-run", action="store_true", help="Muestra el comando resuelto sin abrir la sesion.")
    parser.add_argument("--json", action="store_true", help="Salida estructurada en JSON.")
    args = parser.parse_args(list(argv) if argv is not None else None)

    project_dir = args.proyecto.resolve()
    if not project_dir.is_dir():
        sys.stderr.write(f"No existe el directorio de proyecto: {project_dir}\n")
        return 1

    cmd = build_supervisor_command(args.motor, project_dir, model=args.modelo, effort=args.esfuerzo)
    enforced_ro = is_readonly_enforced(args.motor)
    installed = shutil.which(cmd[0]) is not None
    payload: dict[str, object] = {
        "rol": f"supervisor-{args.motor}",
        "espacio_unificado": "Supervisores",
        "solo_lectura": enforced_ro,
        "motor": args.motor,
        "instalado": installed,
        "proyecto": str(project_dir),
        "argv": cmd,
    }
    if not enforced_ro:
        payload["advertencia"] = "Este motor CLI no impone bloqueo de escritura por bandera; requiere --permitir-sin-sandbox."

    if args.dry_run:
        if args.json:
            print(json.dumps(payload, indent=2, ensure_ascii=False))
        else:
            print(" ".join(cmd))
        return 0

    if not enforced_ro and not args.permitir_sin_sandbox:
        sys.stderr.write(
            f"El motor '{args.motor}' no garantiza solo lectura por CLI; usa un motor con bloqueo ({', '.join(sorted(READONLY_ENGINES))}) o pasa --permitir-sin-sandbox.\n"
        )
        return 3

    if not installed:
        sys.stderr.write(f"El ejecutable '{cmd[0]}' no esta instalado en PATH.\n")
        return 2

    completed = subprocess.run(cmd, cwd=str(project_dir), check=False)
    return completed.returncode


if __name__ == "__main__":
    raise SystemExit(main())
