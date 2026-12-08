"""/resumen en el grupo de Dirección: contesta con el estado del día (el mismo mensaje que el resumen semanal, con los
datos de hoy).

cdf_jobs lo lanza cada 5 minutos (infra/jobs/tarea.sh comandos): lee los mensajes nuevos del bot (getUpdates) y, si
alguno es /resumen (o /resumen@nombre_del_bot) escrito en el chat de Dirección (TELEGRAM_CHAT_DIRECCION), contesta
una vez en ese chat. En cualquier otro chat no contesta. Tampoco a un /resumen de hace más de
telegram.comando_resumen.antiguedad_maxima_minutos (cdf_jobs parado, por ejemplo). Se activa y desactiva en
config/direccion.yaml (telegram.comando_resumen.activo); desactivado, ni consulta Telegram.

De cada mensaje leído solo se guarda su número, si era /resumen y si venía del chat de Dirección
(telegram_actualizacion), para no leerlo dos veces: ni textos, ni chats, ni personas. La respuesta queda en
alertas_salida (que = 'comando').

Si el bot tuviera un webhook, Telegram rechaza getUpdates: queda en el registro.

Uso:  python -m alertas.comando_resumen   (sin salida si no hay nada que contestar)
"""

from __future__ import annotations

import functools
import logging
import os
import re
import sys
from collections.abc import Mapping
from datetime import date, datetime, timezone

from alertas import envio
from alertas import mensajes_direccion as md
from analitica import direccion as ad
from ingesta import telegram

LOG = logging.getLogger("alertas.comando_resumen")
COMANDO = re.compile(r"^/resumen(@[A-Za-z0-9_]+)?(\s|$)", re.IGNORECASE)


def atender(pg, hoy: date, entorno: Mapping[str, str] | None = None, leer=None, enviar_fn=None,
            ahora: datetime | None = None, cfg: ad.Config | None = None) -> str:
    """Lee los mensajes nuevos y contesta a /resumen en el chat de Dirección. Devuelve qué ha pasado ("" si nada)."""
    entorno = os.environ if entorno is None else entorno
    cfg = cfg or ad.config()
    opciones = cfg.telegram["comando_resumen"]
    if not opciones["activo"]:
        return ""
    chat = (entorno.get("TELEGRAM_CHAT_DIRECCION") or "").strip()
    if not chat:
        return ""
    leer = leer or telegram.actualizaciones
    ahora = ahora or datetime.now(timezone.utc)
    ultimo = pg.execute("SELECT max(update_id) FROM telegram_actualizacion").fetchone()[0]
    pedido = False
    for u in leer(offset=None if ultimo is None else ultimo + 1):
        uid = u.get("update_id")
        if not isinstance(uid, int):
            continue
        msg = u.get("message") or {}
        es = bool(COMANDO.match(str(msg.get("text") or "")))
        en_dir = str((msg.get("chat") or {}).get("id")) == chat
        reciente = (isinstance(msg.get("date"), int) and
                    (ahora.timestamp() - msg["date"]) <= float(opciones["antiguedad_maxima_minutos"]) * 60)
        pg.execute("INSERT INTO telegram_actualizacion (update_id, comando, en_chat_direccion) VALUES (%s, %s, %s) "
                   "ON CONFLICT DO NOTHING", (uid, "resumen" if es else None, en_dir))
        pedido |= es and en_dir and reciente
    if not pedido:
        return ""
    f = md.foto(pg, entorno)
    texto = md.situacion(f) if f else md.t("sin_datos")
    estado, intentos, error = envio._intentar(enviar_fn or functools.partial(telegram.enviar, formato="HTML"),
                                              texto, chat)
    envio._registrar(pg, hoy, "comando", "direccion", "direccion", texto, estado, intentos=intentos, error=error)
    return f"/resumen contestado: {estado}" + (f" ({error})" if error else "")


def main(argv=None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    from ingesta.db import conectar
    from panel.formato import hoy as hoy_madrid
    try:
        with conectar(autocommit=True, connect_timeout=10) as pg:
            resultado = atender(pg, hoy_madrid())
    except Exception as exc:          # sin traza: podría llevar la URL con el token
        LOG.error("/resumen: %s", telegram.limpiar(f"{type(exc).__name__}: {exc}")[:300])
        return 1
    if resultado:
        LOG.info(resultado)
    return 0


if __name__ == "__main__":
    sys.exit(main())
