# Valtaris · oficina de análisis

Agentes que analizan el mercado con **reglas fijas** cada 15 minutos, te avisan por **Telegram** y
publican un **panel web** para el móvil. Tú ejecutas a mano en XTB (XTB no tiene API).
No hay IA decidiendo en tiempo real ni órdenes automáticas.

```
config.toml               activos, agentes y reglas de la cuenta
run.py                    una pasada de análisis (la ejecuta GitHub cada 15 min)
valtaris/data.py          velas públicas sin claves (Binance, Coinbase)
valtaris/indicators.py    Bollinger, ATR, ADX, EMA, RSI, MACD (fórmulas de TradingView)
valtaris/agents/          un archivo por agente, todos con la misma interfaz
valtaris/risk.py          tamaño de posición y reglas de riesgo
valtaris/consensus.py     decisión final
valtaris/notify.py        avisos de Telegram
docs/index.html           panel web (GitHub Pages)
docs/data/                último análisis, historial de señales y estado
.github/workflows/        el programador que lo ejecuta cada 15 minutos
```

## Cómo decide

| Agente | Tipo | Qué hace |
|---|---|---|
| Bollinger 3σ | principal | Señal cuando la vela de 15 m cierra fuera de Bollinger 20/3σ con ADX < 25. Stop 1,5×ATR, salida en la media. Es la única con backtest y la única que abre operaciones. |
| Tendencia | contexto | EMA 50/200 y ADX en 1 h. Si va en contra, baja la confianza. |
| Momentum | contexto | RSI 14 y giro del MACD. Si va en contra, baja la confianza. |
| Volatilidad | filtro | Veta si el ATR supera 2,2 veces lo habitual o si los datos están desfasados. |
| Riesgo | reglas | 0,5% de riesgo por operación, tope del 20% del capital y lote mínimo de XTB. En el panel también aplica el −3% diario y el máximo de 1 posición. |

## Puesta en marcha (una vez)

1. **Repositorio:** sube esta carpeta a un repositorio de GitHub. Para que Pages y Actions sean gratis
   sin límites, el repositorio tiene que ser **público**. Se ve el código y el historial de señales,
   pero no tus claves ni tu capital.
2. **Telegram:** en Telegram, habla con **@BotFather**, escribe `/newbot` y guarda el token. Escríbele
   "hola" a tu bot. Para saber tu chat id, habla con **@userinfobot**: te responde con tu número "Id".
3. **Secretos:** en GitHub, entra en *Settings → Secrets and variables → Actions*.
   - En *Secrets → New repository secret* crea `TELEGRAM_TOKEN` (el token) y `TELEGRAM_CHAT_ID` (tu Id).
   - Opcional: en *Variables* crea `VALTARIS_CAPITAL` con tu capital, así no queda escrito en config.toml.
4. **Panel:** en *Settings → Pages*, en Source elige *Deploy from a branch*, luego la rama `main` y la carpeta `/docs`.
   El panel queda en `https://TU_USUARIO.github.io/NOMBRE_REPO/`.
5. **Primera ejecución:** en *Actions → Analizar mercados → Run workflow*. Después se ejecuta solo cada 15 minutos.

## Uso diario
- Llega un aviso por Telegram (COMPRAR, VENDER o CERRAR). Abre el panel, pon tu resultado del día,
  tus posiciones abiertas y el precio de XTB, y ejecuta en xStation con el stop puesto antes de confirmar.
- GitHub puede retrasar la ejecución unos minutos. Si un aviso llega tarde y el precio ya se movió más
  de medio stop, no entres.
- GitHub pausa las tareas programadas de un repositorio tras 60 días sin actividad. Si te llega un correo
  de GitHub avisando de eso, entra y pulsa *Enable workflow*.

## Sumar activos o agentes
- **Activo:** copia un bloque `[[activos]]` en `config.toml` (hay un ejemplo de BTC comentado).
  Hoy las fuentes sin clave son de cripto (Binance y Coinbase). Para oro o índices hace falta otra fuente de datos.
- **Agente:** crea `valtaris/agents/mi_agente.py` con una clase que herede de `Agent` y devuelva una `Opinion`,
  regístrala en `valtaris/agents/__init__.py` y añade su nombre a `agentes` en `config.toml`.
  Un agente nuevo debería ser de tipo `contexto` o `filtro` hasta que tenga su propio backtest.

## Probar en tu PC
```
python run.py --demo          # datos simulados, sin internet
python run.py --sin-avisos    # datos reales, sin Telegram
python -m unittest discover -s tests
```
Necesitas Python 3.11 o más nuevo. No hay que instalar librerías.

*Software experimental. No es asesoramiento financiero. Usa solo dinero que puedas permitirte perder.*
