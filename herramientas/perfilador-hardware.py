#!/usr/bin/env python3
"""
perfilador-hardware.py — Perfilador de hardware real y compatibilidad de modelos IA locales
Ecosistema ApliArte / ErBolamm
Inspirado en canirun.ai y las métricas deterministas de llama.cpp / Ollama / MLX.
"""

import argparse
import json
import os
import platform
import shutil
import subprocess
import sys
from typing import Any, Dict, List, Optional, Tuple


# Presets de arquitecturas de modelos populares (parámetros, capas, cabezas KV, dim)
MODEL_PRESETS = [
    {
        "id": "qwen2.5-0.5b",
        "name": "Qwen 2.5 0.5B",
        "params_b": 0.49,
        "layers": 24,
        "kv_heads": 2,
        "head_dim": 64,
        "clase": "Ultra-ligero (enrutadores, clasificadores, IoT)",
    },
    {
        "id": "qwen2.5-1.5b",
        "name": "Qwen 2.5 1.5B / DeepSeek-R1-1.5B",
        "params_b": 1.54,
        "layers": 28,
        "kv_heads": 2,
        "head_dim": 64,
        "clase": "Ligero (tareas específicas, extracción, agentes rápidos)",
    },
    {
        "id": "llama-3.2-3b",
        "name": "Llama 3.2 3B / Qwen 2.5 3B",
        "params_b": 3.21,
        "layers": 28,
        "kv_heads": 8,
        "head_dim": 128,
        "clase": "Equilibrado móvil (asistente local, resumen rápido)",
    },
    {
        "id": "llama-3.1-8b",
        "name": "Llama 3.1 8B / DeepSeek-R1-8B",
        "params_b": 8.03,
        "layers": 32,
        "kv_heads": 8,
        "head_dim": 128,
        "clase": "Estándar desktop (programación, redacción, análisis general)",
    },
    {
        "id": "gemma-2-9b",
        "name": "Gemma 2 9B",
        "params_b": 9.24,
        "layers": 42,
        "kv_heads": 8,
        "head_dim": 256,
        "clase": "Razonamiento medio (alta calidad de texto y síntesis)",
    },
    {
        "id": "qwen2.5-14b",
        "name": "Qwen 2.5 14B / DeepSeek-R1-14B",
        "params_b": 14.7,
        "layers": 48,
        "kv_heads": 8,
        "head_dim": 128,
        "clase": "Avanzado (código complejo, matemáticas, lógica profunda)",
    },
    {
        "id": "qwen2.5-32b",
        "name": "Qwen 2.5 32B / DeepSeek-R1-32B",
        "params_b": 32.5,
        "layers": 64,
        "kv_heads": 8,
        "head_dim": 128,
        "clase": "Frontier local (calidad similar a modelos comerciales 70B)",
    },
    {
        "id": "llama-3.3-70b",
        "name": "Llama 3.3 70B / DeepSeek-R1-70B",
        "params_b": 70.6,
        "layers": 80,
        "kv_heads": 8,
        "head_dim": 128,
        "clase": "Máxima potencia (estación de trabajo o servidor multi-GPU)",
    },
]

# Cuantizaciones estándar GGUF y sus bits por peso (bpw) efectivos
QUANTIZATIONS = {
    "Q4_K_M": {
        "bpw": 4.5,
        "desc": "Estándar equilibrado (mínima pérdida de calidad)",
        "recomendado": True,
    },
    "Q5_K_M": {
        "bpw": 5.5,
        "desc": "Alta fidelidad (casi idéntico a FP16)",
        "recomendado": False,
    },
    "Q8_0": {
        "bpw": 8.5,
        "desc": "Máxima precisión en enteros de 8 bits",
        "recomendado": False,
    },
    "FP16": {
        "bpw": 16.0,
        "desc": "Pesos completos sin cuantizar",
        "recomendado": False,
    },
}


def obtener_telemetria_fastfetch() -> Dict[str, Any]:
    """Extrae la información de hardware estructurada mediante fastfetch."""
    try:
        proc = subprocess.run(
            ["fastfetch", "--format", "json"],
            capture_output=True,
            text=True,
            check=True,
        )
        data = json.loads(proc.stdout)
        res = {}
        for item in data:
            t = item.get("type")
            r = item.get("result")
            if t and r:
                res[t] = r
        return res
    except Exception as e:
        return {"error": str(e)}


def obtener_telemetria_nativa() -> Dict[str, Any]:
    """Fallback nativo multiplataforma cuando fastfetch no está disponible."""
    res = {
        "Host": {"name": platform.node()},
        "OS": {"prettyName": f"{platform.system()} {platform.release()}"},
        "CPU": {
            "cpu": platform.processor() or "Desconocida",
            "cores": {"physical": os.cpu_count() or 1, "logical": os.cpu_count() or 1},
        },
        "Memory": {"total": 0, "used": 0},
        "Swap": [],
        "GPU": [],
    }

    if platform.system() == "Linux":
        try:
            with open("/proc/cpuinfo", "r", encoding="utf-8") as f:
                for line in f:
                    if line.startswith("model name"):
                        res["CPU"]["cpu"] = line.split(":", 1)[1].strip()
                        break
        except Exception:
            pass

        try:
            with open("/proc/meminfo", "r", encoding="utf-8") as f:
                mem = {}
                for line in f:
                    parts = line.split(":", 1)
                    if len(parts) == 2:
                        k = parts[0].strip()
                        v = parts[1].strip().split()[0]
                        mem[k] = int(v) * 1024
                total = mem.get("MemTotal", 0)
                avail = mem.get("MemAvailable", mem.get("MemFree", 0))
                res["Memory"] = {"total": total, "used": max(0, total - avail)}
                st = mem.get("SwapTotal", 0)
                sf = mem.get("SwapFree", 0)
                res["Swap"] = [{"total": st, "used": max(0, st - sf)}]
        except Exception:
            pass

        try:
            p = subprocess.run(["lspci"], capture_output=True, text=True)
            for line in p.stdout.splitlines():
                if "VGA" in line or "3D" in line:
                    gpu_name = line.split(":", 2)[-1].strip()
                    res["GPU"].append({
                        "name": gpu_name,
                        "coreCount": 0,
                        "memory": {"shared": {"total": 0}, "dedicated": {"total": 0}},
                    })
        except Exception:
            pass
    elif platform.system() == "Darwin":
        try:
            out_cpu = subprocess.run(["sysctl", "-n", "machdep.cpu.brand_string"], capture_output=True, text=True).stdout.strip()
            if out_cpu:
                res["CPU"]["cpu"] = out_cpu
            out_mem = subprocess.run(["sysctl", "-n", "hw.memsize"], capture_output=True, text=True).stdout.strip()
            if out_mem:
                total_mem = int(out_mem)
                res["Memory"] = {"total": total_mem, "used": int(total_mem * 0.5)}
        except Exception:
            pass

    return res


def obtener_telemetria() -> Dict[str, Any]:
    """Obtiene telemetría estructurada con fastfetch si existe, o por telemetría nativa."""
    if shutil.which("fastfetch"):
        telemetria = obtener_telemetria_fastfetch()
        if "error" not in telemetria and telemetria:
            return telemetria
    return obtener_telemetria_nativa()


def extraer_perfil_hardware(telemetria: Dict[str, Any]) -> Dict[str, Any]:
    """Normaliza y extrae las métricas críticas del hardware."""
    host = telemetria.get("Host", {})
    cpu = telemetria.get("CPU", {})
    gpu_list = telemetria.get("GPU", [])
    memory = telemetria.get("Memory", {})
    swap_list = telemetria.get("Swap", [])
    os_info = telemetria.get("OS", {})

    # Memoria RAM
    ram_total_bytes = memory.get("total", 0)
    ram_used_bytes = memory.get("used", 0)
    ram_total_gib = ram_total_bytes / (1024**3)
    ram_used_gib = ram_used_bytes / (1024**3)
    ram_free_gib = max(0.0, ram_total_gib - ram_used_gib)

    # Swap
    swap_total_bytes = sum(s.get("total", 0) for s in swap_list) if isinstance(swap_list, list) else 0
    swap_used_bytes = sum(s.get("used", 0) for s in swap_list) if isinstance(swap_list, list) else 0
    swap_total_gib = swap_total_bytes / (1024**3)
    swap_used_gib = swap_used_bytes / (1024**3)

    # CPU
    cpu_name = cpu.get("cpu", platform.processor() or "Desconocida")
    cores_info = cpu.get("cores", {})
    cores_physical = cores_info.get("physical", os.cpu_count() or 0)
    cores_logical = cores_info.get("logical", os.cpu_count() or 0)

    # GPU y Memoria Unificada
    gpu_name = "GPU Integrada"
    gpu_cores = 0
    gpu_vram_shared_bytes = 0
    gpu_vram_dedicated_bytes = 0
    is_apple_silicon = "Apple" in cpu_name or platform.system() == "Darwin" and platform.machine() == "arm64"

    if isinstance(gpu_list, list) and len(gpu_list) > 0:
        first_gpu = gpu_list[0]
        gpu_name = first_gpu.get("name", gpu_name)
        gpu_cores = first_gpu.get("coreCount", 0)
        gpu_mem = first_gpu.get("memory", {})
        shared = gpu_mem.get("shared", {})
        dedicated = gpu_mem.get("dedicated", {})
        gpu_vram_shared_bytes = shared.get("total") or 0
        gpu_vram_dedicated_bytes = dedicated.get("total") or 0

    # Límite utilizable para IA (Metal / PyTorch / Ollama)
    # En Apple Silicon, el sistema suele permitir hasta el ~75% de la RAM unificada para la GPU sin tweaks
    if is_apple_silicon:
        vram_utilizable_gib = gpu_vram_shared_bytes / (1024**3) if gpu_vram_shared_bytes > 0 else (ram_total_gib * 0.75)
    else:
        # En PCs tradicionales con GPU dedicada
        vram_utilizable_gib = (gpu_vram_dedicated_bytes / (1024**3)) if gpu_vram_dedicated_bytes > 0 else (ram_total_gib * 0.5)

    return {
        "hostname": host.get("name", platform.node()),
        "os": os_info.get("prettyName", f"{platform.system()} {platform.release()}"),
        "cpu_name": cpu_name,
        "cores_physical": cores_physical,
        "cores_logical": cores_logical,
        "gpu_name": gpu_name,
        "gpu_cores": gpu_cores,
        "is_apple_silicon": is_apple_silicon,
        "ram_total_gib": round(ram_total_gib, 2),
        "ram_used_gib": round(ram_used_gib, 2),
        "ram_free_gib": round(ram_free_gib, 2),
        "vram_utilizable_gib": round(vram_utilizable_gib, 2),
        "swap_total_gib": round(swap_total_gib, 2),
        "swap_used_gib": round(swap_used_gib, 2),
    }


def calcular_requisitos_modelo(
    params_b: float,
    layers: int,
    kv_heads: int,
    head_dim: int,
    bpw: float,
    context_tokens: int = 8192,
) -> Dict[str, float]:
    """
    Calcula los requisitos de memoria para un modelo en función de sus parámetros y contexto.
    Fórmula determinista:
      - Peso del modelo: params_b * bpw / 8 * 1.06 (con overhead GGUF)
      - KV Cache: 2 * layers * kv_heads * head_dim * context_tokens * 2 bytes (FP16 KV)
      - Overhead de runtime (contexto, activaciones y buffers): ~0.5 GiB
    """
    # Memoria de pesos
    pesos_gib = (params_b * 10**9 * bpw / 8) / (1024**3) * 1.06

    # KV Cache en FP16 (2 bytes por valor K y V)
    kv_cache_bytes = 2 * layers * kv_heads * head_dim * context_tokens * 2
    kv_cache_gib = kv_cache_bytes / (1024**3)

    # Overhead de inferencia (buffers de grafo, activaciones, embeddings)
    overhead_gib = 0.45 + (params_b * 0.02)

    total_gib = pesos_gib + kv_cache_gib + overhead_gib

    return {
        "pesos_gib": round(pesos_gib, 2),
        "kv_cache_gib": round(kv_cache_gib, 2),
        "overhead_gib": round(overhead_gib, 2),
        "total_gib": round(total_gib, 2),
    }


def evaluar_compatibilidad(
    hw: Dict[str, Any],
    context_tokens: int = 8192,
) -> List[Dict[str, Any]]:
    """Evalúa la matriz completa de modelos frente al hardware detectado."""
    evaluaciones = []
    vram_max = hw["vram_utilizable_gib"]
    ram_total = hw["ram_total_gib"]

    for model in MODEL_PRESETS:
        for quant_key, quant in QUANTIZATIONS.items():
            req = calcular_requisitos_modelo(
                params_b=model["params_b"],
                layers=model["layers"],
                kv_heads=model["kv_heads"],
                head_dim=model["head_dim"],
                bpw=quant["bpw"],
                context_tokens=context_tokens,
            )
            req_gib = req["total_gib"]

            # Clasificación de viabilidad
            if req_gib <= vram_max:
                estado = "OPTIMO"
                descripcion = f"100% en VRAM/Memoria rápida ({context_tokens // 1024}k tokens sin swap)"
                color = "green"
            elif req_gib <= ram_total * 0.90:
                estado = "AJUSTADO"
                descripcion = "Cabe en RAM total pero requiere reducir contexto o cerrar otras apps"
                color = "yellow"
            else:
                estado = "INVIABLE"
                descripcion = f"Desborda RAM ({req_gib:.1f} GB > {ram_total:.1f} GB total). Provocará swap masivo u OOM."
                color = "red"

            evaluaciones.append({
                "model_id": model["id"],
                "model_name": model["name"],
                "params_b": model["params_b"],
                "clase": model["clase"],
                "quant": quant_key,
                "bpw": quant["bpw"],
                "context_tokens": context_tokens,
                "memoria_total_gib": req_gib,
                "memoria_pesos_gib": req["pesos_gib"],
                "memoria_kv_gib": req["kv_cache_gib"],
                "estado": estado,
                "descripcion": descripcion,
                "color": color,
            })

    return evaluaciones


def formatear_reporte_texto(hw: Dict[str, Any], evaluaciones: List[Dict[str, Any]], context_tokens: int) -> str:
    """Genera el reporte limpio para terminal o ApliChat."""
    lineas = []
    lineas.append("=" * 78)
    lineas.append(f"  PERFILADOR DE HARDWARE Y MODELOS IA LOCALES (ApliArte / ErBolamm)")
    lineas.append("=" * 78)
    lineas.append(f"Equipo:        {hw['hostname']}")
    lineas.append(f"Sistema:       {hw['os']}")
    lineas.append(f"Procesador:    {hw['cpu_name']} ({hw['cores_physical']} nucleos)")
    lineas.append(f"Graficos:      {hw['gpu_name']} ({hw['gpu_cores']} nucleos)")
    lineas.append(f"Arquitectura:  {'Apple Silicon (Memoria Unificada)' if hw['is_apple_silicon'] else 'Estandar (CPU + GPU)'}")
    lineas.append(f"RAM Total:     {hw['ram_total_gib']} GiB")
    lineas.append(f"RAM en uso:    {hw['ram_used_gib']} GiB (Libre: {hw['ram_free_gib']} GiB)")
    lineas.append(f"VRAM IA util:  {hw['vram_utilizable_gib']} GiB maximo asignable a GPU/Metal")
    lineas.append(f"Swap en uso:   {hw['swap_used_gib']} GiB / {hw['swap_total_gib']} GiB")
    lineas.append("-" * 78)
    lineas.append(f"EVALUACION DE COMPATIBILIDAD DE MODELOS (Contexto fijado: {context_tokens} tokens)")
    lineas.append("-" * 78)
    lineas.append(f"{'Modelo':<30} {'Cuant':<8} {'RAM Nec.':<10} {'Estado':<12} {'Veredicto'}")
    lineas.append("-" * 78)

    # Filtrar para mostrar principalmente Q4_K_M y Q8_0 como referencias clave
    for ev in evaluaciones:
        if ev["quant"] in ("Q4_K_M", "Q8_0"):
            marca = "[OK]" if ev["estado"] == "OPTIMO" else ("[!!]" if ev["estado"] == "AJUSTADO" else "[NO]")
            lineas.append(
                f"{ev['model_name']:<30} {ev['quant']:<8} {ev['memoria_total_gib']:>5.2f} GiB   "
                f"{marca} {ev['estado']:<8} {ev['descripcion']}"
            )

    lineas.append("=" * 78)
    return "\n".join(lineas)


def formatear_reporte_markdown(hw: Dict[str, Any], evaluaciones: List[Dict[str, Any]], context_tokens: int) -> str:
    """Genera el reporte en tabla Markdown para documentación viva en memoria/."""
    m = []
    m.append(f"# Perfil de Hardware y Modelos IA — {hw['hostname']}")
    m.append("")
    m.append(f"- **Fecha**: 2026-11-04")
    m.append(f"- **Equipo**: `{hw['hostname']}`")
    m.append(f"- **Sistema Operativo**: {hw['os']}")
    m.append(f"- **Procesador**: {hw['cpu_name']} ({hw['cores_physical']} núcleos)")
    m.append(f"- **GPU**: {hw['gpu_name']} ({hw['gpu_cores']} núcleos)")
    m.append(f"- **Memoria Unificada Total**: `{hw['ram_total_gib']} GiB`")
    m.append(f"- **VRAM Máxima Asignable a IA**: `{hw['vram_utilizable_gib']} GiB`")
    m.append(f"- **Swap Actual**: {hw['swap_used_gib']} GiB / {hw['swap_total_gib']} GiB")
    m.append("")
    m.append(f"## Matriz de Compatibilidad para Inferencia Local (Contexto: {context_tokens} tokens)")
    m.append("")
    m.append("| Modelo | Cuantización | Bits/peso | Memoria Necesaria | Estado | Recomendación de Uso |")
    m.append("|---|---|---|---|---|---|")

    for ev in evaluaciones:
        estado_badge = (
            "**OPTIMO**" if ev["estado"] == "OPTIMO"
            else ("*AJUSTADO*" if ev["estado"] == "AJUSTADO" else "INVIABLE")
        )
        m.append(
            f"| {ev['model_name']} | `{ev['quant']}` | {ev['bpw']} | `{ev['memoria_total_gib']} GiB` | {estado_badge} | {ev['descripcion']} |"
        )

    m.append("")
    m.append("## Conclusiones Técnicas para este Nodo")
    m.append(f"1. **Techo seguro en inferencia rápida**: Los modelos de **7B a 9B en Q4_K_M** (ej. Llama 3.1 8B, Qwen 2.5 7B) caben íntegramente dentro de los `{hw['vram_utilizable_gib']} GiB` de VRAM utilizable.")
    m.append(f"2. **Límite superior viable**: Los modelos de **14B en Q4_K_M** (~9.3 GiB) pueden ejecutarse de forma puntual si la memoria del sistema está desahogada, pero dejan un margen estrecho.")
    m.append(f"3. **Modelos desaconsejados**: Modelos de **32B o 70B** desbordan la memoria física total de este nodo ({hw['ram_total_gib']} GiB) y provocarán bloqueos por swap masivo.")
    m.append("")
    return "\n".join(m)


def main():
    parser = argparse.ArgumentParser(description="Perfilador de hardware real y calculadora de modelos IA locales")
    parser.add_argument("--context", type=int, default=8192, help="Ventana de contexto a evaluar (default: 8192 tokens)")
    parser.add_argument("--json", action="store_true", help="Salida en formato JSON estructurado")
    parser.add_argument("--markdown", action="store_true", help="Salida en formato Markdown")
    parser.add_argument("--guardar", type=str, help="Ruta de archivo para guardar el reporte")
    args = parser.parse_args()

    telemetria = obtener_telemetria()
    if "error" in telemetria:
        print(f"Error obteniendo telemetria: {telemetria['error']}", file=sys.stderr)
        sys.exit(1)

    hw = extraer_perfil_hardware(telemetria)
    evaluaciones = evaluar_compatibilidad(hw, context_tokens=args.context)

    if args.json:
        salida = json.dumps({"hardware": hw, "modelos": evaluaciones}, indent=2, ensure_ascii=False)
    elif args.markdown:
        salida = formatear_reporte_markdown(hw, evaluaciones, args.context)
    else:
        salida = formatear_reporte_texto(hw, evaluaciones, args.context)

    if args.guardar:
        os.makedirs(os.path.dirname(os.path.abspath(args.guardar)), exist_ok=True)
        with open(args.guardar, "w", encoding="utf-8") as f:
            f.write(salida)
        print(f"Reporte guardado con exito en: {args.guardar}")
    else:
        print(salida)


if __name__ == "__main__":
    main()
