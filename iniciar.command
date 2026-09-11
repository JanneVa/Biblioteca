#!/bin/bash
# Doble clic para probar el sistema en esta computadora antes de publicarlo.
#
# Por defecto arranca en http://localhost:5050, sin advertencias del navegador.
# Si quieres probar desde el celular, ejecútalo así en la Terminal:
#     CELULAR=1 ./iniciar.command
cd "$(dirname "$0")" || exit 1

if [ ! -d .venv ]; then
  echo "Preparando el programa por primera vez..."
  python3 -m venv .venv
  .venv/bin/pip install --quiet --upgrade pip
  .venv/bin/pip install --quiet -r requirements.txt
fi

# Contraseña de encargado solo para estas pruebas locales.
export ADMIN_PASSWORD="${ADMIN_PASSWORD:-pruebas}"
export SECRET_KEY="${SECRET_KEY:-clave-local-de-pruebas}"

PUERTO="${PUERTO:-5050}"
IP=$(ipconfig getifaddr en0 2>/dev/null || ipconfig getifaddr en1 2>/dev/null)

echo ""
if [ -n "$CELULAR" ]; then
  echo "  Modo celular (con certificado temporal)"
  echo "  En esta computadora:  https://localhost:$PUERTO"
  [ -n "$IP" ] && echo "  Desde el celular:     https://$IP:$PUERTO"
  echo ""
  echo "  El navegador avisará que el sitio no es seguro: elige 'Avanzado' y"
  echo "  'Continuar'. Es tu propia computadora. En internet no pasa esto."
  EXTRA="--https"
else
  echo "  Abre esta dirección:  http://localhost:$PUERTO"
  echo "  Acceso de encargado:  http://localhost:$PUERTO/admin/entrar"
  echo "  Contraseña de prueba: $ADMIN_PASSWORD"
  echo ""
  echo "  La cámara funciona en localhost aunque sea http."
  echo "  Para probar desde el celular, cierra esto y ejecuta: CELULAR=1 ./iniciar.command"
  EXTRA=""
fi
echo ""
echo "  Para detenerlo, cierra esta ventana o presiona Control+C."
echo ""
echo "  Abriendo el navegador en unos segundos..."
echo ""

(sleep 2 && open "http://localhost:$PUERTO") &

.venv/bin/python app.py --puerto "$PUERTO" $EXTRA
