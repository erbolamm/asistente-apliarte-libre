#!/usr/bin/env python3
"""Mirror gitignored local user state & configuration into a private Google Drive folder.

Designed for both the ApliArte owner ecosystem (Mac, Windows, Linux) and any
external user adopting the clean-room editions (`asistente-apliarte`,
`orquestador-apliarte`, `supervisor-apliarte`, `motor-apliarte`).

When a repository operates against a clean public Git remote, personal memory,
active module choices, local fleet paths, and `control-erbolamm/` live inside
`.gitignore` so they are never pushed to GitHub. This tool backs up those
gitignored user files into the user's private Google Drive folder (scoped per
`<repo>/<nodo>/`), while deterministically excluding:
  1. Ephemeral build/runtime caches (`__pycache__`, `node_modules`, `build`, `.dart_tool`, etc.).
  2. Raw unencrypted credential files (`.env*`, `*.pem`, `*.key`, private keys, API tokens).

Standard library only. Zero model tokens. Atomic writes (`tmp` + `os.replace`).
"""

from __future__ import annotations

import argparse
import fnmatch
import json
import os
import platform
import re
import shlex
import socket
import subprocess
import sys
from pathlib import Path
from typing import Iterable

ENV_DRIVE_DIR = "APLIARTE_DRIVE_BACKUP_DIR"
ENV_LEGACY_DRIVE_DIR = "ERBOLAMM_DRIVE_REPOS_DIR"
HOOK_MARKER = "# apliarte-gitignore-drive-backup"
MAX_FILE_BYTES = 5_000_000

CACHE_DIRS = frozenset(
    {
        ".git",
        "__pycache__",
        ".dart_tool",
        "node_modules",
        "build",
        "Pods",
        "DerivedData",
        ".codegraph",
        ".playwright-mcp",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
        ".venv",
        "venv",
        "instantaneas-paneles",
    }
)

CACHE_FILE_PATTERNS = (
    ".DS_Store",
    "*.pyc",
    "*.pyo",
    "*.tmp",
    "*.bak",
    "*.swp",
    "*.lock",
)

SECRET_FILE_PATTERNS = (
    ".env",
    ".env.*",
    ".npmrc",
    ".netrc",
    ".pypirc",
    "*.pem",
    "*.p8",
    "*.p12",
    "*.pfx",
    "*.ppk",
    "*.cer",
    "*.der",
    "*.crt",
    "*.mobileprovision",
    "*.key",
    "*.keystore",
    "*.jks",
    "*.kdbx",
    "*.sqlite",
    "*.sqlite3",
    "*.db",
    "key.properties",
    "google-services.json",
    "googleservice-info.plist",
    "dispositivos.json",
    "id_rsa*",
    "id_ed25519*",
    "*credentials*",
    "*secret*",
    "*token*",
    "*api_key*",
    "*apikey*",
    "*auth*",
)

SECRET_DIRS = frozenset({"secrets", "secret", "credentials", "private", ".ssh", ".gnupg", ".aws"})

SAFE_BINARY_EXTENSIONS = frozenset({".png", ".jpg", ".jpeg", ".webp", ".gif", ".pdf", ".ico"})

SECRET_CONTENT_RE: tuple[re.Pattern[str], ...] = (
    re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----"),
    re.compile(r"\bsk-[A-Za-z0-9_\-]{20,}"),
    re.compile(r"\bghp_[A-Za-z0-9]{20,}"),
    re.compile(r"\bxox[bp]-[A-Za-z0-9\-]{10,}"),
    re.compile(
        r"""["']?(?:api[_-]?key|access[_-]?token|private[_-]?key|client[_-]?secret|refresh[_-]?token|auth[_-]?token|device[_-]?token|secret|password|token)["']?\s*[:=]\s*["']?[^\s"',]{8,}""",
        re.IGNORECASE,
    ),
)


def _sanitized_hostname() -> str:
    raw = socket.gethostname().lower()
    return re.sub(r"\.{2,}|[^a-z0-9._-]+", "-", raw).strip(".-") or "local"


def default_node_id() -> str:
    override = os.environ.get("APLIARTE_NODE_ID", "").strip()
    if override:
        return override
    sys_name = platform.system().lower()
    host = _sanitized_hostname()
    if sys_name == "darwin":
        return f"asistente-mac-{host}"
    if sys_name == "windows":
        return f"asistente-windows-{host}"
    if sys_name == "linux":
        return f"asistente-linux-{host}"
    return f"nodo-{host}"


def resolve_drive_dest(explicit_dest: Path | None) -> Path | None:
    if explicit_dest is not None:
        return Path(explicit_dest)
    for var in (ENV_DRIVE_DIR, ENV_LEGACY_DRIVE_DIR):
        val = os.environ.get(var, "").strip()
        if val:
            return Path(val).expanduser()
    return None


def _matches_any(name: str, patterns: Iterable[str]) -> bool:
    low = name.lower()
    return any(fnmatch.fnmatch(low, pat.lower()) for pat in patterns)


def _is_binary(raw: bytes) -> bool:
    return b"\x00" in raw[:8192]


def list_gitignored_files(repo_root: Path) -> list[Path]:
    """Return concrete regular files under `repo_root` that are ignored by Git (fail-closed)."""
    repo_root = repo_root.resolve()
    if not (repo_root / ".git").exists():
        raise ValueError(f"El directorio no es un repositorio Git inicializado: {repo_root}")

    proc = subprocess.run(
        ["git", "-C", str(repo_root), "ls-files", "--others", "-i", "--exclude-standard", "-z"],
        capture_output=True,
        check=False,
    )
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", errors="ignore").strip()
        raise RuntimeError(f"Fallo al enumerar archivos ignorados con Git (rc={proc.returncode}): {err}")

    rels = [p for p in proc.stdout.decode("utf-8", errors="ignore").split("\0") if p]
    files: list[Path] = []
    for rel in sorted(rels):
        full = repo_root / rel
        if full.is_symlink():
            continue
        if full.is_file():
            files.append(full)
        elif full.is_dir():
            for root_str, dirnames, filenames in os.walk(full, followlinks=False):
                current_root = Path(root_str)
                dirnames[:] = [d for d in sorted(dirnames) if not (current_root / d).is_symlink()]
                for fname in sorted(filenames):
                    sub = current_root / fname
                    if not sub.is_symlink() and sub.is_file():
                        files.append(sub)
    return files


def classify_file(repo_root: Path, file_path: Path) -> tuple[str, bytes | None]:
    """Return ('copy', bytes) or ('skip_<reason>', None)."""
    rel_parts = file_path.relative_to(repo_root).parts
    if any(part in CACHE_DIRS for part in rel_parts[:-1]):
        return "skip_cache_dir", None
    if any(part.lower() in SECRET_DIRS for part in rel_parts[:-1]):
        return "skip_secret_dir", None
    if _matches_any(file_path.name, CACHE_FILE_PATTERNS):
        return "skip_cache_file", None
    # Allow *.env.example templates, block real secret filenames.
    if not file_path.name.lower().endswith(".example") and _matches_any(
        file_path.name, SECRET_FILE_PATTERNS
    ):
        return "skip_secret_name", None

    try:
        size = file_path.stat().st_size
    except OSError:
        return "skip_unreadable", None
    if size > MAX_FILE_BYTES:
        return "skip_too_large", None

    try:
        raw = file_path.read_bytes()
    except OSError:
        return "skip_unreadable", None

    if _is_binary(raw):
        if file_path.suffix.lower() not in SAFE_BINARY_EXTENSIONS:
            return "skip_binary_untrusted", None
        return "copy", raw

    try:
        text = raw.decode("utf-8", errors="strict")
    except UnicodeDecodeError:
        if file_path.suffix.lower() not in SAFE_BINARY_EXTENSIONS:
            return "skip_binary_untrusted", None
        return "copy", raw

    if any(pat.search(text) for pat in SECRET_CONTENT_RE):
        return "skip_secret_content", None

    return "copy", raw


def _assert_no_symlink_components(anchor: Path, target: Path) -> None:
    """Refuse writing through any existing symlink component under `anchor`."""
    rel_parts = target.relative_to(anchor).parts
    cur = anchor
    for part in rel_parts:
        cur = cur / part
        if cur.is_symlink():
            raise ValueError(f"Enlace simbolico no permitido en ruta de respaldo: {cur}")


def atomic_write(dest_file: Path, payload: bytes) -> None:
    dest_file.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest_file.with_name(f".{dest_file.name}.tmp.{os.getpid()}")
    tmp.write_bytes(payload)
    os.replace(tmp, dest_file)


def backup_gitignored_to_drive(
    repo_root: Path,
    drive_base: Path,
    *,
    node_id: str | None = None,
    dry_run: bool = False,
) -> dict[str, object]:
    """Mirror safe gitignored files from `repo_root` into `<drive_base>/<repo>/<node>/gitignore/`."""
    raw_drive = Path(drive_base)
    if raw_drive.is_symlink():
        raise ValueError(f"La carpeta base de Google Drive no puede ser un enlace simbolico: {raw_drive}")
    repo_root = Path(repo_root).resolve()
    drive_base = raw_drive.resolve()
    if not drive_base.exists():
        raise FileNotFoundError(
            f"La carpeta base de Google Drive no está montada o no existe: {drive_base}"
        )
    if repo_root == drive_base or repo_root in drive_base.parents:
        raise ValueError("La carpeta de respaldo en Drive debe estar fuera del repositorio.")

    raw_node = (node_id or default_node_id()).strip()
    resolved_node = re.sub(r"\.{2,}|[^A-Za-z0-9._-]+", "-", raw_node).strip(".-") or "nodo"
    unvalidated_target = drive_base / repo_root.name / resolved_node / "gitignore"
    _assert_no_symlink_components(drive_base, unvalidated_target)
    target_root = unvalidated_target.resolve()

    if (
        repo_root == target_root
        or repo_root in target_root.parents
        or target_root in repo_root.parents
        or drive_base not in target_root.parents
    ):
        raise ValueError(
            "La ruta efectiva de respaldo en Drive cae dentro del repositorio o escapa de la carpeta base."
        )

    candidates = list_gitignored_files(repo_root)
    copied: list[str] = []
    unchanged: list[str] = []
    skipped: list[dict[str, str]] = []

    for fpath in candidates:
        rel = fpath.relative_to(repo_root).as_posix()
        verdict, raw = classify_file(repo_root, fpath)
        if verdict != "copy" or raw is None:
            skipped.append({"archivo": rel, "motivo": verdict})
            continue

        candidate_dest = target_root / rel
        try:
            _assert_no_symlink_components(drive_base, candidate_dest)
        except ValueError:
            skipped.append({"archivo": rel, "motivo": "skip_symlink_target"})
            continue

        dest_file = candidate_dest.resolve()
        if target_root not in dest_file.parents or drive_base not in dest_file.parents:
            skipped.append({"archivo": rel, "motivo": "skip_path_traversal"})
            continue

        if dest_file.is_file():
            try:
                if dest_file.read_bytes() == raw:
                    unchanged.append(rel)
                    continue
            except OSError:
                pass

        if not dry_run:
            atomic_write(dest_file, raw)
        copied.append(rel)

    return {
        "repositorio": repo_root.name,
        "nodo": resolved_node,
        "destino_drive": str(target_root),
        "dry_run": dry_run,
        "copiados": copied,
        "sin_cambios": unchanged,
        "excluidos": skipped,
    }


SAFE_HOOK_SHEBANGS = (
    "#!/bin/sh",
    "#!/usr/bin/env sh",
    "#!/bin/bash",
    "#!/usr/bin/env bash",
)


def _resolve_hooks_dir(repo_root: Path) -> Path:
    proc = subprocess.run(
        ["git", "-C", str(repo_root), "rev-parse", "--git-path", "hooks"],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode == 0 and proc.stdout.strip():
        candidate = Path(proc.stdout.strip())
        if not candidate.is_absolute():
            candidate = repo_root / candidate
        return candidate
    return repo_root / ".git" / "hooks"


def install_pre_push_hook(repo_root: Path, script_path: Path) -> Path:
    """Install idempotent non-blocking pre-push and post-merge hooks triggering Drive gitignore backup."""
    repo_root = Path(repo_root).resolve()
    hooks_dir = _resolve_hooks_dir(repo_root)
    if hooks_dir.is_symlink():
        raise ValueError(f"El directorio de hooks no puede ser un enlace simbolico: {hooks_dir}")
    if not hooks_dir.is_dir():
        raise FileNotFoundError(f"No se encontró directorio de hooks en {hooks_dir}")
    quoted_py = shlex.quote(sys.executable)
    quoted_script = shlex.quote(str(Path(script_path).resolve()))
    quoted_repo = shlex.quote(str(repo_root))
    snippet = (
        f"\n{HOOK_MARKER}\n"
        f"__apliarte_prev_rc=$?\n"
        f'if [ -n "${{{ENV_DRIVE_DIR}:-}}" ] || [ -n "${{{ENV_LEGACY_DRIVE_DIR}:-}}" ]; then\n'
        f"  {quoted_py} {quoted_script} --repo {quoted_repo} || true\n"
        f"fi\n"
        f'exit "$__apliarte_prev_rc"\n'
    )
    primary_hook = hooks_dir / "pre-push"
    for hook_name in ("pre-push", "post-merge"):
        hook_file = hooks_dir / hook_name
        if hook_file.is_symlink():
            raise ValueError(f"Se rechaza modificar un hook que es enlace simbolico: {hook_file}")
        if hook_file.is_file():
            existing = hook_file.read_text(encoding="utf-8")
            if HOOK_MARKER in existing:
                continue
            non_empty = [ln.strip() for ln in existing.splitlines() if ln.strip()]
            first_line = non_empty[0] if non_empty else ""
            if not any(first_line.startswith(sb) for sb in SAFE_HOOK_SHEBANGS):
                raise ValueError(
                    f"El hook existente {hook_name} usa un interprete no compatible para encadenado shell: {first_line!r}"
                )
            last_code_lines = [ln for ln in non_empty[1:] if not ln.startswith("#")]
            if last_code_lines and (
                last_code_lines[-1].startswith("exec ")
                or last_code_lines[-1].startswith("exit ")
                or last_code_lines[-1] == "exit"
            ):
                raise ValueError(
                    f"El hook existente {hook_name} termina con '{last_code_lines[-1]}', lo que impediria ejecutar el respaldo."
                )
            hook_file.write_text(existing.rstrip() + "\n" + snippet, encoding="utf-8")
        else:
            hook_file.write_text("#!/usr/bin/env sh\nset -e\n" + snippet, encoding="utf-8")
        os.chmod(hook_file, 0o755)
    return primary_hook


def main(argv: Iterable[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Respalda en Google Drive los archivos propios en .gitignore (excluyendo cachés y secretos crudos)."
    )
    parser.add_argument("--repo", type=Path, default=Path.cwd(), help="Ruta del repositorio local.")
    parser.add_argument(
        "--destino",
        type=Path,
        default=None,
        help=f"Carpeta montada de Google Drive (o define ${ENV_DRIVE_DIR}).",
    )
    parser.add_argument("--nodo", default=None, help="Identificador opcional del nodo actual.")
    parser.add_argument("--dry-run", action="store_true", help="Simula el respaldo sin escribir en Drive.")
    parser.add_argument(
        "--instalar-hook",
        action="store_true",
        help="Instala o encadena el gancho pre-push para respaldar .gitignore automáticamente.",
    )
    parser.add_argument("--json", action="store_true", help="Salida estructurada en JSON.")
    args = parser.parse_args(list(argv) if argv is not None else None)

    if args.instalar_hook:
        try:
            hook = install_pre_push_hook(args.repo, Path(__file__))
        except (FileNotFoundError, ValueError, RuntimeError) as exc:
            sys.stderr.write(f"{exc}\n")
            return 2
        if args.json:
            print(json.dumps({"ok": True, "hook": str(hook)}, indent=2))
        else:
            print(f"Gancho pre-push configurado en {hook}")
        return 0

    drive_dest = resolve_drive_dest(args.destino)
    if drive_dest is None:
        sys.stderr.write(
            f"Define --destino /ruta/a/tu/GoogleDrive o la variable {ENV_DRIVE_DIR} para respaldar .gitignore.\n"
        )
        return 1

    try:
        resumen = backup_gitignored_to_drive(
            args.repo,
            drive_dest,
            node_id=args.nodo,
            dry_run=args.dry_run,
        )
    except (FileNotFoundError, ValueError, RuntimeError) as exc:
        sys.stderr.write(f"{exc}\n")
        return 2

    if args.json:
        print(json.dumps(resumen, indent=2, ensure_ascii=False))
    else:
        modo = "[SIMULACION] " if args.dry_run else ""
        print(
            f"{modo}Respaldo .gitignore -> Drive ({resumen['repositorio']} / {resumen['nodo']}): "
            f"{len(resumen['copiados'])} copiados, "
            f"{len(resumen['sin_cambios'])} sin cambios, "
            f"{len(resumen['excluidos'])} excluidos."
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
