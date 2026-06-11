#!/usr/bin/env python3
"""Interfaz de línea de comandos del agente personal de correo y calendario.

Ejemplos:
    python cli.py test                 # probar conexión a cada cuenta
    python cli.py check                # triajar y mostrar resumen (sin borradores)
    python cli.py run                  # triajar + borradores + agenda + digest
    python cli.py run --auto-handle    # solo borrar lo resoluble sin intervención
    python cli.py brief --days 3       # solo la agenda de los próximos 3 días
    python cli.py learn personal -f respuesta.txt   # enseñarle cómo respondés
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from agent.config import load_config
from agent.digest import build_digest
from agent.llm import Drafter
from agent.pipeline import calendar_brief, make_drafts, triage_inbox
from agent.store import Store


def _load(args):
    cfg = load_config(args.config_dir)
    store = Store(args.db)
    drafter = Drafter(cfg.profile, cfg.rules)
    return cfg, store, drafter


def cmd_test(args) -> int:
    from agent.connectors.imap_smtp import EmailConnector

    cfg = load_config(args.config_dir)
    print(f"Probando {len(cfg.accounts)} cuenta(s)...\n")
    ok = True
    for acc in cfg.accounts:
        try:
            with EmailConnector(acc) as conn:
                msgs = conn.fetch_unread(limit=1)
            print(f"  ✓ {acc.label}: conecta. (no leídos detectados: {'sí' if msgs else 'no en la última'})")
        except Exception as exc:
            ok = False
            print(f"  ✗ {acc.label}: {exc}")
        if acc.calendar_ics_url:
            print(f"      📅 calendario configurado")
    return 0 if ok else 1


def cmd_check(args) -> int:
    cfg, store, drafter = _load(args)
    print("Triajando correos nuevos...")
    triaged = triage_inbox(cfg, store, drafter, include_seen=args.all)
    events = calendar_brief(cfg, drafter, days=args.days, with_prep=False) if args.calendar else []
    digest = build_digest(cfg, triaged, events, drafts_made=0)
    _output(digest, args.out)
    store.close()
    return 0


def cmd_run(args) -> int:
    cfg, store, drafter = _load(args)
    print("Triajando correos nuevos...")
    triaged = triage_inbox(cfg, store, drafter, include_seen=args.all)
    print("Preparando borradores...")
    drafts = make_drafts(cfg, store, drafter, triaged, auto_handle_only=args.auto_handle)
    print("Revisando la agenda...")
    events = calendar_brief(cfg, drafter, days=args.days, with_prep=True)
    digest = build_digest(cfg, triaged, events, drafts_made=len(drafts))
    _output(digest, args.out)
    print(f"\n✓ Listo. {len(drafts)} borrador(es) guardado(s) en tus carpetas de borradores.")
    store.close()
    return 0


def cmd_brief(args) -> int:
    cfg, store, drafter = _load(args)
    print(f"Buscando eventos de los próximos {args.days} día(s)...\n")
    events = calendar_brief(cfg, drafter, days=args.days, with_prep=not args.no_prep)
    tz = ZoneInfo(cfg.profile.timezone)
    if not events:
        print("Sin eventos (o no hay calendarios configurados).")
    for ev, prep in events:
        when = ev.start.astimezone(tz).strftime("%a %d/%m %H:%M")
        print(f"📅 {when} — {ev.summary} [{ev.account}]")
        if prep:
            print("   " + prep.replace("\n", "\n   "))
        print()
    store.close()
    return 0


def cmd_learn(args) -> int:
    cfg, store, _ = _load(args)
    cfg.account(args.account)  # valida que exista
    if args.file:
        final = Path(args.file).read_text(encoding="utf-8")
    else:
        print("Pegá la respuesta tal como vos la mandarías. Terminá con Ctrl-D:\n")
        final = sys.stdin.read()
    final = final.strip()
    if not final:
        print("No ingresaste texto; no guardé nada.")
        return 1
    store.add_feedback_example(
        account=args.account,
        final=final,
        category=args.category or "",
        incoming=args.incoming or "",
    )
    print(f"✓ Guardado como ejemplo de cómo respondés en '{args.account}'.")
    print("  El agente lo usará para que los próximos borradores suenen más como vos.")
    store.close()
    return 0


def _output(text: str, out: str | None) -> None:
    if out:
        Path(out).write_text(text, encoding="utf-8")
        print(f"\n✓ Resumen guardado en {out}")
    else:
        print("\n" + text)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Agente personal de correo y calendario")
    p.add_argument("--config-dir", default="config", help="carpeta de configuración")
    p.add_argument("--db", default="agent_state.db", help="archivo de estado SQLite")
    sub = p.add_subparsers(dest="command", required=True)

    t = sub.add_parser("test", help="probar la conexión a cada cuenta")
    t.set_defaults(func=cmd_test)

    c = sub.add_parser("check", help="triajar y mostrar resumen, sin generar borradores")
    c.add_argument("--all", action="store_true", help="incluir correos ya procesados antes")
    c.add_argument("--calendar", action="store_true", help="incluir agenda en el resumen")
    c.add_argument("--days", type=int, default=2)
    c.add_argument("--out", help="guardar el resumen en un archivo .md")
    c.set_defaults(func=cmd_check)

    r = sub.add_parser("run", help="triaje + borradores + agenda + resumen completo")
    r.add_argument("--all", action="store_true", help="incluir correos ya procesados antes")
    r.add_argument("--auto-handle", action="store_true",
                   help="solo redactar lo resoluble sin demasiada intervención")
    r.add_argument("--days", type=int, default=2)
    r.add_argument("--out", help="guardar el resumen en un archivo .md")
    r.set_defaults(func=cmd_run)

    b = sub.add_parser("brief", help="solo la agenda con sugerencias de preparación")
    b.add_argument("--days", type=int, default=2)
    b.add_argument("--no-prep", action="store_true", help="sin sugerencias de preparación")
    b.set_defaults(func=cmd_brief)

    l = sub.add_parser("learn", help="enseñarle cómo respondés (ejemplo para few-shot)")
    l.add_argument("account", help="nombre de la cuenta (ej. personal)")
    l.add_argument("-f", "--file", help="archivo con la respuesta de ejemplo")
    l.add_argument("--category", help="categoría opcional (ej. confirmacion_reunion)")
    l.add_argument("--incoming", help="resumen opcional del correo que llegó")
    l.set_defaults(func=cmd_learn)

    return p


def main() -> int:
    args = build_parser().parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
