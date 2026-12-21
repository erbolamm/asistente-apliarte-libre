#!/usr/bin/env python3
"""
cerrar-dia.py

Deterministic close of the day, owned by the Asistente ApliArte.

Default mode is a dry run: it prints the plan and executes nothing. Use
--ejecutar to act. Panes are closed only with --cerrar-paneles (after owner's
explicit order), and never panes labelled ja-- or marked no-tocar.
This script never runs git push.
"""

import argparse
import hashlib
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
MEMORIA = REPO_ROOT / "memoria"
FINAL_PHRASE = "Ya puedes cerrar la terminal."
PLACEHOLDER = "(sin datos)"
TABLE_HEADER = "| Proyecto | Estado | Pendiente | Primer paso mañana |"
FIELDS = ("proyecto", "estado", "pendiente", "siguiente")
CIERRE_MARKER = Path.home() / ".erbolamm" / "dia-cerrado.json"
DEFAULT_OFICINA_URL = "http://127.0.0.1:8791"


# Sufijo de archivo -> identidad estable del nodo soberano.
NODE_IDS = {
    "mac": "asistente-mac",
    "windows": "asistente-windows",
    "linux": "asistente-linux",
    "vps": "asistente-vps",
}


def _identidad():
    """identidad-nodo.py tiene guion en el nombre: se carga por ruta (fuente unica del nodo)."""
    spec = importlib.util.spec_from_file_location(
        "identidad_nodo", Path(__file__).resolve().parent / "identidad-nodo.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def detect_node_suffix():
    """Sovereign node suffix from the calculated identity (the only source of truth).

    The calculated identity comes from bin/detectar-entorno.py through identidad-nodo.py.
    Returns None when the node cannot be determined: callers must then refuse
    to act instead of attributing the relevo to the current computer.
    """
    node_id = _identidad().nodo_actual()
    return next((suffix for suffix, known in NODE_IDS.items() if known == node_id), None)


def resolve_node(nodo_flag=None):
    """Return (suffix, error). The calculated identity decides; --nodo and APLIARTE_NODE_ID only assert it.

    Any assertion that differs from the calculated node, or any undetectable identity,
    yields an error and the caller must write nothing.
    """
    calculated = detect_node_suffix()
    if calculated is None:
        return None, "No se puede determinar el nodo calculado; no se hace nada."
    claims = []
    if nodo_flag is not None:
        claims.append(("--nodo", nodo_flag))
    env_value = os.environ.get("APLIARTE_NODE_ID")
    if env_value is not None:
        claims.append(("APLIARTE_NODE_ID", env_value))
    for source, claimed in claims:
        if source == "--nodo":
            asserted = claimed
        else:
            asserted = next((s for s, nid in NODE_IDS.items() if nid == claimed.strip().lower()), None)
        if asserted != calculated:
            return None, (
                f"Conflicto de identidad: {source} indica '{claimed}' pero el nodo calculado es "
                f"{NODE_IDS[calculated]}. No se hace nada: un nodo nunca escribe ni lee como otro. "
                "Quita el flag o la variable."
            )
    return calculated, None


# ---------------------------------------------------------------- pure functions

_DASHES = re.compile("[\u2010-\u2015\u2212]")


def _fold(text):
    """NFKC, lowercase, strip, and map every Unicode dash or hyphen to ASCII '-'."""
    return _DASHES.sub("-", unicodedata.normalize("NFKC", str(text))).strip().lower()


def normalize_label(text):
    """Folded label where runs of spaces, underscores and hyphens become one hyphen."""
    return re.sub(r"-+", "-", re.sub(r"[\s_]+", "-", _fold(text)))


def _compact(text):
    """Folded text with all whitespace and underscores removed (hyphens kept)."""
    return re.sub(r"[\s_]+", "", _fold(text))


def _parse_agent_by_pane(agents_raw):
    """Map pane_id -> agent name from `herdr agent list` JSON. Never raises."""
    if not agents_raw:
        return {}
    try:
        items = json.loads(agents_raw)["result"]["agents"]
    except (ValueError, KeyError, TypeError):
        return {}
    if not isinstance(items, list):
        return {}
    mapping = {}
    for item in items:
        if not isinstance(item, dict):
            continue
        pane_id = item.get("pane_id")
        name = item.get("name") or item.get("id") or ""
        if isinstance(pane_id, str) and pane_id and isinstance(name, str) and name and pane_id not in mapping:
            mapping[pane_id] = name
    return mapping


def parse_panes(raw, agents_raw=None):
    """Parse `herdr pane list` JSON (optionally enriched with `herdr agent list`) into pane dicts."""
    try:
        items = json.loads(raw)["result"]["panes"]
    except (ValueError, KeyError, TypeError):
        return []
    if not isinstance(items, list):
        return []
    agent_by_pane = _parse_agent_by_pane(agents_raw)
    panes = []
    for item in items:
        if not isinstance(item, dict):
            continue
        pane_id = item.get("pane_id")
        if not isinstance(pane_id, str) or not pane_id:
            continue
        label = item.get("label")
        title = item.get("terminal_title")
        agent_name = item.get("agent_name")
        if not isinstance(agent_name, str) or not agent_name:
            agent_name = agent_by_pane.get(pane_id, "")
        entry = {
            "pane_id": pane_id,
            "label": label if isinstance(label, str) else "",
            "terminal_title": title if isinstance(title, str) else "",
        }
        if agent_name:
            entry["agent_name"] = agent_name
        panes.append(entry)
    return panes


def is_orchestrator(pane):
    label = normalize_label(pane.get("label", ""))
    agent_name = normalize_label(pane.get("agent_name", ""))
    return label.startswith("or-") or agent_name.startswith("or-")


def split_panes(panes):
    """Return (orchestrators, others)."""
    orqs = [p for p in panes if is_orchestrator(p)]
    others = [p for p in panes if not is_orchestrator(p)]
    return orqs, others


def label_matches(pane, names):
    """True if the pane label or registered agent name (also without the or- prefix) is in names."""
    wanted = {normalize_label(n) for n in (names or [])}
    candidates = set()
    for raw_val in (pane.get("label", ""), pane.get("agent_name", "")):
        norm = normalize_label(raw_val)
        if norm:
            candidates.add(norm)
            if norm.startswith("or-") and len(norm) > 3:
                candidates.add(norm[3:])
    return bool(candidates & wanted)


def _is_no_tocar(text):
    """True for no-tocar, no tocar, no_tocar, NoTocar (separators ignored)."""
    return "notocar" in re.sub(r"[\s_-]+", "", _fold(text))


def is_protected(pane, excluir):
    """A pane that must never be closed or notified: ja-, no-tocar, or excluded."""
    label = pane.get("label", "")
    title = pane.get("terminal_title", "")
    # A single leading "ja-" is enough: exotic dashes can collapse "ja--" into one.
    if _compact(label).startswith("ja-") or _compact(title).startswith("ja-"):
        return True
    if _is_no_tocar(label) or _is_no_tocar(title):
        return True
    return label_matches(pane, excluir)


def panes_to_close(panes, excluir):
    """Orchestrator panes that may be notified or closed (never protected ones)."""
    orqs, _ = split_panes(panes)
    return [p for p in orqs if not is_protected(p, excluir)]


def final_phrase(fin_dia_exit_code):
    """The final phrase is returned only if fin-dia exited 0."""
    return FINAL_PHRASE if fin_dia_exit_code == 0 else None


def relevo_name(day, node):
    """Relevo file name for one node; every relevo of this script carries its node."""
    if node not in NODE_IDS:
        raise ValueError(f"nodo desconocido: {node!r}")
    return f"relevo-cierre-{day.isoformat()}-{node}.md"


def build_save_message():
    return (
        "Cierre de jornada ordenado por el titular. 1) Guarda obligatoriamente en Engram "
        "(mem_save y mem_session_summary) lo hecho, lo aprendido y lo que queda pendiente "
        "para que no se pierda nada ante un cierre repentino. 2) Revisa obligatoriamente "
        "si hoy descubriste algun aprendizaje transversal (cobros, tiendas, privacidad, "
        "infraestructura o motor): si es asi, registralo en control-erbolamm/aprendizajes/propuestas.json "
        "y comprueba que aparece en la Oficina (:8791); si no hubo ninguno, declara expresamente "
        "'sin aprendizajes transversales hoy'. 3) Deja el repositorio ordenado: commit local "
        "sin push o cambios listados, sin procesos huerfanos. 4) Responde por ApliChat con "
        "hecho, pendiente, proximo paso para manana y estado de propuestas."
    )


def count_proposals_for_day(day, roots=None):
    """Count learning proposals dated on `day` across given project roots (read-only)."""
    if not roots:
        return 0
    prefix = day.isoformat()
    total = 0
    for root in roots:
        pfile = Path(root) / "control-erbolamm" / "aprendizajes" / "propuestas.json"
        if not pfile.is_file():
            continue
        try:
            data = json.loads(pfile.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        items = data if isinstance(data, list) else data.get("propuestas", []) if isinstance(data, dict) else []
        for item in items:
            if isinstance(item, dict) and str(item.get("fecha", "")).startswith(prefix):
                total += 1
    return total


def _cell(value):
    return str(value).replace("|", "/").replace("\n", " ").strip() or PLACEHOLDER


def load_estado(path):
    """Load rows from a --estado JSON file (list of objects); missing fields get a placeholder."""
    if path is None:
        return []
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, list) or not all(isinstance(i, dict) for i in data):
        raise ValueError("--estado debe ser una lista JSON de objetos")
    rows = []
    for item in data:
        rows.append({field: item.get(field) or PLACEHOLDER for field in FIELDS})
    return rows


def render_relevo(day, rows, node=None):
    if not rows:
        rows = [{field: PLACEHOLDER for field in FIELDS}]
    lines = [
        f"# Relevo de cierre {day.isoformat()}",
        "",
        "Cierre de jornada generado por cerrar-dia.py.",
    ]
    if node is not None:
        lines.append(f"Nodo: {NODE_IDS[node]}")
    lines += [
        "",
        TABLE_HEADER,
        "| :--- | :--- | :--- | :--- |",
    ]
    for row in rows:
        cells = " | ".join(_cell(row.get(field, "")) for field in FIELDS)
        lines.append(f"| {cells} |")
    lines += ["", "Ideas y tareas pendientes: ver tarjetas en tareas-erbolamm (por-hacer/ y propuestas/)."]
    return "\n".join(lines) + "\n"


def relevo_is_placeholder(text):
    """True when the markdown table has at least one data row and every cell of every data row equals (sin datos)."""
    lines = [line.strip() for line in text.splitlines() if line.strip().startswith("|")]
    if not lines:
        return False
    table_rows = []
    for line in lines:
        cells = [c.strip() for c in line.strip("|").split("|")]
        marks = [c for c in cells if c]
        if marks and all(set(c) <= set(":- ") for c in marks):
            continue
        table_rows.append(cells)
    if len(table_rows) < 2:
        return False
    data_rows = table_rows[1:]
    return all(all(cell == PLACEHOLDER for cell in row) for row in data_rows)


def normalize_engram_id(raw):
    """Normalize raw engram id by stripping whitespace and optional leading '#'. Returns digits or None."""
    if raw is None:
        return None
    text = str(raw).strip()
    if text.startswith("#"):
        text = text[1:].strip()
    return text if text.isdigit() else None


def _atomic_write(target_path, content):
    """Write text to target_path atomically via a temporary file in the same directory."""
    path = Path(target_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        dir=path.parent, prefix=f".{path.name}.", delete=False, mode="w", encoding="utf-8"
    ) as tmp:
        tmp_name = tmp.name
        tmp.write(content)
        tmp.flush()
        os.fsync(tmp.fileno())
    os.replace(tmp_name, path)


DRIVE_RELEVOS_DIR = Path(os.environ.get(
    "ERBOLAMM_DRIVE_RELEVOS_DIR",
    Path.home() / "Library" / "CloudStorage" / "GoogleDrive-owner@example.com"
    / "Mi unidad" / "Trabajo javi" / "contexto-oficina" / "03-estado-diario",
))


def _memoria_real():
    """Carpeta real de relevos del repositorio.

    No usa la variable MEMORIA: esa se parchea con carpetas temporales en las
    pruebas, y hacia la carpeta destino por defecto (la Drive real) solo puede
    salir un relevo que vive de verdad en memoria/ del repositorio.
    """
    return (REPO_ROOT / "memoria").resolve()


def copiar_relevo_a_drive(relevo_path, destino_dir=None):
    """Copy one relevo file to the local Drive mirror. Local only, never raises, never creates the Drive root."""
    src = Path(relevo_path)
    dest_dir = Path(DRIVE_RELEVOS_DIR if destino_dir is None else destino_dir)
    if not (src.name.startswith("relevo-cierre-") and src.suffix == ".md"):
        return f"Drive: {src.name} no es un relevo de cierre, no se copia."
    if destino_dir is None and src.parent.resolve() != _memoria_real():
        # Con la memoria simulada (pruebas) el relevo no sale hacia la Drive.
        return f"Drive: {src.name} no vive en la carpeta memoria del repositorio; copia omitida."
    if not dest_dir.is_dir():
        return f"Drive: carpeta no montado o inexistente ({dest_dir.name}); copia omitida."
    dest = dest_dir / src.name
    try:
        content = src.read_text(encoding="utf-8")
        if dest.exists():
            if dest.read_text(encoding="utf-8") == content:
                return f"Drive: {src.name} ya estaba igual."
            _atomic_write(dest, content)
            return f"Drive: {src.name} actualizado."
        _atomic_write(dest, content)
        return f"Drive: {src.name} copiado."
    except (OSError, UnicodeDecodeError) as error:
        return f"Drive: fallo al copiar {src.name} ({error}); el cierre continua."


def actualizar_bitacora_oficina(relevo_path, target_day, node_id, oficina_url=None):
    """Trigger /api/bitacora/actualizar-cierre on the local Office (:8791). Fail-open, never prints tokens."""
    src = Path(relevo_path)
    env_url = os.environ.get("ERBOLAMM_BITACORA_URL")
    if oficina_url is None:
        if env_url is not None:
            base = env_url.strip().rstrip("/")
            if not base or base.lower() in ("0", "off", "false", "none"):
                return "Bitacora: omitida por configuracion."
        elif src.parent.resolve() != _memoria_real():
            return "Bitacora: memoria simulada; actualizacion omitida."
        else:
            base = DEFAULT_OFICINA_URL
    else:
        base = str(oficina_url).strip().rstrip("/")
    try:
        host = urllib.parse.urlparse(base).hostname or ""
        if host in ("127.0.0.1", "localhost", "::1"):
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            open_url = opener.open
        else:
            open_url = urllib.request.urlopen
        with open_url(f"{base}/api/tasks", timeout=4) as resp:
            tasks_data = json.loads(resp.read().decode("utf-8"))
        token = (tasks_data.get("office") or {}).get("actionToken")
        if not token or not isinstance(token, str):
            return "Bitacora: omitida (sin token de accion en Oficina)."
        payload = json.dumps({
            "nota": f"Cierre de jornada {target_day.isoformat()} ({node_id})",
        }).encode("utf-8")
        req = urllib.request.Request(
            f"{base}/api/bitacora/actualizar-cierre",
            data=payload,
            method="POST",
            headers={
                "Origin": base,
                "X-ErBolamm-Action": token,
                "Content-Type": "application/json",
            },
        )
        with open_url(req, timeout=20) as resp:
            result = json.loads(resp.read().decode("utf-8"))
        if result.get("ok"):
            commits = result.get("commits_medidos", "?")
            updated = result.get("ultima_actualizacion", "hoy")
            return f"Bitacora: actualizada ({commits} commits medidos, {updated})."
        return f"Bitacora: aviso ({result.get('error', 'respuesta sin ok')}); el cierre continua."
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as error:
        return f"Bitacora: Oficina no disponible ({error}); el cierre continua."


def leer_marca_cierre(path):
    """Read dia-cerrado.json without raising. Returns dict or None."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def _escribir_marca_cierre(path, fecha, nodo_sufijo, engram_id, relevo_name_str, relevo_path, modo):
    relevo_bytes = Path(relevo_path).read_bytes()
    relevo_sha256 = hashlib.sha256(relevo_bytes).hexdigest()
    now_iso = datetime.now(timezone.utc).isoformat()
    payload = {
        "version": 1,
        "fecha": fecha.isoformat(),
        "nodo": NODE_IDS[nodo_sufijo],
        "engram_id": str(engram_id),
        "relevo": relevo_name_str,
        "relevo_sha256": relevo_sha256,
        "modo": modo,
        "escrito_en": now_iso,
    }
    _atomic_write(path, json.dumps(payload, indent=2, ensure_ascii=False) + "\n")


# ------------------------------------------------------------------ subprocess

def run_cmd(args):
    """Run a command; return (exit_code, stdout). Tolerates a missing binary."""
    try:
        done = subprocess.run(args, capture_output=True, text=True, timeout=120)
    except (FileNotFoundError, subprocess.TimeoutExpired) as exc:
        return 127, f"{type(exc).__name__}"
    return done.returncode, done.stdout


def list_panes():
    code, out = run_cmd(["herdr", "pane", "list"])
    if code != 0:
        return []
    acode, aout = run_cmd(["herdr", "agent", "list"])
    return parse_panes(out, aout if acode == 0 else None)


# ------------------------------------------------------------------------ main

def _name(pane):
    return pane["label"] or pane["pane_id"]


def resolve_confirmations(panes, closable, excluir, confirmed):
    """Map --confirmados values to panes.

    A value equal to an exact pane_id selects that pane. Otherwise it is matched as a
    normalized label; a label matching more than one pane is ambiguous and selects none.
    Returns (selected_ids, ambiguous, warnings); ambiguous is a list of (value, panes).
    """
    closable_ids = {p["pane_id"] for p in closable}
    by_id = {p["pane_id"]: p for p in panes}
    selected, ambiguous, warnings = set(), [], []
    for value in confirmed or []:
        if value in by_id:
            matches = [by_id[value]]
        else:
            matches = [p for p in panes if label_matches(p, [value])]
        if not matches:
            warnings.append(f"Aviso: --confirmados '{value}' no coincide con ningun panel.")
        elif len(matches) > 1:
            ambiguous.append((value, matches))
        elif matches[0]["pane_id"] not in closable_ids:
            reason = "protegido" if is_protected(matches[0], excluir) else "no es un orquestador"
            warnings.append(f"Aviso: --confirmados '{value}' apunta a un panel {reason}; se ignora.")
        else:
            selected.add(matches[0]["pane_id"])
    return selected, ambiguous, warnings


def close_gated(closable, selected, fin_dia_code):
    """Close panes only after fin-dia exit 0 and per-pane confirmation.

    Returns True if everything requested was done, False if something was skipped or failed.
    """
    if fin_dia_code != 0:
        print("No se cierra ningun panel: erbolamm fin-dia no se ejecuto o fallo.")
        return False
    ok = True
    for p in closable:
        if p["pane_id"] not in selected:
            print(f"Panel {_name(p)}: omitido, sin confirmacion (--confirmados).")
            ok = False
            continue
        code, _ = run_cmd(["herdr", "pane", "close", p["pane_id"]])
        print(f"Panel {_name(p)}: {'cerrado' if code == 0 else 'fallo al cerrar'}")
        ok = ok and code == 0
    return ok


def ejecutar_guardia(dry_run=False):
    """Invoca guardia.py para el evento cierre."""
    script = Path(__file__).resolve().parent / "guardia.py"
    cmd = [sys.executable, str(script), "--evento", "cierre"]
    if dry_run:
        cmd.append("--dry-run")
    try:
        proc = subprocess.run(cmd, check=False)
        return proc.returncode
    except Exception:
        return 1


def main(argv=None):
    parser = argparse.ArgumentParser(description="Cierre determinista del dia (Asistente ApliArte).")
    parser.add_argument("--dry-run", action="store_true", help="Solo muestra el plan (por defecto).")
    parser.add_argument("--ejecutar", action="store_true", help="Ejecuta el plan de verdad.")
    parser.add_argument("--con-guardia", action="store_true", help="Invoca la guardia del ciclo de vida para el evento cierre.")
    parser.add_argument("--avisar", action="store_true", help="Con --ejecutar: solo envia el aviso de guardado y sale.")
    parser.add_argument("--cerrar-paneles", action="store_true", help="Cierra paneles tras orden expresa del titular.")
    parser.add_argument("--confirmados", action="append", default=[], metavar="ETIQUETA", help="Orquestador que confirmo haber guardado (repetible).")
    parser.add_argument("--excluir", action="append", default=[], metavar="ETIQUETA", help="Panel que no se toca.")
    parser.add_argument("--forzar", action="store_true", help="Sobrescribe el relevo del dia si ya existe.")
    parser.add_argument("--nodo", choices=["mac", "windows", "linux", "vps"], help="Afirma el nodo calculado; si no coincide, no hace nada (no lo sustituye).")
    parser.add_argument("--estado", help="JSON con filas: proyecto, estado, pendiente, siguiente.")
    parser.add_argument("--engram-id", help="Id de Engram devuelto por mem_session_summary.")
    parser.add_argument("--siguiente", help="Primer paso de manana para erbolamm fin-dia.")
    parser.add_argument("--fecha", help="Fecha AAAA-MM-DD para cierre documental de un dia pasado.")
    parser.add_argument("--marca-cierre", default=str(CIERRE_MARKER), help=argparse.SUPPRESS)
    parser.add_argument("--reposo", action="store_true", help="Pone el Mac en reposo profundo tras un cierre exitoso (detiene caffeinate y ejecuta pmset sleepnow).")
    args = parser.parse_args(argv)
    if args.avisar and not args.ejecutar:
        parser.error("--avisar requiere --ejecutar")

    fecha_cierre = None
    if args.fecha:
        try:
            fecha_cierre = date.fromisoformat(args.fecha)
        except ValueError:
            print(f"--fecha invalida: '{args.fecha}' debe ser una fecha valida en formato AAAA-MM-DD.")
            return 2
        if fecha_cierre >= date.today():
            print(f"--fecha debe ser estrictamente anterior a hoy ({date.today().isoformat()}).")
            return 2
        if args.cerrar_paneles or args.reposo or args.avisar:
            print("--fecha no es compatible con --cerrar-paneles, --reposo ni --avisar.")
            return 2

    try:
        rows = load_estado(args.estado)
    except (OSError, ValueError, TypeError, AttributeError) as exc:
        print(f"--estado invalido, no se hace nada: {exc}")
        return 2

    # Identidad antes de tocar nada (ni herdr): un conflicto no hace ninguna accion.
    nodo_sufijo, error = resolve_node(args.nodo)
    if error is not None:
        print(error)
        return 2

    target_day = fecha_cierre if fecha_cierre else date.today()
    marca_existente = leer_marca_cierre(args.marca_cierre)
    later_date_error = None
    if marca_existente and isinstance(marca_existente, dict) and marca_existente.get("nodo") == NODE_IDS[nodo_sufijo]:
        try:
            m_fecha = date.fromisoformat(marca_existente["fecha"])
            if m_fecha > target_day:
                later_date_error = f"Ya hay un cierre posterior ({m_fecha.isoformat()}); no se sobrescribe."
        except (ValueError, KeyError):
            pass

    validation_problems = []
    if later_date_error:
        validation_problems.append(later_date_error)
    if args.estado is None:
        validation_problems.append("falta el parametro obligatorio --estado")
    elif not rows:
        validation_problems.append("--estado debe contener una lista no vacia")
    else:
        for idx, row in enumerate(rows, 1):
            bad_fields = [f for f in FIELDS if not row.get(f) or str(row.get(f)).strip() in ("", PLACEHOLDER)]
            if bad_fields:
                nom = row.get("proyecto") or f"fila {idx}"
                validation_problems.append(f"fila {idx} ({nom}) tiene campos vacios o sin datos: {', '.join(bad_fields)}")

    norm_engram = normalize_engram_id(args.engram_id)
    if not args.engram_id:
        validation_problems.append("falta el parametro obligatorio --engram-id")
    elif norm_engram is None:
        validation_problems.append(f"--engram-id invalido ('{args.engram_id}'): debe contener solo digitos")

    if not args.fecha:
        if not args.siguiente or not str(args.siguiente).strip():
            validation_problems.append("falta el parametro obligatorio --siguiente")

    dry = args.dry_run or not args.ejecutar
    if args.con_guardia:
        ejecutar_guardia(dry_run=dry)
    panes = list_panes()
    orqs, others = split_panes(panes)
    closable = panes_to_close(panes, args.excluir)
    protected = [p for p in orqs if is_protected(p, args.excluir)]
    relevo = relevo_name(target_day, nodo_sufijo)
    can_fin_dia = bool(norm_engram and args.siguiente and not args.fecha)
    selected, ambiguous, warnings = resolve_confirmations(panes, closable, args.excluir, args.confirmados)

    print("Modo: " + ("DRY-RUN (no se ejecuta nada)" if dry else "EJECUCION"))
    print(f"Orquestadores (or-*): {len(orqs)}; otros paneles: {len(others)}")
    print("Plan:")
    print(
        "0. Recordatorio Engram y propuestas: antes de cerrar sesion, el Asistente y cada orquestador "
        "activo deben guardar en Engram (mem_save y mem_session_summary) todo lo hecho, "
        "lo aprendido y lo que queda pendiente, y revisar control-erbolamm/aprendizajes/propuestas.json "
        "para emitir cualquier aprendizaje transversal (cobros, tiendas, privacidad o motor)."
    )
    pane_roots = [p.get("cwd") for p in closable if p.get("cwd")]
    proposals_today = count_proposals_for_day(target_day, pane_roots)
    if pane_roots:
        if proposals_today == 0:
            print(
                f"   Aviso aprendizajes ({target_day.isoformat()}): 0 propuestas emitidas hoy en paneles "
                "cerrables; confirma con cada orquestador si hubo aprendizajes transversales antes de cerrar."
            )
        else:
            print(f"   Aprendizajes ({target_day.isoformat()}): {proposals_today} propuesta(s) emitida(s) hoy.")
    print("1. Fase --ejecutar --avisar: pedir a cada orquestador no protegido que guarde su progreso (sin push).")
    for p in protected:
        print(f"   Protegido, sin aviso ni cierre: {_name(p)}")
    print(f"2. Fase --ejecutar: escribir memoria/{relevo} (si ya existe se conserva salvo --forzar).")
    if args.fecha:
        print("3. Cierre documental: erbolamm fin-dia no se ejecuta.")
    elif can_fin_dia:
        print("3. Ejecutar erbolamm fin-dia con el id de Engram indicado.")
    else:
        print("3. erbolamm fin-dia omitido: faltan --engram-id y --siguiente.")
    if args.cerrar_paneles:
        names = ", ".join(_name(p) for p in closable if p["pane_id"] in selected) or "ninguno"
        print(f"4. Cerrar paneles (solo con fin-dia en 0 y listados en --confirmados): {names}.")
    else:
        print("4. Paneles: no se cierran (falta --cerrar-paneles).")
    if args.reposo:
        print("5. Poner el nodo Mac en reposo profundo (killall caffeinate y pmset sleepnow tras cierre exitoso).")

    for text in warnings:
        print(text)
    for value, matches in ambiguous:
        ids = ", ".join(f"{p['pane_id']} ({_name(p)})" for p in matches)
        print(f"Ambiguo: --confirmados '{value}' coincide con varios paneles: {ids}. "
              "No se cierra ninguno; confirma por pane_id exacto.")

    if dry:
        for prob in validation_problems:
            print(f"Aviso: --ejecutar fallaria: {prob}")
        return 0

    if args.avisar:
        for p in closable:
            code, _ = run_cmd(["herdr", "pane", "run", p["pane_id"], build_save_message()])
            print(f"Aviso de guardado a {_name(p)}: {'enviado' if code == 0 else 'fallo'}")
        print("Espera la respuesta de cada orquestador; luego repite sin --avisar.")
        return 0

    if validation_problems:
        for prob in validation_problems:
            print(f"Error de validacion: {prob}")
        return 2

    args.engram_id = norm_engram

    MEMORIA.mkdir(exist_ok=True)
    target = MEMORIA / relevo
    relevo_is_placeholder_existing = False
    if target.exists():
        target_text = target.read_text(encoding="utf-8")
        if relevo_is_placeholder(target_text):
            relevo_is_placeholder_existing = True
        elif not args.forzar:
            print(f"Relevo ya existe, se conserva: {relevo} (usa --forzar para sobrescribir)")
            print("ATENCION: el --estado nuevo se ha DESCARTADO; el relevo existente puede estar desactualizado. "
                  "Repite con --forzar si el nuevo estado es el correcto.")
            return 1

    def _persist_relevo_and_side_effects():
        _atomic_write(target, render_relevo(target_day, rows, node=nodo_sufijo))
        if relevo_is_placeholder_existing:
            print(f"Relevo de relleno sustituido: {relevo}")
        else:
            print(f"Relevo escrito: {relevo}")
        print(copiar_relevo_a_drive(target))
        print(actualizar_bitacora_oficina(target, target_day, NODE_IDS[nodo_sufijo]))

    if args.fecha:
        _persist_relevo_and_side_effects()
        print("Cierre documental: erbolamm fin-dia no se ejecuta y la Oficina sigue encendida.")
        _escribir_marca_cierre(args.marca_cierre, target_day, nodo_sufijo, args.engram_id, relevo, target, "documental")
        print(f"Dia {target_day.isoformat()} cerrado de forma documental.")
        return 0

    exit_code = None
    if can_fin_dia:
        exit_code, _ = run_cmd(["erbolamm", "fin-dia", "--engram", args.engram_id, "--siguiente", args.siguiente])
        print(f"erbolamm fin-dia termino con codigo {exit_code}")

    if final_phrase(exit_code) is None:
        print("El dia NO esta cerrado: falta un fin-dia correcto. Relevo no escrito para evitar desfase con dia-cerrado.json.")
        return 1

    _persist_relevo_and_side_effects()
    _escribir_marca_cierre(args.marca_cierre, target_day, nodo_sufijo, args.engram_id, relevo, target, "fin-dia")

    closing_ok = True
    if args.cerrar_paneles:
        closing_ok = close_gated(closable, selected, exit_code)

    if closing_ok:
        print(FINAL_PHRASE)
        if args.reposo:
            run_cmd(["killall", "caffeinate"])
            sleep_rc, _ = run_cmd(["pmset", "sleepnow"])
            if sleep_rc != 0:
                print(f"Error: pmset sleepnow fallo con codigo {sleep_rc}.")
                return 1
            print("Mac puesto en reposo (despertar matinal a las 05:00).")
        return 0
    print("fin-dia correcto, pero quedan paneles abiertos o sin confirmar, o el relevo esta "
          "desactualizado; no se da el dia por cerrado.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
