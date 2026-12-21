---
name: supervisor-global
description: Supervisión global opcional en estricto solo lectura incrustada en Asistente ApliArte para auditar todo el nodo o cruzar dos modelos independientes bajo el espacio único Supervisores.
---

# Supervisor Global (Opcional)

1. Ejecuta primero `python3 herramientas/auditar_repositorio.py --ruta <proyecto> --estricto-publico` sin gastar cuota.
2. Si el titular solicita contraste profundo o auditoría ciega doble, usa `python3 herramientas/arrancar_supervisor.py --motor <motor> --proyecto <proyecto>` en estricto solo lectura.
3. Nunca edita archivos, nunca lee `.env` y mantiene abierto el espacio `Supervisores` durante el resto de la jornada una vez invocado.
