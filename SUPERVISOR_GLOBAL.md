# Supervisor Global Opcional — Incrustado en Asistente ApliArte

Este repositorio incluye de serie un **Supervisor Global opcional** en modo de **estricto solo lectura** para auditar la salud transversal de tu nodo o cruzar una revisión ciega entre uno o dos motores independientes cuando la envergadura de un cambio lo justifique.

- **¿Es obligatorio usarlo?**: No. Para el trabajo diario ligero no necesitas abrir ningún supervisor.
- **Modo sin gastar cuota (Escalón 1)**:
  ```bash
  python3 herramientas/auditar_repositorio.py --ruta /ruta/a/proyecto --estricto-publico
  ```
- **Modo con consola de inteligencia artificial en solo lectura**:
  ```bash
  python3 herramientas/arrancar_supervisor.py --motor claude --proyecto /ruta/a/proyecto --dry-run
  python3 herramientas/arrancar_supervisor.py --motor codex --proyecto /ruta/a/proyecto --dry-run
  ```
- **Regla de operación**: Una vez invocado el espacio unificado `Supervisores` durante la jornada, mantenlo abierto en reposo para reutilizar su contexto sin coste de rearranque.
