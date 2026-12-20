# Valtaris Group SpA · mesa de trading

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
valtaris/registro.py      registro de la demo: sigue cada señal hasta su salida real
valtaris/cot.py           informe COT de la CFTC (posición de los especuladores)
evaluar.py                evaluación larga: backtest de años, walk-forward y modelo predictivo
valtaris/historia.py      historial de 5 años (Dukascopy y Binance, gratis)
valtaris/evaluacion.py    backtest largo y walk-forward
valtaris/modelo.py        modelo predictivo simple (filtro), solo se aprueba si gana fuera de muestra
valtaris/comite.py        comité de riesgo de la cartera: correlación, máximo de posiciones, topes diario y semanal, noticias
valtaris/calendario.py    calendario económico (ForexFactory + fechas fijas: Fed, empleo EE. UU., EIA, IPC Chile)
valtaris/sesiones.py      analista de sesiones: qué horario conviene en cada activo
valtaris/reporte.py       reportes por Telegram: plan del día (8:00) y balance del viernes (18:00), hora de Chile
valtaris/revision.py      revisión semanal del jefe: backtest contra demo, apaga lo que no rinde y reactiva lo que se recupera
valtaris/estrategias.py   estrategias nuevas (tendencia y ruptura, 1 h): solo se adoptan si pasan 4 pruebas
probar_estrategias.py     laboratorio de estrategias (cada domingo en Actions)
ejecutor_ibkr.py          ejecutor automático en Interactive Brokers, SOLO cuenta de práctica (ver GUIA_IBKR.md)
valtaris/ibkr.py          lógica del ejecutor: tamaño, frenos de riesgo y orden con stop (sin decidir nada nuevo)
docs/mesa.html            página Mesa: bitácora de tus operaciones, comité, calendario, sesiones y laboratorio
docs/index.html           panel web (GitHub Pages)
docs/rendimiento.html     página de rendimiento: demo en vivo, backtest de años, modelo y COT
docs/data/                último análisis, historial de señales y estado
.github/workflows/        el programador que lo ejecuta cada 15 minutos
```

## Cómo decide

| Agente | Tipo | Qué hace |
|---|---|---|
| Bollinger 3σ | principal | Señal cuando la vela de 15 m cierra fuera de Bollinger 20/3σ con ADX < 25. Stop 1,5×ATR, salida en la media. Es la única con backtest y la única que abre operaciones. |
| Tendencia | contexto | EMA 50/200 y ADX en 1 h (si va en contra, baja la confianza). Nota de mesa: alineación 4 h · 1 h · 15 m, estructura de giros, soportes y resistencias, si el precio está estirado y el plan con su invalidación. |
| Momentum | contexto | RSI 14 y giro del MACD (si va en contra, baja la confianza). Nota de mesa: régimen del RSI, divergencias y control del impulso. |
| Volatilidad | filtro | Veta si el ATR supera 2,2 veces lo habitual o si los datos están desfasados. |
| Fundamental | contexto | Dólar (DXY), tasas de EE. UU., VIX, bolsas y tono de los titulares de 48 h. Da un sesgo, nunca abre operaciones. |
| Sentimiento (COT) | contexto | Posición neta de fondos y especuladores en futuros (CFTC, semanal). Solo da sesgo en los extremos, al revés de la masa. |
| Riesgo | reglas | 0,5% de riesgo por operación, tope del 20% del capital y lote mínimo de XTB. En el panel también aplica el −3% diario y el máximo de posiciones. |
| Comité de riesgo | cartera | Mira todas las mesas juntas: máximo 2 posiciones y 1% de riesgo abierto, nunca dos del mismo grupo (oro-plata, Brent-WTI o pares con correlación ≥ 0,7), topes −3% diario y −6% semanal, y sin entradas 30 min antes y después de datos fuertes. |

### Nota de mesa de cada analista
Cada analista escribe además una nota como la de un trader profesional (`extra.tesis`, módulo `valtaris/estructura.py`):
sesgo, lectura, niveles clave, plan y qué invalida la lectura. Reversión: si la banda coincide con un soporte o
resistencia de 1 h (confluencia). Volatilidad: percentil del ATR, compresión de Bollinger y cuánto del rango diario
medio ya se recorrió. Fundamental: qué empuja al alza, qué a la baja y qué vigilar. La nota **solo informa**:
no cambia ninguna recomendación, dirección, nivel ni confianza (lo comprueba `tests/test_estructura.py`).

## Mesas por tipo de activo

Los analistas están organizados en mesas (`[[mesas]]` en `config.toml`, lógica en `valtaris/mesas.py`):

| Mesa | Jefe de mesa | Mercados que opera o vigila | Candidatos en prueba |
|---|---|---|---|
| Metales | Valeria Orrego | Oro (Martín Fuentes), Plata (Camila Rojas) | Cobre (Diego Salinas) |
| Energía | Andrés Molina | Brent (Sofía Herrera), WTI (Joaquín Vidal) | Gas natural (Paula Torres) |
| Índices | Isabel Cárdenas | S&P 500 (Lucas Navarro), Nasdaq 100 (Antonia Pizarro) | DAX (Felipe Brandt) |
| Divisas | Ricardo Sáez | Dólar/yen (Kenji Morales), Dólar/peso (Francisca Muñoz) | Euro/dólar (Matías Lagos) |
| Tasas y bonos | Carolina Vega | (ninguno todavía) | Bono del Tesoro EE. UU. (Benjamín Ortiz) |
| Cripto | Nicolás Araya | Bitcoin (Valentina Soto) | Ethereum (Tomás Riquelme) |

Reglas:
- Cada especialista vigila su mercado en cada pasada (cada 15 minutos) y **solo da señales operables con estrategias que
  pasaron la prueba de años en su activo**. Si ninguna pasó, el mercado queda en "solo observación". La reversión
  Bollinger también queda en observación si no tiene resultado de la prueba de 5 años.
- Cada mesa propone candidatos de su sector (de `[[canasta]]`). Se prueban cada domingo; si pasan, el jefe de mesa
  lo avisa y tú decides si se mueve a `[[activos]]`.
- El riesgo no cambia: 0,5% por operación, pérdida diaria máxima y el comité de la cartera mandan sobre todas las mesas.
- Los jefes de mesa reportan al jefe general (panel, Telegram y plan del día). Los avisos llevan la firma de la mesa.

## Validación por activo
Cada día se corre un backtest de 90 días de la estrategia principal en cada activo, con su coste (spread).
Si un activo no tiene al menos 15 operaciones y profit factor 1,2, sus señales salen como
"solo observación" y no se piden órdenes. Así nunca se opera una regla que no funcionó en ese mercado.

## Medir el rendimiento (página "Rendimiento" del panel)
1. **Demo en vivo:** cada señal de Bollinger (operable o de observación) se anota sola en `docs/data/senales.json`
   y se sigue vela a vela hasta el stop o la vuelta a la media. `docs/data/forward.json` resume por semana y por activo,
   en R y en % de la cuenta. Es la prueba que manda.
2. **Evaluación larga** (`evaluar.py`, cada domingo en *Actions → Evaluación larga*): 5 años de velas de 15 m por activo,
   resultado año por año y walk-forward (ajusta con 12 meses, prueba en los 3 siguientes). Un activo "pasa" con
   profit factor ≥ 1,2 y ≥ 30 operaciones en total y fuera de muestra, y la mitad de los años en positivo.
3. **Modelo predictivo:** regresión lineal que estima el resultado de cada señal. Se aprueba solo si, fuera de muestra,
   sube el profit factor sin ganar menos R que tomar todas las señales. Hoy solo se informa: no cambia las decisiones.

Un activo solo puede pedir COMPRAR o VENDER si pasa el backtest de 90 días **y** no lo reprueba la evaluación
de 5 años. Si el activo todavía no tiene resultado largo (descarga pendiente), manda el de 90 días.

## La mesa (página "Mesa" del panel)
- **Bitácora:** anotas cada orden que pones en XTB (activo, lotes, entrada, stop, la señal que seguiste) y la cierras con el precio
  de salida o el resultado en pesos que muestra XTB. Calcula tu rendimiento real por semana, lo compara con lo que hicieron las
  mismas señales en la demo y vigila tus topes. Se guarda **solo en tu equipo** (el repositorio es público): exporta un respaldo de vez en cuando.
- **Comité de riesgo, calendario y sesiones:** se recalculan en cada pasada. El calendario avisa por Telegram una hora antes de cada dato fuerte.
- **Reportes:** plan del día a las 8:00 (lunes a viernes) y balance de la semana el viernes a las 18:00, por Telegram.
  Para probarlo a mano: `python run.py --reporte diario` (o `semanal`).
- **Revisión semanal del jefe (viernes 18:00, después del balance):** para cada estrategia en cada activo compara lo esperado
  (backtest de 90 días o laboratorio de 5 años) con lo que hicieron sus señales en la demo: operaciones, % de aciertos,
  profit factor, R promedio y desviación. Con al menos 10 operaciones, si el profit factor queda bajo 0,8, o el R promedio
  queda claramente bajo lo esperado (más de 2 errores estándar) con resultado negativo, la **apaga**: sus señales salen como
  solo observación (se siguen midiendo, no piden órdenes). Vuelve sola cuando recupera profit factor 1,1. Se guarda en
  `docs/data/revision.json`, llega por Telegram y se ve en Mesa → Revisión semanal, donde además se suma tu bitácora
  (que vive solo en tu teléfono). Para verla cuando quieras: *Actions → Revisión semanal → Run workflow*.
- **Laboratorio de estrategias:** cada domingo prueba una seguidora de tendencia y una de ruptura con 5 años de historia.
  Solo se adopta una estrategia en un activo si pasa: total (PF ≥ 1,2, ≥ 30 operaciones), fuera de muestra (último 30%),
  la mitad de los años en positivo y robustez con parámetros vecinos. Las adoptadas avisan por Telegram, pasan por el comité
  y quedan anotadas en `docs/data/senales_estrategias.json`.

## Ejecución automática en Interactive Brokers (práctica)
`ejecutor_ibkr.py` corre en una máquina tuya siempre encendida junto a IB Gateway. Cada minuto lee las decisiones de la mesa
(`docs/data/ultimo.json`) y las ejecuta en la cuenta **paper** con entrada y stop en una sola orden, 0,5% de riesgo sobre un
capital de referencia, máximo 2 posiciones y tope de −3% diario. Se niega a operar cuentas reales (las de práctica empiezan con DU)
y el puerto real (4001). Paso a paso en **[GUIA_IBKR.md](GUIA_IBKR.md)**. Requiere `pip install -r requirements-ibkr.txt`
solo en esa máquina; la mesa en GitHub sigue sin librerías.

## Fuentes (todas gratis y sin clave)
- Oro, petróleo, divisas, tasas e índices: CNBC (algunos minutos de retraso en índices).
- Ethereum: Binance, y si falla, Coinbase.
- Chile: Banco Central vía mindicador.cl (dólar observado, UF, UTM, TPM, IPC, Imacec, cobre).
- Noticias: Google Noticias (RSS).
- Historial de años: Dukascopy (velas de 1 minuto) y Binance.
- Calendario económico: ForexFactory (JSON semanal público) más fechas oficiales de la Fed, INE y EIA.
- Posicionamiento: CFTC (publicreporting.cftc.gov), informe COT semanal.
- En el panel: widgets de TradingView (cinta de precios en vivo, gráfico y calendario económico).
- El IPSA no tiene fuente gratuita estable: se muestra el ETF ECH como referencia de Chile.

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
python evaluar.py --demo      # evaluación larga con velas simuladas
python run.py --sin-avisos    # datos reales, sin Telegram
python -m unittest discover -s tests
```
Necesitas Python 3.11 o más nuevo. No hay que instalar librerías.

*Software experimental. No es asesoramiento financiero. Usa solo dinero que puedas permitirte perder.*

## Estrategias por perfil (intradía, mediano y largo plazo)
`valtaris/horizontes.py` y `investigar_horizontes.py` (cada domingo en *Actions → Estrategias por perfil*). Estrategias con
evidencia publicada, probadas con hasta 20 años (Dukascopy y Binance) y costos de XTB: spread con 25% de deslizamiento y swap por noche
(supuesto conservador: metales 6%/2% anual compra/venta, índices 7%/2%, petróleo 5%/3%, divisas 3%, cripto 20%).

| Perfil | Estrategia | Fuente |
|---|---|---|
| Intradía | Ruptura del rango de apertura · Momentum de la primera y última media hora | Zarattini y Aziz 2023 · Gao et al. 2018 |
| Mediano | Ruptura de canal (Tortugas) · RSI 2 a favor de la tendencia | Dennis 1983 / Clenow 2013 · Connors 2008 |
| Largo | Tendencia de 12 meses (CTA) · Filtro de 10 meses | Moskowitz, Ooi y Pedersen 2012 · Faber 2007 |

Una estrategia se activa en un activo solo si: gana **fuera de muestra** en walk-forward (ajusta con 2 a 5 años, prueba el período
siguiente) con profit factor ≥ 1,2 (≥ 1,3 en largo plazo), también gana con los parámetros del estudio, y la mitad de los años salen
positivos. Las activas dan señales en la mesa (`run.py`), pasan por el comité y se anotan en `docs/data/senales_horizontes.json`.
Las velas diarias de la mesa las actualiza *Velas diarias* (martes a sábado, 00:40 UTC).
`[[canasta]]` en config.toml son mercados de diversificación que solo se investigan. Nasdaq y dólar/yen pasaron a la mesa
(`reversion = false`: ahí solo operan las estrategias por perfil aprobadas, nunca la reversión Bollinger). `docs/data/asignacion.json` compara,
con ETF y sin swap, comprar y mantener contra el filtro de 10 meses.

## Fondos Valtaris
`docs/data/fondos.json` (cada domingo, *Asignación de largo plazo*): **largo plazo** (50%, ETF de S&P 500 y oro con filtro de 10 meses),
**renta y dividendos** (25%, mitad ETF que reparte dividendos y mitad bonos del Tesoro; `valtaris/renta.py`, datos de Shiller),
**mediano** (15%, la mesa con sus estrategias diarias aprobadas, 0,5% por operación y comité) y **riesgoso** (10%, Nasdaq 100 y Bitcoin al
contado o ETF con filtro de 10 meses). Se definen en `FONDOS` de `investigar_horizontes.py`. Ninguno usa estrategias intradía: ninguna pasó.
