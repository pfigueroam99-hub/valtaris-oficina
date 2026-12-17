# Guía: conectar Valtaris a Interactive Brokers (cuenta de práctica)

Con esto el bot **ejecuta solo** las órdenes de la mesa en una cuenta de práctica de Interactive Brokers (IBKR),
sin que tengas que copiarlas a mano. Es dinero ficticio: sirve para medir si las señales funcionan cuando se
ejecutan sin errores humanos. **Esta versión no puede operar dinero real**: si detecta una cuenta real, se detiene.

## Cómo funciona (en simple)

```
GitHub (cada 15 min)                         Tu máquina siempre encendida
┌──────────────────────────────┐             ┌───────────────────────────────────────┐
│ La mesa decide con reglas:   │  ultimo.json│ ejecutor_ibkr.py (cada minuto)        │
│ estrategia, comité, calen-   │ ──────────► │  · revisa que la cuenta sea de práctica│
│ dario, revisión semanal      │             │  · calcula el tamaño (0,5% de riesgo)  │
└──────────────────────────────┘             │  · envía entrada + stop juntos        │
                                             │            │                          │
                                             │       IB Gateway (sesión de IBKR)     │
                                             └───────────────────────────────────────┘
```

- **Quién decide:** la mesa, igual que hoy (reglas fijas, sin IA). El ejecutor solo obedece y agrega frenos propios:
  máximo 2 posiciones, −3% diario, no entra si la señal tiene más de 20 minutos o si el precio ya se escapó más de medio stop.
- **Stop obligatorio:** cada entrada va con su stop en el mismo envío. Si el stop no se puede poner, no se envía nada.
- **Tamaño como tu cuenta real:** la cuenta de práctica trae 1.000.000 USD ficticios, pero el ejecutor opera como si
  tuvieras unos 10.500 USD (≈ 10.000.000 CLP). Se cambia en `config.toml` → `[ibkr]` → `capital_referencia_usd`.
- **Qué activos:** S&P 500 con el ETF **SPY**, Nasdaq con **QQQ** y Brent con **BNO** (las estrategias diarias de esos activos
  tienen stops amplios y los micro futuros arriesgan 10 a 100 veces más que el 0,5% permitido; los ETF se compran por acciones
  y el riesgo calza). También oro (XAUUSD), plata (XAGUSD) y micro WTI (MCL). Bitcoin apagado; el dólar/peso chileno y el
  dólar/yen no se ejecutan en IBKR.
- **Cuántas operaciones esperar:** pocas. Hoy solo operan las estrategias que pasaron las pruebas de años fuera de muestra
  (RSI-2 y Faber en S&P y Nasdaq, Donchian en Brent): unas 40 a 50 al año entre todas, 3 o 4 al mes. Pueden pasar
  semanas sin órdenes y es normal. Las señales diarias llegan después de la medianoche (hora UTC) y, como la bolsa de EE. UU.
  está cerrada, la orden queda en espera y se ejecuta en la apertura (11:30 o 12:30 de Chile).
- **Por qué no en GitHub:** IB Gateway es un programa que tiene que estar abierto con tu sesión iniciada, todo el día.
  GitHub Actions se apaga cada pocas horas, así que el ejecutor vive en una máquina tuya.

## Paso 1 · Abrir la cuenta de práctica (desde el celular o el computador)

Tienes dos caminos:

- **Sin abrir cuenta real (más rápido):** entra a interactivebrokers.com, busca **"Prueba gratuita" / "Free Trial"**,
  regístrate con tu correo y elige paper trading. Te dan un usuario de práctica.
- **Si ya abriste cuenta real en IBKR:** entra a **Portal del Cliente** → menú (arriba a la derecha) → **Configuración** →
  **Configuración de cuenta** → **Cuenta de Paper Trading** → **Crear**. IBKR te da un **usuario distinto** solo para práctica.
  El número de la cuenta de práctica empieza con **DU**.

Guarda ese usuario y contraseña de práctica. **No los pongas en GitHub ni en ningún archivo**: solo los escribes en IB Gateway.

## Paso 2 · Elegir la máquina que queda encendida

| Opción | Costo | Dificultad | Recomendación |
|---|---|---|---|
| **Tu computador** (Windows o Mac) que no se apague ni se suspenda | Gratis | Baja | **Empieza con esta** |
| Un servidor en la nube con Windows (VPS) | 10–20 USD/mes | Media | Cuando ya funcione y quieras que no dependa de tu casa |
| Raspberry Pi | ~80 USD una vez | Alta | No recomendado (IB Gateway funciona mal en ese procesador) |

En el computador: *Configuración → Energía → Suspender: Nunca*. Si se apaga, no pasa nada grave: las posiciones abiertas
siguen protegidas por su stop en IBKR, solo que no entran señales nuevas hasta que vuelva.

## Paso 3 · Instalar (una vez, en esa máquina)

1. **IB Gateway:** en interactivebrokers.com busca **"IB Gateway"**, descarga la versión **Stable** e instálala.
2. **Python 3.11 o más nuevo:** python.org → Downloads. En Windows marca la casilla **"Add Python to PATH"**.
3. **El código:** en GitHub, en tu repositorio, botón verde **Code → Download ZIP**. Descomprímelo en una carpeta, por ejemplo `C:\valtaris`.
4. Abre una terminal en esa carpeta (Windows: en la carpeta, escribe `cmd` en la barra de dirección y Enter) y ejecuta:
   ```
   pip install -r requirements-ibkr.txt
   ```

## Paso 4 · Configurar IB Gateway

1. Abre IB Gateway, elige **IB API** y arriba **Paper Trading**. Entra con el usuario de práctica.
2. Menú **Configure → Settings → API → Settings**:
   - Desmarca **Read-Only API** (si no, no puede enviar órdenes).
   - **Socket port: 4002** (es el de práctica; el ejecutor rechaza el 4001, que es el real).
   - Deja marcado **Allow connections from localhost only**.
3. En **Lock and Exit**, pon el reinicio automático diario (Auto restart) a una hora tranquila, por ejemplo 23:45.
   IB Gateway se reinicia una vez al día; el ejecutor se reconecta solo.

## Paso 5 · Configurar el ejecutor

1. En la carpeta `C:\valtaris`, copia `.env.ejemplo` y renómbralo como `.env`.
2. Ábrelo con el Bloc de notas y, si quieres avisos por Telegram de cada orden, pega tu `TELEGRAM_TOKEN` y `TELEGRAM_CHAT_ID`
   (los mismos de GitHub). Lo demás se deja como está.

## Paso 6 · Probar, en este orden

1. **Sin IBKR, solo ver qué haría:**
   ```
   python ejecutor_ibkr.py --simular
   ```
2. **Conexión:** con IB Gateway abierto en Paper Trading:
   ```
   python ejecutor_ibkr.py --probar-conexion
   ```
   Tiene que decir `conectado a la cuenta de práctica DU…`, el patrimonio y un precio por activo. Si un precio sale vacío,
   IBKR no te da datos de ese mercado: la cuenta de práctica usa datos con retraso (gratis), que alcanzan para probar.
3. **Dejarlo funcionando:**
   ```
   python ejecutor_ibkr.py
   ```
   Deja esa ventana abierta. Todo queda anotado en `logs/ejecutor.log` y cada orden en `logs/ordenes.csv` (se abre con Excel).

## Frenos de emergencia

- **No abrir nada nuevo:** crea un archivo vacío llamado `PARAR` en la carpeta (o pon `IBKR_PARAR=1` en `.env`).
  Lo abierto sigue con su stop.
- **Cerrar todo ya:** `python ejecutor_ibkr.py --cerrar-todo` (cancela órdenes y cierra posiciones de la cuenta de práctica).
- **Apagarlo:** cierra la ventana o `Ctrl + C`.

## Qué mirar cada viernes

La revisión semanal del jefe compara el backtest con la demo. Con el ejecutor andando, compara además `logs/ordenes.csv`
y el resultado en IBKR con la demo: si la ejecución automática se parece a la demo y la demo se parece al backtest,
las señales funcionan. Con 20 a 30 operaciones ya se puede juzgar.

## Antes de pensar en dinero real

No está habilitado y no se activa cambiando un número: hará falta una versión nueva, revisada, después de
**al menos 4 semanas** de práctica con resultados parecidos al backtest. Y entonces con poco capital y las mismas reglas.

*Software experimental. No es asesoramiento financiero.*
