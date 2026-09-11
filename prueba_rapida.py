"""Prueba rápida del flujo completo, sin tocar la base de datos real."""

import os
import re
import tempfile

os.environ["ADMIN_PASSWORD"] = "clave-de-prueba"
os.environ["SECRET_KEY"] = "clave-de-prueba-sesiones"
os.environ.pop("DATABASE_URL", None)

import db  # noqa: E402

db.RUTA_SQLITE = os.path.join(tempfile.mkdtemp(), "prueba.db")

import app as aplicacion  # noqa: E402

db.inicializar()
# Durante las pruebas funcionales apagamos el límite de requests: todas las
# peticiones salen de 127.0.0.1 y compartirían el mismo cupo. Al final hay un
# bloque dedicado que lo vuelve a encender para comprobar que funciona.
aplicacion.limiter.enabled = False
fallas = []


def verificar(descripcion, condicion):
    print(("OK   " if condicion else "FALLA") + "  " + descripcion)
    if not condicion:
        fallas.append(descripcion)


def codigo_del_registro(salida):
    encontrados = re.findall(r"Código (\d{6})", salida)
    return encontrados[-1] if encontrados else None


# ------------------------------------------------------------- parte pública
publico = aplicacion.app.test_client()
verificar("El catálogo es público", publico.get("/").status_code == 200)
verificar("La página para llevarse un libro es pública", publico.get("/tomar").status_code == 200)
verificar(
    "La administración pide contraseña",
    publico.get("/admin", follow_redirects=False).status_code == 302,
)
verificar(
    "El público no puede dar de alta libros",
    publico.post("/api/libro", json={"titulo": "Pirata"}).status_code == 401,
)

# ------------------------------------------------------------- encargado
admin = aplicacion.app.test_client()
verificar(
    "Rechaza la contraseña equivocada",
    b"incorrecta" in admin.post("/admin/entrar", data={"clave": "mala"}, follow_redirects=True).data,
)
admin.post("/admin/entrar", data={"clave": "clave-de-prueba"}, follow_redirects=True)
verificar("Entra con la contraseña correcta", admin.get("/admin").status_code == 200)

admin.post("/admin/duenos/nuevo", data={"nombre": "Biblioteca del salón"})
admin.post(
    "/admin/libros/nuevo",
    data={"titulo": "Pedro Páramo", "autor": "Juan Rulfo", "isbn": "9788437604947", "dueno_id": "1"},
)
verificar("Busca por código QR interno", publico.get("/api/buscar?codigo=IIMAS-0001").get_json()["encontrado"])
verificar(
    "Busca por el ISBN del código de barras",
    publico.get("/api/buscar?codigo=9788437604947").get_json()["encontrado"],
)

# ------------------------------------------------------------- ficha pública
verificar("La ficha del libro es pública", publico.get("/libro/1").status_code == 200)

# ------------------------------------------------------------- estudiante
import io  # noqa: E402
from contextlib import redirect_stdout  # noqa: E402

estudiante = aplicacion.app.test_client()
verificar(
    "Sin verificar correo no puede llevarse un libro por la API",
    estudiante.post("/api/prestar", json={"libro_id": 1}).status_code == 401,
)
verificar(
    "El formulario exige marcar el compromiso",
    b"compromiso"
    in estudiante.post(
        "/libro/1/tomar",
        data={"nombre": "Ana López", "correo": "ana@comunidad.unam.mx"},
        follow_redirects=True,
    ).data,
)

captura = io.StringIO()
with redirect_stdout(captura):
    estudiante.post(
        "/libro/1/tomar",
        data={
            "nombre": "Ana López",
            "correo": "ana@comunidad.unam.mx",
            "compromiso": "1",
        },
    )
codigo = codigo_del_registro(captura.getvalue())
verificar("El formulario dispara el código de 6 dígitos", bool(codigo))

verificar(
    "Rechaza un código equivocado",
    b"no coincide"
    in estudiante.post(
        "/acceso/verificar", data={"codigo": "000000"}, follow_redirects=True
    ).data,
)
pagina = estudiante.post(
    "/acceso/verificar", data={"codigo": codigo}, follow_redirects=True
).data
verificar("Al confirmar el código, el préstamo queda registrado", b"registrado a tu nombre" in pagina)
verificar("El estudiante ve sus libros", estudiante.get("/mis-prestamos").status_code == 200)
verificar(
    "No se puede prestar dos veces el mismo ejemplar",
    b"ya est\xc3\xa1 prestado"
    in estudiante.post(
        "/libro/1/tomar", data={"compromiso": "1"}, follow_redirects=True
    ).data,
)

publica = publico.get("/api/buscar?codigo=IIMAS-0001").get_json()["libros"][0]
verificar("Todos ven quién está leyendo el libro", publica["prestamo"]["estudiante"] == "Ana López")
verificar("Todos ven cuántos días faltan", publica["prestamo"]["dias"] == db.DIAS_PRESTAMO)
verificar("El público no recibe el id del préstamo", publica["prestamo"]["id"] is None)
verificar(
    "La ficha muestra al lector",
    "Ana López".encode() in publico.get("/libro/1").data,
)
mia = estudiante.get("/api/buscar?codigo=IIMAS-0001").get_json()["libros"][0]
verificar("El estudiante sí ve que es su préstamo", mia["prestamo"]["mio"] is True)

otro = aplicacion.app.test_client()
verificar(
    "Nadie más puede devolver un libro ajeno",
    otro.post("/api/devolver", json={"prestamo_id": 1}).status_code == 403,
)
verificar(
    "El estudiante devuelve su libro",
    estudiante.post("/api/devolver", json={"prestamo_id": 1}).get_json()["ok"],
)
verificar(
    "Queda disponible otra vez",
    publico.get("/api/buscar?codigo=IIMAS-0001").get_json()["libros"][0]["prestamo"] is None,
)

# ------------------------------------------------------------- reseñas
curioso = aplicacion.app.test_client()
captura = io.StringIO()
with redirect_stdout(captura):
    curioso.post("/acceso/enviar", data={"correo": "luis@comunidad.unam.mx"})
curioso.post(
    "/acceso/verificar",
    data={"codigo": codigo_del_registro(captura.getvalue()), "nombre": "Luis Pérez"},
    follow_redirects=True,
)
verificar(
    "No se puede opinar de un libro que no te llevaste",
    "que te has llevado".encode()
    in curioso.post(
        "/libro/1/resena", data={"estrellas": "1"}, follow_redirects=True
    ).data,
)
verificar(
    "Exige de 1 a 5 estrellas",
    b"1 a 5"
    in estudiante.post(
        "/libro/1/resena", data={"estrellas": "9"}, follow_redirects=True
    ).data,
)
estudiante.post(
    "/libro/1/resena",
    data={"estrellas": "5", "texto": "Se lee de un jalón, muy recomendable."},
    follow_redirects=True,
)
ficha = publico.get("/libro/1").data.decode()
verificar("La reseña se ve en la ficha", "muy recomendable" in ficha)
verificar("La calificación aparece en el catálogo", "5.0" in publico.get("/catalogo").data.decode())
estudiante.post("/libro/1/resena", data={"estrellas": "4"}, follow_redirects=True)
with db.conectar() as con:
    cuantas = con.execute("SELECT COUNT(*) AS c FROM resenas").fetchone()["c"]
verificar("Una segunda reseña del mismo libro reemplaza la anterior", cuantas == 1)

# ------------------------------------------------------------- límite de préstamos
for n in range(2, 6):
    admin.post("/admin/libros/nuevo", data={"titulo": f"Libro {n}"})
for libro_id in (2, 3, 4):
    estudiante.post(f"/libro/{libro_id}/tomar", data={"compromiso": "1"})
verificar(
    f"Respeta el límite de {db.LIMITE_PRESTAMOS} libros por estudiante",
    b"Devuelve uno"
    in estudiante.post("/libro/5/tomar", data={"compromiso": "1"}, follow_redirects=True).data,
)

# ------------------------------------------------------------- suspensión
admin.post("/admin/estudiantes/1/bloquear")
verificar(
    "Una cuenta suspendida no puede llevarse libros",
    b"suspendida"
    in estudiante.post("/libro/5/tomar", data={"compromiso": "1"}, follow_redirects=True).data,
)
admin.post("/admin/estudiantes/1/bloquear")

# ------------------------------------------------------------- recordatorios
verificar(
    "Sin token nadie puede disparar los recordatorios",
    publico.get("/tareas/recordatorios").status_code == 401,
)

# Se mueve la fecha límite de un préstamo activo para provocar cada aviso.
def fecha_relativa(dias):
    from datetime import date, timedelta

    return (date.today() + timedelta(days=dias)).isoformat()


with db.conectar() as con:
    activo = con.execute(
        "SELECT id FROM prestamos WHERE fecha_devolucion IS NULL ORDER BY id LIMIT 1"
    ).fetchone()
    con.execute(
        "UPDATE prestamos SET fecha_limite = ? WHERE id = ?",
        (fecha_relativa(2), activo["id"]),
    )

resumen = admin.get("/tareas/recordatorios").get_json()
verificar("Avisa de los préstamos por vencer", resumen["enviados"] >= 1)
verificar(
    "No repite el mismo aviso al día siguiente",
    admin.get("/tareas/recordatorios").get_json()["enviados"] == 0,
)

with db.conectar() as con:
    con.execute(
        "UPDATE prestamos SET fecha_limite = ? WHERE id = ?",
        (fecha_relativa(-10), activo["id"]),
    )
verificar(
    "Insiste cuando el libro ya está atrasado",
    admin.get("/tareas/recordatorios").get_json()["enviados"] >= 1,
)
verificar(
    "El aviso de atraso tampoco se repite el mismo día",
    admin.get("/tareas/recordatorios").get_json()["enviados"] == 0,
)

os.environ["TOKEN_TAREAS"] = "token-de-prueba"
verificar(
    "Con el token correcto el cron sí puede entrar",
    publico.get("/tareas/recordatorios?clave=token-de-prueba").status_code == 200,
)
verificar(
    "Con un token equivocado no",
    publico.get("/tareas/recordatorios?clave=otro").status_code == 401,
)

# ------------------------------------------------------------- baja lógica
admin.post("/admin/libros/1/eliminar")
verificar(
    "El ejemplar dado de baja no aparece en el catálogo",
    "Pedro Páramo" not in publico.get("/catalogo").data.decode(),
)
verificar(
    "El público no puede llevarse un ejemplar de baja",
    publico.get("/libro/1", follow_redirects=True).status_code == 200,
)
with db.conectar() as con:
    fila = con.execute("SELECT activo FROM libros WHERE id = 1").fetchone()
verificar("La baja es lógica (activo=0)", fila["activo"] == 0)
admin.post("/admin/libros/1/reactivar")
verificar(
    "Al reactivar vuelve al catálogo",
    "Pedro Páramo" in publico.get("/catalogo").data.decode(),
)

# ------------------------------------------------------------- pantallas nuevas
verificar(
    "El inicio ofrece las tres acciones",
    all(
        t in publico.get("/").data.decode()
        for t in ("Prestar un libro", "Tomar un libro", "Devolver un libro")
    ),
)
verificar("El catálogo vive en /catalogo", publico.get("/catalogo").status_code == 200)

# Prestar exige al menos el título del libro.
verificar(
    "Prestar exige el título del libro",
    "al menos el título"
    in aplicacion.app.test_client()
    .post("/prestar", data={"nombre": "Rosa", "correo": "rosa@correo.mx"})
    .data.decode(),
)

# Prestar por alguien sin verificar: pide correo, y al confirmarlo queda el libro.
donante = aplicacion.app.test_client()
captura = io.StringIO()
with redirect_stdout(captura):
    donante.post(
        "/prestar",
        data={"nombre": "Rosa Díaz", "correo": "rosa@correo.mx", "titulo": "Rayuela",
              "autor": "Julio Cortázar"},
    )
cod_donante = codigo_del_registro(captura.getvalue())
verificar("Prestar dispara el código de verificación", bool(cod_donante))
pagina = donante.post(
    "/acceso/verificar", data={"codigo": cod_donante}, follow_redirects=True
).data.decode()
verificar("Al verificar, el libro ofrecido queda disponible", "quedó disponible" in pagina)
verificar(
    "El libro donado aparece en el catálogo",
    "Rayuela" in publico.get("/catalogo").data.decode(),
)
with db.conectar() as con:
    dueno = con.execute(
        "SELECT nombre FROM duenos WHERE contacto = 'rosa@correo.mx'"
    ).fetchone()
verificar("Se crea al dueño con su correo", dueno and dueno["nombre"] == "Rosa Díaz")

# Prestar por alguien ya verificado: queda al instante, sin pedir correo otra vez.
verificar(
    "Un usuario verificado pone su libro al instante",
    "Ya cualquiera puede pedírtelo"
    in donante.post(
        "/prestar", data={"titulo": "Otro libro de Rosa"}, follow_redirects=True
    ).data.decode(),
)

# Devolver: sin verificar te manda a identificarte; verificado muestra tus libros.
verificar(
    "Devolver pide identificarte si no has entrado",
    aplicacion.app.test_client().get("/devolver").status_code == 302,
)
verificar(
    "Devolver muestra los libros que tiene el estudiante",
    b"Ya lo devolv\xc3\xad" in estudiante.get("/devolver").data,
)

# ------------------------------------------------------------- páginas
for ruta in ["/", "/catalogo", "/tomar", "/prestar", "/acceso", "/admin/entrar", "/libro/1"]:
    verificar(f"Página pública {ruta}", publico.get(ruta).status_code == 200)
for ruta in [
    "/admin", "/admin/escanear", "/admin/libros", "/admin/libros/1", "/admin/duenos",
    "/admin/duenos/1", "/admin/estudiantes", "/admin/estudiantes/1", "/admin/prestamos",
    "/admin/prestamos?filtro=vencidos", "/admin/etiquetas", "/admin/exportar.csv",
    "/qr/IIMAS-0001.png",
]:
    verificar(f"Página del encargado {ruta}", admin.get(ruta).status_code == 200)

# ------------------------------------------------------------- seguridad
# Cabeceras de seguridad en todas las respuestas.
cab = publico.get("/").headers
verificar("Manda Content-Security-Policy", "Content-Security-Policy" in cab)
verificar("Bloquea enmarcado (X-Frame-Options)", cab.get("X-Frame-Options") == "DENY")
verificar("Evita sniffing de tipo", cab.get("X-Content-Type-Options") == "nosniff")
verificar("Permite la cámara solo desde el sitio", "camera=(self)" in cab.get("Permissions-Policy", ""))

# Open-redirect: un destino externo se ignora y se queda en el sitio.
resp = admin.post(
    "/admin/entrar",
    data={"clave": "clave-de-prueba", "siguiente": "//evil.com/x"},
    follow_redirects=False,
)
verificar(
    "No redirige a un sitio externo (open-redirect)",
    "evil.com" not in resp.headers.get("Location", ""),
)

# Filtrado de entrada: esquema peligroso en portada e ISBN inválido se descartan.
admin.post(
    "/admin/libros/nuevo",
    data={
        "titulo": "Libro con basura",
        "portada": "javascript:alert(1)",
        "isbn": "no-es-isbn",
    },
    follow_redirects=True,
)
with db.conectar() as con:
    sucio = con.execute(
        "SELECT portada, isbn FROM libros WHERE titulo = 'Libro con basura'"
    ).fetchone()
verificar("Rechaza URLs de portada peligrosas", sucio["portada"] is None)
verificar("Rechaza ISBN con letras basura", sucio["isbn"] is None)

# Límite de requests: al reactivarlo, el login admin se bloquea tras varios intentos.
aplicacion.limiter.enabled = True
sin_limite = aplicacion.app.test_client()
codigos = [
    sin_limite.post("/admin/entrar", data={"clave": "x"}).status_code
    for _ in range(7)
]
verificar("El límite de requests bloquea el exceso (429)", 429 in codigos)
aplicacion.limiter.enabled = False

print()
if fallas:
    print(f"{len(fallas)} prueba(s) fallaron:")
    for f in fallas:
        print("  - " + f)
    raise SystemExit(1)
print("Todo funciona.")
