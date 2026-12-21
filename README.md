# Asistente ApliArte (Edición Libre — Sala Limpia)

Asistente local de máquina (macOS, Windows y Linux) que gobierna únicamente su propio ordenador, detecta las terminales de inteligencia artificial instaladas (gratuitas o de pago), inventaría los proyectos locales y realiza una entrevista inicial limpia para acoplarse a los módulos que conectes sobre **Motor ApliArte**.

> Escaparate y descargas: **[Oficina ApliArte](https://oficina.apliarte.com/)**

## Regla de oro: código esencial público + `.gitignore` respaldado en tu Google Drive

El repositorio contiene únicamente el **núcleo esencial libre de datos personales**, de modo que puedes actualizarlo desde la nube (`git pull --ff-only`) en todos tus ordenadores (Mac, Windows y Linux). Todo tu estado propio (`memoria/`, `control-erbolamm/`, ajustes locales) vive en `.gitignore` y debe respaldarse en tu propio Google Drive privado (excluyendo cachés de compilación y secretos `.env` crudos):

```bash
# Respaldar tu estado local en .gitignore hacia tu Google Drive privado
python3 herramientas/respaldar_gitignore_drive.py --destino /ruta/a/tu/GoogleDrive --dry-run
python3 herramientas/respaldar_gitignore_drive.py --instalar-hook
```

## Inicio rápido

```bash
# 1. Entrevista inicial en modo cliente (autoadaptable a tu equipo y terminal elegida)
python3 herramientas/bienvenida_asistente.py preguntas --modo cliente

# 2. Inventario local de terminales instaladas y repositorios de este ordenador (cero tokens)
python3 herramientas/inventario-terminales.py --repos ~/trabajo/proyectos

# 3. Supervisor Global opcional incrustado (estricto solo lectura, cero tokens en Escalón 1)
python3 herramientas/auditar_repositorio.py --ruta . --estricto-publico
python3 herramientas/arrancar_supervisor.py --motor codex --proyecto . --dry-run

# 4. Ejecutar toda la batería de pruebas unitarias
python3 -m unittest discover -s tests -p 'test_*.py'
```

Consulta `AGENTS.md`, `SUPERVISOR_GLOBAL.md` y la página de presentación en `docs/index.html` para adaptar el protocolo a tu propio espacio de trabajo.
