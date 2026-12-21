#!/usr/bin/env python3
"""Inventory of AI terminals (coding agents) and support tools on this node.

Standard library only, zero tokens, read-only unless --escribir is given.
"""
import argparse
import datetime
import json
import os
import platform
import signal
import socket
import subprocess
import sys
from pathlib import Path

UNKNOWN = "desconocida"

# (id, display name, executable candidates)
TERMINALS = [
    ("claude", "Claude Code", ["claude"]),
    ("codex", "Codex CLI", ["codex"]),
    ("agy", "Antigravity", ["agy"]),
    ("grok", "Grok CLI", ["grok"]),
    ("omp", "omp", ["omp"]),
    ("pi", "pi", ["pi"]),
    ("opencode", "OpenCode", ["opencode"]),
    ("minimax", "MiniMax Code", ["mcode"]),
    ("gemini", "Gemini CLI", ["gemini"]),
    ("cursor", "cursor-agent", ["cursor-agent"]),
    ("kimi", "kimi", ["kimi"]),
    ("qwen", "qwen", ["qwen"]),
    ("kilo", "kilo", ["kilo"]),
    ("hermes", "hermes", ["hermes"]),
]

SUPPORT_TOOLS = [
    ("engram", "engram", ["engram"]),
    ("gentle-ai", "gentle-ai", ["gentle-ai"]),
    ("herdr", "herdr", ["herdr"]),
    ("wireguard", "wg", ["wg"]),
    ("git", "git", ["git"]),
    ("python3", "python3", ["python3"]),
]


def find_executable(candidates, dirs):
    for directory in dirs:
        for name in candidates:
            path = os.path.join(directory, name)
            if os.path.isfile(path) and os.access(path, os.X_OK):
                return path
    return None


def run_with_timeout(cmd, timeout):
    """Run cmd, return stdout text or None on failure/timeout (kills the group)."""
    try:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL,
            start_new_session=True,
        )
    except OSError:
        return None
    try:
        out, _ = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except OSError:
            pass
        proc.communicate()
        return None
    if proc.returncode != 0:
        return None
    return out.decode("utf-8", "replace")


def get_version(path, timeout):
    out = run_with_timeout([path, "--version"], timeout)
    if out is None:
        return UNKNOWN
    lines = out.strip().splitlines()
    first = lines[0].strip()[:80] if lines else ""
    return first or UNKNOWN


def shorten_home(path, home):
    home = home.rstrip(os.sep)
    if home and (path == home or path.startswith(home + os.sep)):
        return "~" + path[len(home):]
    return path


def mtime_date(path):
    try:
        ts = os.stat(os.path.realpath(path)).st_mtime
        return datetime.date.fromtimestamp(ts).isoformat()
    except OSError:
        return UNKNOWN


def detector_engines(home, timeout):
    """Ids reported by the orchestrators' detector, or None when unavailable."""
    candidates = []
    orq = os.environ.get("ORQUESTADOR_HOME")
    if orq:
        candidates.append(os.path.join(orq, "bin", "runtime_config.py"))
    candidates.append(os.path.join(home, "trabajo", "orquestador-apliarte", "bin", "runtime_config.py"))
    for script in candidates:
        if os.path.isfile(script):
            out = run_with_timeout([sys.executable or "python3", script, "engines"], timeout)
            if out is None:
                return None
            ids = set()
            for line in out.splitlines():
                first = line.split("\t")[0].strip()
                if first:
                    ids.add(first)
            return ids
    return None


def list_git_repos(repos_dir):
    """Return sorted basenames of git repositories directly inside repos_dir (no paths or remotes)."""
    root = Path(repos_dir)
    if not root.is_dir():
        return []
    names = []
    for child in sorted(root.iterdir(), key=lambda p: p.name):
        if not child.is_dir() or child.name.startswith("."):
            continue
        if (child / ".git").exists():
            names.append(child.name)
    return sorted(names)


def build_inventory(path_extra=(), timeout=5, search_path=None, home=None, repos_dir=None):
    home = home if home is not None else str(Path.home())
    if search_path is None:
        search_path = os.environ.get("PATH", "")
    dirs = [d for d in list(path_extra) + search_path.split(os.pathsep) if d]
    detected = detector_engines(home, timeout)

    def collect(catalogue, with_detector):
        found, missing = [], []
        for ident, name, candidates in catalogue:
            path = find_executable(candidates, dirs)
            if path is None:
                missing.append(ident)
                continue
            entry = {
                "id": ident,
                "name": name,
                "path": shorten_home(path, home),
                "version": get_version(path, timeout),
                "binary_mtime": mtime_date(path),
                "installed": True,
            }
            if with_detector:
                entry["detectado_por_el_motor"] = None if detected is None else ident in detected
            found.append(entry)
        return found, missing

    terminals, missing = collect(TERMINALS, True)
    tools, _ = collect(SUPPORT_TOOLS, False)
    result = {
        "nodo": {
            "hostname": socket.gethostname(),
            "os": platform.system(),
            "os_version": platform.release(),
            "arch": platform.machine(),
            "python": platform.python_version(),
            "generated": datetime.datetime.now().strftime("%Y-%m-%dT%H:%M"),
        },
        "terminales": terminals,
        "no_instaladas": missing,
        "herramientas_soporte": tools,
    }
    if repos_dir is not None:
        result["repositorios"] = list_git_repos(repos_dir)
    return result


def node_filename():
    host = socket.gethostname().lower().replace(" ", "-")
    return host + "-terminales.json"


def render_json(inv):
    return json.dumps(inv, sort_keys=True, indent=2, ensure_ascii=False) + "\n"


def render_markdown(inv):
    nodo = inv["nodo"]
    lines = [
        "Inventario de terminales del nodo %s (%s %s, %s)" % (
            nodo["hostname"], nodo["os"], nodo["os_version"], nodo["arch"]),
        "",
        "| Terminal | Version | Ruta | Fecha del binario | Motor |",
        "| --- | --- | --- | --- | --- |",
    ]
    motor = {True: "si", False: "no", None: "sin detector"}
    for t in inv["terminales"]:
        lines.append("| %s | %s | %s | %s | %s |" % (
            t["name"], t["version"], t["path"], t["binary_mtime"],
            motor[t["detectado_por_el_motor"]]))
    lines += ["", "No instaladas: " + (", ".join(inv["no_instaladas"]) or "ninguna"), "",
              "Herramientas de apoyo:"]
    for t in inv["herramientas_soporte"]:
        lines.append("- %s: %s" % (t["name"], t["version"]))
    if "repositorios" in inv:
        lines += ["", "Repositorios locales: " + (", ".join(inv["repositorios"]) or "ninguno")]
    return "\n".join(lines) + "\n"


class SpanishParser(argparse.ArgumentParser):
    def error(self, message):
        sys.stderr.write("Argumentos no validos: %s\n" % message)
        sys.exit(1)


def main(argv=None, search_path=None, home=None):
    parser = SpanishParser(description="Inventario de terminales de inteligencia artificial de este nodo.")
    parser.add_argument("--json", action="store_true", help="salida en JSON")
    parser.add_argument("--escribir", metavar="RUTA_DIRECTORIO", help="escribe <nodo>-terminales.json en ese directorio")
    parser.add_argument("--sobrescribir", action="store_true", help="permite sobrescribir el archivo existente")
    parser.add_argument("--path-extra", action="append", default=[], metavar="DIR", help="directorio extra de busqueda")
    parser.add_argument("--repos", metavar="DIR", default=None, help="lista solo nombres base de repositorios Git en DIR")
    parser.add_argument("--timeout", type=float, default=5, help="segundos por consulta de version")
    args = parser.parse_args(argv)

    inv = build_inventory(args.path_extra, args.timeout, search_path, home, repos_dir=args.repos)

    if args.escribir:
        directory = Path(args.escribir)
        if not directory.is_dir():
            sys.stderr.write("El directorio %s no existe.\n" % args.escribir)
            return 1
        target = directory / node_filename()
        if target.exists() and not args.sobrescribir:
            sys.stderr.write("El archivo %s ya existe; use --sobrescribir para reemplazarlo.\n" % target.name)
            return 1
        target.write_text(render_json(inv), encoding="utf-8")
        print("Inventario escrito en %s" % target.name)
        return 0

    sys.stdout.write(render_json(inv) if args.json else render_markdown(inv))
    return 0


if __name__ == "__main__":
    sys.exit(main())
