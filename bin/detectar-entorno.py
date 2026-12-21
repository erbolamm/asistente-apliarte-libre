#!/usr/bin/env python3
"""
detectar-entorno.py - Detector soberano de entorno multiplataforma para el Asistente ApliArte.
Identifica el sistema anfitrión (macOS, Windows, WSL2, Linux), evalúa dependencias
y activa el protocolo espejo Mac -> PC cuando opera fuera del Mac mini.
"""

import sys
import os
import platform
import shutil
import json
from pathlib import Path

def marcador_rol_vps():
    """True si ~/.erbolamm/rol-nodo declara 'vps' en su primera linea no vacia.

    El marcador vive fuera de git y solo lo escribe cada equipo.
    """
    try:
        lineas = (Path.home() / ".erbolamm" / "rol-nodo").read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError):
        return False
    primera = next((linea.strip().lower() for linea in lineas if linea.strip()), "")
    return primera == "vps"


def detectar_sistema():
    sistema_raw = platform.system()
    info = {
        "sistema": sistema_raw,
        "release": platform.release(),
        "maquina": platform.machine(),
        "es_mac": sistema_raw == "Darwin",
        "es_windows": sistema_raw == "Windows",
        "es_wsl": False,
        "es_linux": sistema_raw == "Linux",
        "tipo_entorno": "desconocido"
    }

    if info["es_mac"]:
        info["tipo_entorno"] = "mac"
        info["nombre_asistente"] = "Asistente Mac"
        info["id_asistente"] = "asistente-mac"
        info["siglas_asistente"] = "As-ma"
    elif info["es_windows"]:
        info["tipo_entorno"] = "pc-windows-nativo"
        info["nombre_asistente"] = "Asistente Windows"
        info["id_asistente"] = "asistente-windows"
        info["siglas_asistente"] = "As-wi"
    elif info["es_linux"]:
        hostname = platform.node().lower()
        es_vps = (
            os.environ.get("APLIARTE_NODE_ROLE", "").lower() == "vps"
            or "vps" in hostname
            or "vps-node" in hostname
            or Path("/.dockerenv").exists()
            or marcador_rol_vps()
        )
        # Comprobar si es WSL (Windows Subsystem for Linux)
        if "WSL_DISTRO_NAME" in os.environ or "wsl" in platform.release().lower():
            info["es_wsl"] = True
            info["tipo_entorno"] = "pc-wsl2"
            info["nombre_asistente"] = "Asistente Windows"
            info["id_asistente"] = "asistente-windows"
            info["siglas_asistente"] = "As-wi"
        else:
            try:
                with open("/proc/version", "r") as f:
                    v = f.read().lower()
                    if "microsoft" in v or "wsl" in v:
                        info["es_wsl"] = True
                        info["tipo_entorno"] = "pc-wsl2"
                        info["nombre_asistente"] = "Asistente Windows"
                        info["id_asistente"] = "asistente-windows"
                        info["siglas_asistente"] = "As-wi"
                    elif es_vps:
                        info["tipo_entorno"] = "vps-linux"
                        info["nombre_asistente"] = "Asistente VPS"
                        info["id_asistente"] = "asistente-vps"
                        info["siglas_asistente"] = "As-vp"
                    else:
                        info["tipo_entorno"] = "linux-nativo"
                        info["nombre_asistente"] = "Asistente Linux"
                        info["id_asistente"] = "asistente-linux"
                        info["siglas_asistente"] = "As-li"
            except Exception:
                if es_vps:
                    info["tipo_entorno"] = "vps-linux"
                    info["nombre_asistente"] = "Asistente VPS"
                    info["id_asistente"] = "asistente-vps"
                    info["siglas_asistente"] = "As-vp"
                else:
                    info["tipo_entorno"] = "linux-nativo"
                    info["nombre_asistente"] = "Asistente Linux"
                    info["id_asistente"] = "asistente-linux"
                    info["siglas_asistente"] = "As-li"

    return info

def comprobar_herramientas():
    herramientas = ["git", "gh", "python3", "python", "dart", "firebase", "gcloud"]
    rutas_alternativas = {
        "gcloud": [
            "/opt/homebrew/share/google-cloud-sdk/bin/gcloud",
            "/usr/local/share/google-cloud-sdk/bin/gcloud",
            str(Path.home() / "google-cloud-sdk" / "bin" / "gcloud"),
        ],
    }
    estado = {}
    for h in herramientas:
        ruta = shutil.which(h)
        fuera_de_path = False
        if ruta is None:
            for alt in rutas_alternativas.get(h, []):
                if Path(alt).is_file() and os.access(alt, os.X_OK):
                    ruta = alt
                    fuera_de_path = True
                    break
        estado[h] = {
            "disponible": ruta is not None,
            "ruta": ruta or "",
            "fuera_de_path": fuera_de_path,
        }
    return estado

def comprobar_repositorios(info_sistema=None):
    home = Path.home()
    posibles_rutas = [
        os.environ.get("APLIARTE_REPOS"),
        home / "repos",
        Path("C:/repos") if platform.system() == "Windows" else None,
    ]
    repos_base = None
    for r in posibles_rutas:
        if r and Path(r).exists():
            repos_base = Path(r)
            break

    # Repositorios esperados según reparto soberano (reparto-repositorios-soberanos.md)
    if info_sistema and info_sistema.get("es_mac"):
        repos_esperados = ["asistente-apliarte", "orquestador-apliarte", "motor-apliarte", "tareas-apliarte", "app-demo"]
    elif info_sistema and (info_sistema.get("es_windows") or info_sistema.get("es_wsl")):
        repos_esperados = ["asistente-apliarte", "orquestador-apliarte", "motor-apliarte", "tareas-apliarte", "desktop-demo"]
    elif info_sistema and info_sistema.get("tipo_entorno") == "vps-linux":
        repos_esperados = ["asistente-apliarte", "motor-apliarte"]
    elif info_sistema and info_sistema.get("tipo_entorno") == "linux-nativo":
        repos_esperados = ["asistente-apliarte", "orquestador-apliarte", "motor-apliarte", "tareas-apliarte"]
    else:
        repos_esperados = ["asistente-apliarte", "orquestador-apliarte", "motor-apliarte", "tareas-apliarte"]

    existencia = {}
    for repo in repos_esperados:
        if repo == "erbolamm-trabajo":
            candidates = [home / "trabajo" / name for name in ("motor-apliarte", "erbolamm-trabajo")]
            if repos_base:
                candidates += [repos_base / name for name in ("motor-apliarte", "erbolamm-trabajo")]
        elif repo == "aplichat":
            candidates = [home / "trabajo" / "proyectos" / name for name in ("mensajero-apliarte", "aplichat")]
            if repos_base:
                candidates += [repos_base / name for name in ("mensajero-apliarte", "aplichat")]
        else:
            candidates = [repos_base / repo] if repos_base else []
        existencia[repo] = any(path.exists() for path in candidates)

    return {
        "repos_base": str(repos_base) if repos_base else None,
        "repos": existencia
    }

def main():
    formato_json = "--json" in sys.argv
    info_sistema = detectar_sistema()
    herramientas = comprobar_herramientas()
    repos = comprobar_repositorios(info_sistema)

    resultado = {
        "sistema": info_sistema,
        "herramientas": herramientas,
        "repositorios": repos
    }

    if formato_json:
        print(json.dumps(resultado, indent=2))
        return 0

    print("=== Diagnóstico de Entorno - Asistente ApliArte ===")
    print(f"Identidad Activa: {info_sistema['nombre_asistente']} (Lección 59)")
    print(f"Sistema Operativo: {info_sistema['sistema']} ({info_sistema['release']})")
    print(f"Arquitectura: {info_sistema['maquina']}")
    print(f"Tipo de Entorno Detectado: {info_sistema['tipo_entorno']}")
    print("-" * 50)

    if info_sistema["es_mac"]:
        print("[ESTADO] Estás en el Mac mini (Entorno nodriza principal).")
        print("Todas las herramientas nativas y modelos locales están disponibles.")
    elif info_sistema["es_wsl"]:
        print("[ESTADO] Estás en el PC bajo WSL2 (Entorno espejo recomendado).")
        print("Configuración óptima: compatible con bash, Python y herramientas de consola.")
        print("Acción requerida: Lee ARRANQUE-PC.md para validar la paridad de repositorios.")
    elif info_sistema["es_windows"]:
        print("[ESTADO] Estás en el PC bajo Windows nativo (PowerShell / CMD).")
        print("Atención: Los scripts .sh requieren WSL o Git Bash.")
        print("Acción requerida: Lee ARRANQUE-PC.md para configurar el entorno espejo.")
    else:
        print("[ESTADO] Estás en un entorno Linux estándar.")

    print("-" * 50)
    print("Herramientas clave:")
    for h, d in herramientas.items():
        if d["disponible"] and d.get("fuera_de_path"):
            marcador = "[FUERA-PATH]"
        elif d["disponible"]:
            marcador = "[OK]"
        else:
            marcador = "[FALTA]"
        print(f"  {marcador:12} {h:10} -> {d['ruta'] or 'No encontrado en PATH'}")

    print("-" * 50)
    print("Ruta base de repositorios:")
    if repos["repos_base"]:
        print(f"  Localizada en: {repos['repos_base']}")
        for r, existe in repos["repos"].items():
            st = "[OK]" if existe else "[FALTA]"
            print(f"    {st} {r}")
    else:
        print("  [AVISO] No se ha localizado la carpeta base ~/repos.")
        print("  Ejecuta el protocolo de clonado descrito en ARRANQUE-PC.md.")

    return 0

if __name__ == "__main__":
    sys.exit(main())
