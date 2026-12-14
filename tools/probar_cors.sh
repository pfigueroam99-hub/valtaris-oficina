#!/bin/sh
# Muestra si cada fuente permite que el navegador la lea directamente (cabecera CORS).
O="Origin: https://pfigueroam99-hub.github.io"
for u in \
 "https://quote.cnbc.com/quote-html-webservice/restQuote/symbolType/symbol?symbols=CLP%3D&requestMethod=itv&noform=1&partnerId=2&fund=1&exthrs=1&output=json&events=1" \
 "https://ts-api.cnbc.com/harmony/app/bars/@GC.1/5M/20261213000000/20261214000000/adjusted/EST5EDT.json" \
 "https://mindicador.cl/api" \
 "https://news.google.com/rss/search?q=oro&hl=es-419&gl=CL&ceid=CL:es-419" \
 "https://api.frankfurter.app/latest?from=USD" \
 "https://open.er-api.com/v6/latest/USD"; do
  h=$(curl -s -D - -o /dev/null -H "$O" -A "Mozilla/5.0" "$u" | grep -i -E "^HTTP|access-control-allow-origin" | tr '\r\n' '  ')
  echo "CORS $u -> $h"
done
