# Agente personal de correo y calendario

Un asistente que revisa **varias cuentas de correo y calendarios a la vez**, te
dice qué es importante, te prepara **borradores de respuesta** listos para
revisar, y te arma un resumen de la agenda con cómo prepararte para cada evento.

Está pensado para el flujo que pediste:

- **Muchas cuentas separadas** (personal, Thetasoft, Hoggax, Meridiano, proyectos…),
  cada una conectada por su cuenta vía IMAP/SMTP (sirve Gmail/Workspace, Outlook,
  y casi cualquier proveedor).
- **Todos los calendarios** en un solo resumen.
- **Borradores primero**: por defecto **no envía nada**. Deja todo como borrador
  en tu carpeta de borradores para que vos revises y mandes con un clic.
- **Aprende de vos**: cada vez que le "enseñás" cómo respondés (comando `learn`),
  usa esos ejemplos para que los próximos borradores suenen más como vos. Cuando
  estés tranquilo, podés ir subiendo el nivel de autonomía.

Construido con **Claude (Opus 4.8)** vía el SDK oficial de Anthropic.

---

## Cómo funciona (de un vistazo)

```
Cuentas (IMAP) ─┐
Calendarios ────┤→  Triaje con Claude  →  Borradores (Claude)  →  Resumen (digest)
                │       (prioriza,           (suena como vos,         en Markdown
                │        clasifica)           a tu carpeta de
                │                              borradores)
   Estado local (SQLite): qué ya viste + ejemplos de tu estilo
```

| Paso | Qué hace |
|------|----------|
| **Triaje** | Lee los no leídos de cada cuenta y los clasifica: importancia, si esperan respuesta, si se pueden resolver solos, resumen y acción sugerida. |
| **Borradores** | Para lo que requiere respuesta, redacta un borrador con tu voz y lo guarda en la carpeta de borradores de esa cuenta. |
| **Agenda** | Junta los eventos de los próximos días y sugiere cómo prepararte. |
| **Digest** | Arma un resumen en Markdown con todo lo anterior. |
| **Aprendizaje** | Guardás ejemplos de cómo respondés vos; se usan como few-shot. |

---

## Instalación

```bash
cd personal-agent
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
```

## Configuración (una sola vez)

1. **Variables de entorno**: copiá `.env.example` a `.env` y completá tu
   `ANTHROPIC_API_KEY` y las contraseñas de cada cuenta.

   > Para Gmail/Workspace usá una **Contraseña de aplicación**
   > (https://myaccount.google.com/apppasswords), no tu contraseña normal.
   > Necesitás IMAP habilitado en la cuenta.

2. **Cuentas**: copiá `config/accounts.example.yaml` a `config/accounts.yaml` y
   listá tus cuentas. Repetí el bloque por cada una (personal, Thetasoft, Hoggax,
   Meridiano, proyectos…). Las contraseñas se referencian por el nombre de la
   variable de entorno (`password_env`), nunca se escriben en el YAML.

3. **Reglas**: copiá `config/rules.example.yaml` a `config/rules.yaml`. Acá ponés
   tus remitentes VIP, palabras clave de urgencia y qué silenciar.

4. **Perfil**: copiá `config/profile.example.yaml` a `config/profile.yaml`.
   Esto es lo que más afina los borradores: tu voz, tus firmas por cuenta, tu
   zona horaria y horario.

> `.env` y los `config/*.yaml` reales están en `.gitignore`: no se suben.

## Uso

```bash
# 1) Verificar que cada cuenta conecta bien
python cli.py test

# 2) Ver qué hay de nuevo (triaje + resumen, SIN generar borradores)
python cli.py check --calendar

# 3) Pasada completa: triaje + borradores + agenda + resumen
python cli.py run

# Guardar el resumen en un archivo
python cli.py run --out resumen.md

# Solo redactar lo que se puede resolver sin demasiada intervención
python cli.py run --auto-handle

# Solo la agenda de los próximos 3 días, con preparación
python cli.py brief --days 3
```

### Enseñarle tu estilo

Cuando edites o escribas una respuesta como a vos te gusta, registrala:

```bash
# desde un archivo
python cli.py learn thetasoft -f mi_respuesta.txt --category confirmacion_reunion

# o pegándola por teclado (terminás con Ctrl-D)
python cli.py learn personal
```

Esos ejemplos se guardan localmente y se inyectan como few-shot en los próximos
borradores de esa cuenta. Cuantos más le des, más se parece a vos.

---

## Subir el nivel de autonomía (cuando estés listo)

Hoy el agente **solo deja borradores**. El camino para darle más autonomía sin
sustos:

1. **Etapa 1 (actual)** — solo borradores. Revisás y mandás vos.
2. **Etapa 2** — `run --auto-handle`: redacta solo lo de bajo riesgo (confirmar
   reuniones, acuses de recibo). Seguís revisando.
3. **Etapa 3** — auto-envío de categorías muy seguras. El conector ya tiene un
   método `send()` listo (vía SMTP); cuando quieras activarlo, se engancha en
   `make_drafts` detrás de una whitelist de categorías y una confirmación.

La idea es ir moviendo categorías de "borrador" a "enviar solo" a medida que veas
que responde como vos lo harías.

---

## Automatizarlo

Para que corra solo (ej. cada mañana y cada tarde), agendá `python cli.py run
--out ~/resumen.md` con `cron` (Linux/Mac) o el Programador de tareas (Windows).
Como el estado se guarda en SQLite, no vuelve a procesar lo mismo dos veces.

## Tests

```bash
pip install pytest
pytest
```

Los tests cubren la lógica pura (configuración, silenciado, digest, dedupe) y no
requieren conexión ni clave de API.

## Estructura

```
personal-agent/
├── cli.py                  # interfaz de línea de comandos
├── agent/
│   ├── config.py           # carga/validación de YAML + .env
│   ├── models.py           # EmailMessage, CalendarEvent, ...
│   ├── store.py            # estado local (SQLite): dedupe + ejemplos
│   ├── llm.py              # Claude: triaje, borradores, preparación
│   ├── pipeline.py         # orquestación (triaje, borradores, agenda)
│   ├── digest.py           # arma el resumen en Markdown
│   └── connectors/
│       ├── imap_smtp.py    # correo universal (lectura + borradores)
│       └── ics_calendar.py # calendarios vía URL iCal
├── config/                 # *.example.yaml (copiá y completá)
└── tests/
```

## Notas de seguridad

- Las credenciales viven en `.env` (variables de entorno), nunca en el código ni
  en los YAML, y `.env` está ignorado por git.
- El agente lee con `BODY.PEEK`, así que **no marca tus correos como leídos**.
- No envía nada por defecto. Los borradores quedan en tu carpeta de borradores.
