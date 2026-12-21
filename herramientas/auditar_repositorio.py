#!/usr/bin/env python3
"""Escalón 1 deterministic repository hygiene & public-safety auditor (zero tokens)."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path
from typing import Iterable

GENERIC_USERS = frozenset({"user", "usuario", "owner", "titular", "example", "example_private_user", "runner", "ubuntu", "u", "..."})

PRIVACY_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("private_key_block", re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----")),
    ("private_10_ip", re.compile(r"\b10\.\d{1,3}\.\d{1,3}\.\d{1,3}\b")),
    ("private_172_ip", re.compile(r"\b172\.(?:1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3}\b")),
    ("private_192_ip", re.compile(r"\b192\.168\.\d{1,3}\.\d{1,3}\b")),
    ("tailscale_domain", re.compile(r"\.ts\.net\b", re.IGNORECASE)),
    ("blogger_secret_email", re.compile(r"\b[A-Za-z0-9._%+-]+@blogger\.com\b", re.IGNORECASE)),
    ("apple_udid", re.compile(r"\b[0-9A-Fa-f]{8}-[0-9A-Fa-f]{16}\b")),
    ("real_device_token_param", re.compile(r"device_token=(?!<)[A-Za-z0-9._-]{8,}")),
    ("apliarte_device_token", re.compile(r"\bapliarte-tok-[a-z0-9-]+\b", re.IGNORECASE)),
)

HOME_PATH_RE = re.compile(r"/(?:Users|home)/([A-Za-z0-9._-]+)")


def _is_binary(raw: bytes) -> bool:
    return b"\x00" in raw[:8192]


def scan_repository(root: Path, *, estricto_publico: bool = False) -> dict[str, object]:
    if Path(root).is_symlink():
        raise ValueError(f"El directorio raiz no puede ser un enlace simbolico: {root}")
    root = Path(root).resolve()
    if not root.is_dir():
        raise FileNotFoundError(f"No existe el directorio: {root}")

    findings: list[dict[str, str]] = []
    gitignore = root / ".gitignore"
    if not gitignore.is_file() or gitignore.is_symlink():
        findings.append({"archivo": ".gitignore", "regla": "missing_gitignore", "detalle": "Falta .gitignore regular"})
    else:
        gi_text = gitignore.read_text(encoding="utf-8", errors="ignore")
        if ".env" not in gi_text:
            findings.append({"archivo": ".gitignore", "regla": "unshielded_env", "detalle": ".env no figura en .gitignore"})

    scanned = 0
    for cur_root_str, dirnames, filenames in os.walk(root, followlinks=False):
        cur_root = Path(cur_root_str)
        kept_dirs: list[str] = []
        for d in sorted(dirnames):
            if d in (".git", "__pycache__"):
                continue
            dpath = cur_root / d
            if dpath.is_symlink():
                rel_d = dpath.relative_to(root).as_posix()
                findings.append({"archivo": rel_d, "regla": "symlink_present", "detalle": "Directorio symlink no permitido"})
                continue
            kept_dirs.append(d)
        dirnames[:] = kept_dirs

        for fname in sorted(filenames):
            path = cur_root / fname
            rel = path.relative_to(root).as_posix()
            if path.is_symlink():
                findings.append({"archivo": rel, "regla": "symlink_present", "detalle": "Archivo symlink no permitido"})
                continue
            if not path.is_file():
                continue
            if path.name == ".env" or path.name.startswith(".env."):
                if not path.name.endswith(".example"):
                    findings.append({"archivo": rel, "regla": "dotenv_present", "detalle": "Archivo .env detectado"})
                    continue
            raw = path.read_bytes()
            if _is_binary(raw):
                continue
            scanned += 1
            text = raw.decode("utf-8", errors="ignore")
            for rule_name, pattern in PRIVACY_RULES:
                if not estricto_publico and rule_name.endswith("_ip"):
                    continue
                for match in pattern.finditer(text):
                    findings.append({"archivo": rel, "regla": rule_name, "detalle": match.group(0)})
            if estricto_publico:
                for match in HOME_PATH_RE.finditer(text):
                    username = match.group(1)
                    if username.lower() not in GENERIC_USERS:
                        findings.append({"archivo": rel, "regla": "personal_home_path", "detalle": match.group(0)})

    verdict = "Aprobado" if not findings else "Requiere ajustes"
    return {
        "ruta": root.name,
        "archivos_inspeccionados": scanned,
        "estricto_publico": estricto_publico,
        "veredicto": verdict,
        "hallazgos": findings,
    }


def build_blind_brief(project_name: str, goal: str) -> str:
    return (
        f"# Blind Read-Only Audit Brief — {project_name}\n\n"
        f"- **Mode**: Strict read-only audit (zero edits, zero commits, zero subagents, zero secret reads).\n"
        f"- **Scope**: `{project_name}` — {goal}\n\n"
        "## Required Deliverables\n"
        "1. **Verified Code Reality**: Cite exact files and lines inspected.\n"
        "2. **Risks & Regressions**: Security, privacy, data-loss, or cross-platform edge cases.\n"
        "3. **Over-Engineering Cut List**: What can be simplified or removed.\n"
        "4. **Binary Verdict**: `Aprobado` or `Requiere ajustes` with at most 3 ranked fixes.\n"
    )


def main(argv: Iterable[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Pre-auditor determinista de higiene y sala limpia (cero tokens).")
    parser.add_argument("--ruta", type=Path, required=True, help="Directorio del proyecto a inspeccionar.")
    parser.add_argument("--estricto-publico", action="store_true", help="Activa reglas estrictas para repositorios publicos.")
    parser.add_argument("--generar-brief", metavar="OBJETIVO", default=None, help="Imprime una plantilla neutra de auditoria ciega.")
    parser.add_argument("--json", action="store_true", help="Devuelve resultado en formato JSON.")
    args = parser.parse_args(list(argv) if argv is not None else None)

    if args.generar_brief is not None:
        print(build_blind_brief(args.ruta.resolve().name, args.generar_brief))
        return 0

    report = scan_repository(args.ruta, estricto_publico=args.estricto_publico)
    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        print(f"Veredicto: {report['veredicto']} ({report['archivos_inspeccionados']} archivos leidos en {report['ruta']})")
        for item in report["hallazgos"][:20]:
            print(f" - [{item['regla']}] {item['archivo']}: {item['detalle']}")
    return 0 if not report["hallazgos"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
