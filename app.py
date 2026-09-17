import csv
import io
import os
import secrets
from datetime import date, timedelta
from functools import wraps
from urllib.parse import urlparse

# Carga las variables de un archivo .env local (correo, base de datos, etc.).
# Debe ocurrir antes de importar db, que lee DATABASE_URL al importarse.
try:
    from dotenv import load_dotenv

    load_dotenv()
except ModuleNotFoundError:
    pass

import qrcode
from flask import (
    Flask,
    abort,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    send_file,
    session,
    url_for,
)
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.security import check_password_hash, generate_password_hash

import correo as servicio_correo
import db

app = Flask(__name__)
# Confiamos en un solo salto de proxy (Render/hosting) para leer la IP real.
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

CLAVE_ADMIN = os.environ.get("ADMIN_PASSWORD", "")
NOMBRE_SITIO = os.environ.get("NOMBRE_SITIO", "Libros IIMAS")
COOKIES_SEGURAS = bool(os.environ.get("COOKIES_SEGURAS", ""))

# Límites de longitud para lo que entra por formularios (defensa básica).
MAX = {
    "nombre": 120,
    "titulo": 300,
    "autor": 200,
    "editorial": 200,
    "contacto": 120,
    "matricula": 40,
    "notas": 500,
    "isbn": 20,
    "portada": 500,
    "codigo": 40,
    "texto": 1000,
}

app.secret_key = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
app.config.update(
    PERMANENT_SESSION_LIFETIME=timedelta(days=30),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=COOKIES_SEGURAS,
    MAX_CONTENT_LENGTH=1024 * 1024,
)

# ------------------------------------------------------------ límite de requests
# En memoria: suficiente para este tamaño. Con varios workers el límite es por
# worker; para un límite global exacto se puede apuntar a Redis con RATE_LIMIT_URI.
limiter = Limiter(
    key_func=get_remote_address,
    app=app,
    default_limits=["600 per hour", "120 per minute"],
    storage_uri=os.environ.get("RATE_LIMIT_URI", "memory://"),
    strategy="fixed-window",
)
# Los archivos estáticos (CSS, imágenes) no gastan el cupo del visitante.
if "static" in app.view_functions:
    limiter.exempt(app.view_functions["static"])

if not os.environ.get("SECRET_KEY"):
    print(
        "AVISO: falta SECRET_KEY. Las sesiones se cerrarán cada vez que se "
        "reinicie el servidor. Configúrala antes de publicar.",
        flush=True,
    )
if not CLAVE_ADMIN:
    print(
        "AVISO: falta ADMIN_PASSWORD. La administración está cerrada hasta que "
        "la configures.",
        flush=True,
    )

db.inicializar()


def limpiar(valor, maximo=None):
    """Quita espacios y recorta a una longitud máxima. Devuelve None si queda vacío."""
    valor = (valor or "").strip()
    if maximo:
        valor = valor[:maximo]
    return valor or None


def correo_valido(valor):
    valor = (valor or "").strip().lower()
    if len(valor) < 6 or len(valor) > 254 or valor.count("@") != 1:
        return None
    usuario, dominio = valor.split("@")
    if not usuario or "." not in dominio or dominio.startswith(".") or dominio.endswith("."):
        return None
    if any(c.isspace() for c in valor):
        return None
    return valor


def isbn_valido(valor):
    """Deja solo dígitos (y X final de ISBN-10). Devuelve None si no parece ISBN."""
    valor = (valor or "").strip().upper().replace("-", "").replace(" ", "")
    if not valor:
        return None
    if not all(c.isdigit() or c == "X" for c in valor) or len(valor) > MAX["isbn"]:
        return None
    return valor


def url_imagen_valida(valor):
    """Solo acepta URLs http(s); evita esquemas peligrosos como javascript: o data:."""
    valor = (valor or "").strip()
    if not valor:
        return None
    if len(valor) > MAX["portada"]:
        return None
    p = urlparse(valor)
    if p.scheme not in ("http", "https") or not p.netloc:
        return None
    return valor


def destino_seguro(url, por_defecto="/"):
    """Evita open-redirects: solo rutas internas, nunca //otrositio ni esquemas."""
    if not url:
        return por_defecto
    url = url.strip()
    if not url.startswith("/") or url.startswith("//") or url.startswith("/\\"):
        return por_defecto
    return url


def id_entero(valor):
    """Convierte a entero positivo o None (para dueno_id, estudiante_id, etc.)."""
    try:
        n = int(str(valor).strip())
        return n if n > 0 else None
    except (TypeError, ValueError):
        return None


# ------------------------------------------------------------ cabeceras seguras

# CSP: todo desde el propio sitio. Se permite unpkg (librería del escáner),
# las portadas de Open Library y las imágenes embebidas (data:). Se bloquean
# iframes ajenos y plugins. 'unsafe-inline' se mantiene porque hay algunos
# scripts y confirmaciones en línea en las plantillas.
CSP = (
    "default-src 'self'; "
    "script-src 'self' 'unsafe-inline' https://unpkg.com; "
    "style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data: https:; "
    "connect-src 'self' https://openlibrary.org https://covers.openlibrary.org; "
    "font-src 'self'; "
    "object-src 'none'; "
    "base-uri 'self'; "
    "form-action 'self'; "
    "frame-ancestors 'none'"
)


@app.after_request
def cabeceras_seguras(resp):
    resp.headers["Content-Security-Policy"] = CSP
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Referrer-Policy"] = "same-origin"
    # La cámara del escáner solo se usa desde el propio sitio; todo lo demás, off.
    resp.headers["Permissions-Policy"] = (
        "camera=(self), microphone=(), geolocation=(), payment=(), usb=()"
    )
    if COOKIES_SEGURAS:
        resp.headers["Strict-Transport-Security"] = (
            "max-age=31536000; includeSubDomains"
        )
    return resp


def _es_api():
    return request.path.startswith("/api/")


@app.errorhandler(400)
def err_400(_):
    if _es_api():
        return jsonify({"ok": False, "error": "Solicitud inválida."}), 400
    return render_template("error.html", codigo=400, mensaje="Solicitud inválida."), 400


@app.errorhandler(403)
def err_403(_):
    if _es_api():
        return jsonify({"ok": False, "error": "No autorizado."}), 403
    return render_template("error.html", codigo=403, mensaje="No tienes acceso a esto."), 403


@app.errorhandler(404)
def err_404(_):
    if _es_api():
        return jsonify({"ok": False, "error": "No encontrado."}), 404
    return render_template("error.html", codigo=404, mensaje="Página no encontrada."), 404


@app.errorhandler(413)
def err_413(_):
    if _es_api():
        return jsonify({"ok": False, "error": "El contenido es demasiado grande."}), 413
    return render_template(
        "error.html", codigo=413, mensaje="Lo que enviaste es demasiado grande."
    ), 413


@app.errorhandler(429)
def err_429(_):
    if _es_api():
        return jsonify({"ok": False, "error": "Demasiadas solicitudes. Espera un momento."}), 429
    return render_template(
        "error.html",
        codigo=429,
        mensaje="Demasiadas solicitudes seguidas. Espera un momento e intenta de nuevo.",
    ), 429


@app.errorhandler(500)
def err_500(_):
    # Nunca mostramos el detalle del error al usuario.
    if _es_api():
        return jsonify({"ok": False, "error": "Ocurrió un error inesperado."}), 500
    return render_template(
        "error.html", codigo=500, mensaje="Ocurrió un error inesperado."
    ), 500


# ---------------------------------------------------------------- permisos


def es_admin():
    return bool(session.get("admin"))


def estudiante_actual():
    """Devuelve el estudiante de la sesión, o None si no ha verificado su correo."""
    if not session.get("estudiante_id"):
        return None
    with db.conectar() as con:
        return con.execute(
            "SELECT * FROM estudiantes WHERE id = ?", (session["estudiante_id"],)
        ).fetchone()


def solo_admin(vista):
    @wraps(vista)
    def envoltura(*args, **kwargs):
        if not es_admin():
            if request.path.startswith("/api/"):
                return jsonify({"ok": False, "error": "Necesitas iniciar sesión."}), 401
            return redirect(url_for("admin_entrar", siguiente=request.path))
        return vista(*args, **kwargs)

    return envoltura


# ---------------------------------------------------------------- consultas

CAMPOS_PRESTAMO = """
    p.id, p.fecha_prestamo, p.fecha_limite, p.fecha_devolucion, p.notas,
    p.registrado_por,
    l.id AS libro_id, l.codigo, l.titulo, l.autor, l.portada,
    e.id AS estudiante_id, e.nombre AS estudiante, e.matricula, e.correo,
    d.nombre AS dueno
"""

BASE_PRESTAMO = f"""
    SELECT {CAMPOS_PRESTAMO}
    FROM prestamos p
    JOIN libros l ON l.id = p.libro_id
    JOIN estudiantes e ON e.id = p.estudiante_id
    LEFT JOIN duenos d ON d.id = l.dueno_id
"""


def prestamos_activos(con):
    return con.execute(
        BASE_PRESTAMO + " WHERE p.fecha_devolucion IS NULL ORDER BY p.fecha_limite"
    ).fetchall()


def prestamo_activo_de(con, libro_id):
    return con.execute(
        BASE_PRESTAMO + " WHERE p.libro_id = ? AND p.fecha_devolucion IS NULL",
        (libro_id,),
    ).fetchone()


def cuantos_tiene(con, estudiante_id):
    return con.execute(
        "SELECT COUNT(*) AS c FROM prestamos WHERE estudiante_id = ? AND fecha_devolucion IS NULL",
        (estudiante_id,),
    ).fetchone()["c"]


def crear_prestamo(con, libro_id, estudiante_id, registrado_por, fecha_limite=None, notas=None):
    """Registra el préstamo o devuelve el motivo por el que no se pudo."""
    fila = con.execute("SELECT activo FROM libros WHERE id = ?", (libro_id,)).fetchone()
    if not fila or not fila["activo"]:
        return "Este ejemplar está dado de baja y no se puede prestar."
    if not con.execute(
        "SELECT 1 FROM estudiantes WHERE id = ?", (estudiante_id,)
    ).fetchone():
        return "No se encontró a ese estudiante."
    if prestamo_activo_de(con, libro_id):
        return "Alguien más se llevó este ejemplar hace un momento."
    if registrado_por == "estudiante":
        if cuantos_tiene(con, estudiante_id) >= db.LIMITE_PRESTAMOS:
            return (
                f"Ya tienes {db.LIMITE_PRESTAMOS} libros. "
                "Devuelve uno para poder llevarte otro."
            )
    con.execute(
        """INSERT INTO prestamos (libro_id, estudiante_id, fecha_prestamo,
                                  fecha_limite, registrado_por, compromiso, notas)
           VALUES (?,?,?,?,?,?,?)""",
        (
            libro_id,
            estudiante_id,
            date.today().isoformat(),
            fecha_limite or db.fecha_limite_default(),
            registrado_por,
            1 if registrado_por == "estudiante" else 0,
            notas,
        ),
    )
    return None


def datos_libro_de(form):
    """Extrae y valida los datos de un libro desde un formulario público."""
    titulo = limpiar(form.get("titulo"), MAX["titulo"])
    if not titulo:
        return None
    return {
        "titulo": titulo,
        "autor": limpiar(form.get("autor"), MAX["autor"]),
        "isbn": isbn_valido(form.get("isbn")),
        "editorial": limpiar(form.get("editorial"), MAX["editorial"]),
        "portada": url_imagen_valida(form.get("portada")),
    }


def registrar_libro_ofrecido(con, datos, nombre, correo):
    """Crea (o reutiliza) al dueño por su correo y registra su libro.

    Devuelve (libro_id, codigo).
    """
    dueno = con.execute(
        "SELECT id FROM duenos WHERE contacto = ?", (correo,)
    ).fetchone()
    if dueno:
        dueno_id = dueno["id"]
    else:
        dueno_id = con.insertar(
            "INSERT INTO duenos (nombre, contacto) VALUES (?,?)",
            (nombre or "Anónimo", correo),
        )
    codigo = db.siguiente_codigo()
    libro_id = con.insertar(
        """INSERT INTO libros (codigo, titulo, autor, isbn, editorial, portada, dueno_id)
           VALUES (?,?,?,?,?,?,?)""",
        (
            codigo,
            datos["titulo"],
            datos.get("autor"),
            datos.get("isbn"),
            datos.get("editorial"),
            datos.get("portada"),
            dueno_id,
        ),
    )
    return libro_id, codigo


def resenas_de(con, libro_id):
    filas = con.execute(
        """SELECT r.estrellas, r.texto, r.creado, e.nombre AS estudiante
           FROM resenas r JOIN estudiantes e ON e.id = r.estudiante_id
           WHERE r.libro_id = ? ORDER BY r.id DESC""",
        (libro_id,),
    ).fetchall()
    promedio = round(sum(f["estrellas"] for f in filas) / len(filas), 1) if filas else None
    return filas, promedio


@app.template_filter("vencido")
def vencido(fecha_limite):
    return bool(fecha_limite) and fecha_limite < date.today().isoformat()


@app.template_filter("faltan")
def faltan(fecha_limite):
    """Texto amable con el tiempo que queda de préstamo."""
    dias = db.dias_restantes(fecha_limite)
    if dias is None:
        return ""
    if dias < 0:
        return f"vencido hace {abs(dias)} día{'s' if abs(dias) != 1 else ''}"
    if dias == 0:
        return "se vence hoy"
    if dias == 1:
        return "falta 1 día"
    return f"faltan {dias} días"


@app.context_processor
def inyectar_globales():
    return {
        "hoy": date.today().isoformat(),
        "admin": es_admin(),
        "yo": estudiante_actual(),
        "nombre_sitio": NOMBRE_SITIO,
        "limite_prestamos": db.LIMITE_PRESTAMOS,
        "dias_prestamo": db.DIAS_PRESTAMO,
        "dias_aviso_previo": db.DIAS_AVISO_PREVIO,
        "texto_compromiso": db.TEXTO_COMPROMISO,
    }


# ---------------------------------------------------------------- parte pública


@app.route("/")
def inicio():
    """Pantalla de entrada con las tres acciones: prestar, tomar y devolver."""
    return render_template("inicio.html")


@app.route("/catalogo")
def catalogo():
    q = (request.args.get("q") or "").strip()
    solo = request.args.get("solo", "")
    sql = """
        SELECT l.id, l.codigo, l.titulo, l.autor, l.isbn, l.portada,
               d.nombre AS dueno,
               p.id AS prestamo_id, p.fecha_limite,
               e.nombre AS lector,
               (SELECT ROUND(AVG(r.estrellas), 1) FROM resenas r
                 WHERE r.libro_id = l.id) AS calificacion,
               (SELECT COUNT(*) FROM resenas r WHERE r.libro_id = l.id) AS resenas
        FROM libros l
        LEFT JOIN duenos d ON d.id = l.dueno_id
        LEFT JOIN prestamos p ON p.libro_id = l.id AND p.fecha_devolucion IS NULL
        LEFT JOIN estudiantes e ON e.id = p.estudiante_id
    """
    condiciones, params = ["l.activo = 1"], []
    if q:
        condiciones.append(
            "(l.titulo LIKE ? OR l.autor LIKE ? OR l.isbn LIKE ? OR l.codigo LIKE ? OR d.nombre LIKE ?)"
        )
        params += [f"%{q}%"] * 5
    if solo == "disponibles":
        condiciones.append("p.id IS NULL")
    sql += " WHERE " + " AND ".join(condiciones)
    sql += " ORDER BY l.titulo"
    with db.conectar() as con:
        libros_lista = con.execute(sql, params).fetchall()
        total = con.execute(
            "SELECT COUNT(*) AS c FROM libros WHERE activo = 1"
        ).fetchone()["c"]
    return render_template(
        "catalogo.html",
        libros=libros_lista,
        q=q,
        solo=solo,
        total=total,
        disponibles=sum(1 for l in libros_lista if not l["prestamo_id"]),
    )


@app.route("/tomar")
def tomar():
    return render_template("tomar.html", fecha_limite=db.fecha_limite_default())


@app.route("/prestar", methods=["GET", "POST"])
@limiter.limit("20 per hour; 8 per minute", methods=["POST"])
def prestar():
    """Cualquiera puede ofrecer un libro: registra sus datos y los del libro."""
    if request.method == "GET":
        return render_template("prestar.html")

    datos = datos_libro_de(request.form)
    if not datos:
        flash("Escribe al menos el título del libro que quieres prestar.", "error")
        return render_template("prestar.html")

    yo = estudiante_actual()
    if yo:
        with db.conectar() as con:
            libro_id, codigo = registrar_libro_ofrecido(
                con, datos, yo["nombre"], yo["correo"]
            )
        flash(
            f"¡Gracias! Tu libro quedó disponible con el código {codigo}. "
            "Ya cualquiera puede pedírtelo prestado.",
            "ok",
        )
        return redirect(url_for("ficha", libro_id=libro_id))

    nombre = limpiar(request.form.get("nombre"), MAX["nombre"])
    destino = correo_valido(request.form.get("correo"))
    if not nombre or not destino:
        flash("Escribe tu nombre y un correo válido para registrar tu libro.", "error")
        return render_template("prestar.html")

    session["libro_ofrecido"] = datos
    session["nombre_pendiente"] = nombre
    return enviar_codigo_a(destino, "/prestar")


@app.route("/devolver")
def devolver():
    """Pantalla sencilla para regresar un libro: muestra lo que tienes prestado."""
    yo = estudiante_actual()
    if not yo:
        return redirect(url_for("acceso", siguiente="/devolver"))
    with db.conectar() as con:
        activos = con.execute(
            BASE_PRESTAMO
            + " WHERE p.estudiante_id = ? AND p.fecha_devolucion IS NULL"
            " ORDER BY p.fecha_limite",
            (yo["id"],),
        ).fetchall()
    return render_template("devolver.html", activos=activos)


@app.route("/libro/<int:libro_id>")
def ficha(libro_id):
    yo = estudiante_actual()
    with db.conectar() as con:
        libro = con.execute(
            """SELECT l.*, d.nombre AS dueno, d.contacto AS dueno_contacto
               FROM libros l LEFT JOIN duenos d ON d.id = l.dueno_id
               WHERE l.id = ?""",
            (libro_id,),
        ).fetchone()
        if not libro:
            flash("Ese libro no existe.", "error")
            return redirect(url_for("catalogo"))
        if not libro["activo"]:
            flash("Este ejemplar ya no está disponible para préstamo.", "error")
            return redirect(url_for("catalogo"))
        activo = prestamo_activo_de(con, libro_id)
        lectores = con.execute(
            """SELECT e.nombre AS estudiante, p.fecha_prestamo, p.fecha_devolucion
               FROM prestamos p JOIN estudiantes e ON e.id = p.estudiante_id
               WHERE p.libro_id = ? AND p.fecha_devolucion IS NOT NULL
               ORDER BY p.fecha_devolucion DESC""",
            (libro_id,),
        ).fetchall()
        lista_resenas, promedio = resenas_de(con, libro_id)
        mi_resena = None
        puedo_opinar = False
        if yo:
            mi_resena = con.execute(
                "SELECT * FROM resenas WHERE libro_id = ? AND estudiante_id = ?",
                (libro_id, yo["id"]),
            ).fetchone()
            puedo_opinar = bool(
                con.execute(
                    "SELECT 1 FROM prestamos WHERE libro_id = ? AND estudiante_id = ?",
                    (libro_id, yo["id"]),
                ).fetchone()
            )
    return render_template(
        "libro_publico.html",
        libro=libro,
        activo=activo,
        lectores=lectores,
        resenas=lista_resenas,
        promedio=promedio,
        mi_resena=mi_resena,
        puedo_opinar=puedo_opinar,
        es_mio=bool(yo and activo and activo["estudiante_id"] == yo["id"]),
    )


@app.route("/libro/<int:libro_id>/tomar", methods=["POST"])
@limiter.limit("30 per hour; 10 per minute")
def tomar_libro(libro_id):
    """Formulario breve: nombre, correo y compromiso de devolución."""
    if not request.form.get("compromiso"):
        flash("Marca la casilla del compromiso de devolución.", "error")
        return redirect(url_for("ficha", libro_id=libro_id))

    with db.conectar() as con:
        libro = con.execute(
            "SELECT id, activo FROM libros WHERE id = ?", (libro_id,)
        ).fetchone()
        if not libro:
            flash("Ese libro no existe.", "error")
            return redirect(url_for("catalogo"))
        if not libro["activo"]:
            flash("Ese ejemplar está dado de baja.", "error")
            return redirect(url_for("ficha", libro_id=libro_id))
        if prestamo_activo_de(con, libro_id):
            flash("Ese ejemplar ya está prestado.", "error")
            return redirect(url_for("ficha", libro_id=libro_id))

    yo = estudiante_actual()
    if yo:
        if yo["bloqueado"]:
            flash("Tu cuenta está suspendida. Busca a la persona encargada.", "error")
            return redirect(url_for("ficha", libro_id=libro_id))
        with db.conectar() as con:
            problema = crear_prestamo(con, libro_id, yo["id"], "estudiante")
        if problema:
            flash(problema, "error")
        else:
            flash(
                f"Listo. El libro es tuyo hasta el {db.fecha_limite_default()}.",
                "ok",
            )
        return redirect(url_for("ficha", libro_id=libro_id))

    nombre = limpiar(request.form.get("nombre"), MAX["nombre"])
    destino = correo_valido(request.form.get("correo"))
    if not nombre or not destino:
        flash("Escribe tu nombre y un correo válido.", "error")
        return redirect(url_for("ficha", libro_id=libro_id))

    session["libro_pendiente"] = libro_id
    session["nombre_pendiente"] = nombre
    return enviar_codigo_a(destino, f"/libro/{libro_id}")


@app.route("/libro/<int:libro_id>/resena", methods=["POST"])
@limiter.limit("40 per hour")
def resena(libro_id):
    yo = estudiante_actual()
    if not yo:
        return redirect(url_for("acceso", siguiente=f"/libro/{libro_id}"))
    try:
        estrellas = int(request.form.get("estrellas", 0))
    except ValueError:
        estrellas = 0
    if estrellas < 1 or estrellas > 5:
        flash("Elige de 1 a 5 estrellas.", "error")
        return redirect(url_for("ficha", libro_id=libro_id))
    texto = (request.form.get("texto") or "").strip()[:1000] or None

    with db.conectar() as con:
        leyo = con.execute(
            "SELECT 1 FROM prestamos WHERE libro_id = ? AND estudiante_id = ?",
            (libro_id, yo["id"]),
        ).fetchone()
        if not leyo:
            flash("Solo puedes opinar de los libros que te has llevado.", "error")
            return redirect(url_for("ficha", libro_id=libro_id))
        existe = con.execute(
            "SELECT id FROM resenas WHERE libro_id = ? AND estudiante_id = ?",
            (libro_id, yo["id"]),
        ).fetchone()
        if existe:
            con.execute(
                "UPDATE resenas SET estrellas = ?, texto = ? WHERE id = ?",
                (estrellas, texto, existe["id"]),
            )
        else:
            con.execute(
                """INSERT INTO resenas (libro_id, estudiante_id, estrellas, texto)
                   VALUES (?,?,?,?)""",
                (libro_id, yo["id"], estrellas, texto),
            )
    flash("Gracias por tu reseña.", "ok")
    return redirect(url_for("ficha", libro_id=libro_id))


@app.route("/mis-prestamos")
def mis_prestamos():
    yo = estudiante_actual()
    if not yo:
        return redirect(url_for("acceso", siguiente="/mis-prestamos"))
    with db.conectar() as con:
        historial = con.execute(
            BASE_PRESTAMO + " WHERE p.estudiante_id = ? ORDER BY p.fecha_prestamo DESC",
            (yo["id"],),
        ).fetchall()
        # Libros que este estudiante ofreció para prestar. El vínculo es por
        # correo: al ofrecer un libro se crea un dueño con contacto = su correo.
        ofrecidos = con.execute(
            """
            SELECT l.id AS libro_id, l.codigo, l.titulo, l.autor, l.portada,
                   pa.estudiante AS prestado_a, pa.fecha_limite
            FROM libros l
            JOIN duenos d ON d.id = l.dueno_id
            LEFT JOIN (
                SELECT p.libro_id, e.nombre AS estudiante, p.fecha_limite
                FROM prestamos p
                JOIN estudiantes e ON e.id = p.estudiante_id
                WHERE p.fecha_devolucion IS NULL
            ) pa ON pa.libro_id = l.id
            WHERE d.contacto = ? AND l.activo = 1
            ORDER BY l.titulo
            """,
            (yo["correo"],),
        ).fetchall()
    return render_template(
        "mis_prestamos.html", historial=historial, ofrecidos=ofrecidos
    )


# ------------------------------------------------- acceso del estudiante (correo)


@app.route("/acceso")
def acceso():
    return render_template(
        "acceso.html",
        siguiente=destino_seguro(request.args.get("siguiente"), "/tomar"),
        paso=session.get("paso_correo") and "codigo" or "correo",
        correo_pendiente=session.get("correo_pendiente"),
        codigo_visible=session.pop("codigo_visible", None),
    )


@app.route("/acceso/enviar", methods=["POST"])
@limiter.limit("15 per hour; 5 per minute")
def acceso_enviar():
    siguiente = destino_seguro(request.form.get("siguiente"), "/tomar")
    destino = correo_valido(request.form.get("correo"))
    if not destino:
        flash("Escribe un correo válido.", "error")
        return redirect(url_for("acceso", siguiente=siguiente))
    return enviar_codigo_a(destino, siguiente)


def enviar_codigo_a(destino, siguiente):
    codigo = f"{secrets.randbelow(1000000):06d}"
    expira = (db.ahora_utc() + timedelta(minutes=db.MINUTOS_CODIGO)).isoformat()
    hace_una_hora = (db.ahora_utc() - timedelta(hours=1)).isoformat()

    with db.conectar() as con:
        recientes = con.execute(
            "SELECT COUNT(*) AS c FROM codigos WHERE correo = ? AND expira > ?",
            (destino, hace_una_hora),
        ).fetchone()["c"]
        if recientes >= 5:
            flash(
                "Ya pediste varios códigos. Espera un rato antes de intentar de nuevo.",
                "error",
            )
            return redirect(url_for("acceso", siguiente=siguiente))
        bloqueado = con.execute(
            "SELECT bloqueado FROM estudiantes WHERE correo = ?", (destino,)
        ).fetchone()
        if bloqueado and bloqueado["bloqueado"]:
            flash(
                "Esta cuenta está suspendida. Busca a la persona encargada de los libros.",
                "error",
            )
            return redirect(url_for("catalogo"))
        con.execute(
            "INSERT INTO codigos (correo, codigo, expira) VALUES (?,?,?)",
            (destino, generate_password_hash(codigo), expira),
        )

    session["paso_correo"] = True
    session["correo_pendiente"] = destino
    enviado = servicio_correo.enviar_codigo(destino, codigo, db.MINUTOS_CODIGO)
    if enviado:
        flash(f"Te enviamos un código a {destino}.", "ok")
    else:
        session["codigo_visible"] = codigo
        flash(
            "No se pudo enviar el correo (revisa la configuración del SMTP), "
            "así que el código se muestra aquí abajo en lugar de enviarse.",
            "error",
        )
    return redirect(url_for("acceso", siguiente=siguiente))


@app.route("/acceso/verificar", methods=["POST"])
@limiter.limit("30 per hour; 10 per minute")
def acceso_verificar():
    siguiente = destino_seguro(request.form.get("siguiente"), "/tomar")
    destino = session.get("correo_pendiente")
    tecleado = (request.form.get("codigo") or "").strip()[:12]
    nombre = limpiar(request.form.get("nombre"), MAX["nombre"])
    matricula = limpiar(request.form.get("matricula"), MAX["matricula"])

    if not destino:
        return redirect(url_for("acceso", siguiente=siguiente))

    with db.conectar() as con:
        fila = con.execute(
            """SELECT * FROM codigos
               WHERE correo = ? AND usado = 0 AND expira > ?
               ORDER BY id DESC LIMIT 1""",
            (destino, db.ahora_utc().isoformat()),
        ).fetchone()
        if not fila:
            flash("El código venció. Pide uno nuevo.", "error")
            return redirect(url_for("acceso", siguiente=siguiente))
        if fila["intentos"] >= 5:
            con.execute("UPDATE codigos SET usado = 1 WHERE id = ?", (fila["id"],))
            flash("Demasiados intentos. Pide un código nuevo.", "error")
            return redirect(url_for("acceso", siguiente=siguiente))
        if not check_password_hash(fila["codigo"], tecleado):
            con.execute(
                "UPDATE codigos SET intentos = intentos + 1 WHERE id = ?",
                (fila["id"],),
            )
            flash("El código no coincide.", "error")
            return redirect(url_for("acceso", siguiente=siguiente))

        con.execute("UPDATE codigos SET usado = 1 WHERE id = ?", (fila["id"],))
        nombre = nombre or session.get("nombre_pendiente")
        est = con.execute(
            "SELECT * FROM estudiantes WHERE correo = ?", (destino,)
        ).fetchone()
        if est:
            estudiante_id = est["id"]
            if nombre and not est["nombre"]:
                con.execute(
                    "UPDATE estudiantes SET nombre = ? WHERE id = ?",
                    (nombre, estudiante_id),
                )
        else:
            if not nombre:
                flash("Escribe tu nombre completo para terminar el registro.", "error")
                return redirect(url_for("acceso", siguiente=siguiente))
            estudiante_id = con.insertar(
                "INSERT INTO estudiantes (nombre, correo, matricula) VALUES (?,?,?)",
                (nombre, destino, matricula),
            )

    session.permanent = True
    session["estudiante_id"] = estudiante_id
    session.pop("paso_correo", None)
    session.pop("correo_pendiente", None)
    session.pop("nombre_pendiente", None)

    # Si venía a ofrecer un libro, se registra ahora que el correo está verificado.
    libro_ofrecido = session.pop("libro_ofrecido", None)
    if libro_ofrecido:
        with db.conectar() as con:
            libro_id, codigo = registrar_libro_ofrecido(
                con, libro_ofrecido, nombre or "Anónimo", destino
            )
        flash(
            f"Correo verificado. Tu libro quedó disponible con el código {codigo}.",
            "ok",
        )
        return redirect(url_for("ficha", libro_id=libro_id))

    # Si venía a llevarse un libro, se registra el préstamo de una vez.
    libro_pendiente = session.pop("libro_pendiente", None)
    if libro_pendiente:
        with db.conectar() as con:
            problema = crear_prestamo(con, libro_pendiente, estudiante_id, "estudiante")
        if problema:
            flash(problema, "error")
        else:
            flash(
                "Correo verificado y libro registrado a tu nombre. "
                f"Devuélvelo antes del {db.fecha_limite_default()}.",
                "ok",
            )
        return redirect(url_for("ficha", libro_id=libro_pendiente))

    flash("Listo, tu correo quedó verificado.", "ok")
    return redirect(siguiente)


@app.route("/salir")
def salir():
    for clave in (
        "estudiante_id",
        "paso_correo",
        "correo_pendiente",
        "nombre_pendiente",
        "libro_pendiente",
        "libro_ofrecido",
    ):
        session.pop(clave, None)
    flash("Cerraste tu sesión.", "ok")
    return redirect(url_for("catalogo"))


# ---------------------------------------------------------------- administración


@app.route("/admin/entrar", methods=["GET", "POST"])
@limiter.limit("10 per hour; 5 per minute", methods=["POST"])
def admin_entrar():
    siguiente = destino_seguro(request.values.get("siguiente"), "/admin")
    if request.method == "POST":
        if not CLAVE_ADMIN:
            flash(
                "La administración no tiene contraseña configurada (ADMIN_PASSWORD).",
                "error",
            )
        elif secrets.compare_digest(request.form.get("clave", ""), CLAVE_ADMIN):
            session.permanent = True
            session["admin"] = True
            flash("Entraste como encargado.", "ok")
            return redirect(siguiente)
        else:
            flash("Contraseña incorrecta.", "error")
    return render_template("admin_entrar.html", siguiente=siguiente)


@app.route("/admin/salir")
def admin_salir():
    session.pop("admin", None)
    flash("Saliste de la administración.", "ok")
    return redirect(url_for("catalogo"))


@app.route("/admin")
@solo_admin
def panel():
    with db.conectar() as con:
        activos = prestamos_activos(con)
        conteos = {
            "libros": con.execute(
                "SELECT COUNT(*) AS c FROM libros WHERE activo = 1"
            ).fetchone()["c"],
            "estudiantes": con.execute(
                "SELECT COUNT(*) AS c FROM estudiantes"
            ).fetchone()["c"],
            "duenos": con.execute("SELECT COUNT(*) AS c FROM duenos").fetchone()["c"],
        }
    hoy = date.today().isoformat()
    return render_template(
        "panel.html",
        activos=activos,
        vencidos=[p for p in activos if p["fecha_limite"] < hoy],
        por_vencer=[
            p
            for p in activos
            if 0 <= (db.dias_restantes(p["fecha_limite"]) or 99) <= db.DIAS_AVISO_PREVIO
        ],
        conteos=conteos,
        correo_listo=servicio_correo.configurado(),
        tareas_automaticas=bool(os.environ.get("TOKEN_TAREAS")),
    )


@app.route("/admin/escanear")
@solo_admin
def escanear():
    with db.conectar() as con:
        estudiantes_lista = con.execute(
            "SELECT * FROM estudiantes WHERE bloqueado = 0 ORDER BY nombre"
        ).fetchall()
    return render_template(
        "escanear.html",
        estudiantes=estudiantes_lista,
        fecha_limite=db.fecha_limite_default(),
    )


@app.route("/admin/libros")
@solo_admin
def libros():
    q = (request.args.get("q") or "").strip()
    estado = request.args.get("estado", "activos")
    sql = """
        SELECT l.*, d.nombre AS dueno,
               p.id AS prestamo_id, p.fecha_limite, e.nombre AS estudiante
        FROM libros l
        LEFT JOIN duenos d ON d.id = l.dueno_id
        LEFT JOIN prestamos p ON p.libro_id = l.id AND p.fecha_devolucion IS NULL
        LEFT JOIN estudiantes e ON e.id = p.estudiante_id
    """
    condiciones, params = [], []
    if estado == "activos":
        condiciones.append("l.activo = 1")
    elif estado == "baja":
        condiciones.append("l.activo = 0")
    if q:
        condiciones.append(
            """(l.titulo LIKE ? OR l.autor LIKE ? OR l.isbn LIKE ?
                OR l.codigo LIKE ? OR d.nombre LIKE ?)"""
        )
        params = [f"%{q}%"] * 5
    if condiciones:
        sql += " WHERE " + " AND ".join(condiciones)
    sql += " ORDER BY l.activo DESC, l.titulo"
    with db.conectar() as con:
        filas = con.execute(sql, params).fetchall()
        duenos_lista = con.execute("SELECT * FROM duenos ORDER BY nombre").fetchall()
    return render_template(
        "libros.html",
        libros=filas,
        duenos=duenos_lista,
        q=q,
        estado=estado,
        codigo_sugerido=db.siguiente_codigo(),
    )


@app.route("/admin/libros/nuevo", methods=["POST"])
@solo_admin
def libro_nuevo():
    f = request.form
    codigo = limpiar(f.get("codigo"), MAX["codigo"]) or db.siguiente_codigo()
    titulo = limpiar(f.get("titulo"), MAX["titulo"])
    if not titulo:
        flash("El título es obligatorio.", "error")
        return redirect(url_for("libros"))
    with db.conectar() as con:
        if con.execute("SELECT 1 FROM libros WHERE codigo = ?", (codigo,)).fetchone():
            flash(f"Ya existe un ejemplar con el código {codigo}.", "error")
            return redirect(url_for("libros"))
        con.execute(
            """INSERT INTO libros (codigo, titulo, autor, isbn, editorial, portada,
                                   dueno_id, notas)
               VALUES (?,?,?,?,?,?,?,?)""",
            (
                codigo,
                titulo,
                limpiar(f.get("autor"), MAX["autor"]),
                isbn_valido(f.get("isbn")),
                limpiar(f.get("editorial"), MAX["editorial"]),
                url_imagen_valida(f.get("portada")),
                id_entero(f.get("dueno_id")),
                limpiar(f.get("notas"), MAX["notas"]),
            ),
        )
    flash(f"Libro registrado con el código {codigo}.", "ok")
    return redirect(url_for("libros"))


@app.route("/admin/libros/<int:libro_id>")
@solo_admin
def libro_detalle(libro_id):
    with db.conectar() as con:
        libro = con.execute(
            """SELECT l.*, d.nombre AS dueno FROM libros l
               LEFT JOIN duenos d ON d.id = l.dueno_id WHERE l.id = ?""",
            (libro_id,),
        ).fetchone()
        if not libro:
            return redirect(url_for("libros"))
        historial = con.execute(
            BASE_PRESTAMO + " WHERE p.libro_id = ? ORDER BY p.fecha_prestamo DESC",
            (libro_id,),
        ).fetchall()
        estudiantes_lista = con.execute(
            "SELECT * FROM estudiantes WHERE bloqueado = 0 ORDER BY nombre"
        ).fetchall()
        duenos_lista = con.execute("SELECT * FROM duenos ORDER BY nombre").fetchall()
    activo = next((h for h in historial if h["fecha_devolucion"] is None), None)
    return render_template(
        "libro_detalle.html",
        libro=libro,
        historial=historial,
        activo=activo,
        estudiantes=estudiantes_lista,
        duenos=duenos_lista,
        fecha_limite=db.fecha_limite_default(),
    )


@app.route("/admin/libros/<int:libro_id>/editar", methods=["POST"])
@solo_admin
def libro_editar(libro_id):
    f = request.form
    titulo = limpiar(f.get("titulo"), MAX["titulo"])
    if not titulo:
        flash("El título es obligatorio.", "error")
        return redirect(url_for("libro_detalle", libro_id=libro_id))
    with db.conectar() as con:
        con.execute(
            """UPDATE libros SET titulo=?, autor=?, isbn=?, editorial=?, portada=?,
                                 dueno_id=?, notas=? WHERE id=?""",
            (
                titulo,
                limpiar(f.get("autor"), MAX["autor"]),
                isbn_valido(f.get("isbn")),
                limpiar(f.get("editorial"), MAX["editorial"]),
                url_imagen_valida(f.get("portada")),
                id_entero(f.get("dueno_id")),
                limpiar(f.get("notas"), MAX["notas"]),
                libro_id,
            ),
        )
    flash("Datos del libro actualizados.", "ok")
    return redirect(url_for("libro_detalle", libro_id=libro_id))


@app.route("/admin/libros/<int:libro_id>/eliminar", methods=["POST"])
@solo_admin
def libro_eliminar(libro_id):
    """Baja lógica: el ejemplar deja de aparecer en el catálogo y no se puede prestar."""
    with db.conectar() as con:
        libro = con.execute(
            "SELECT activo FROM libros WHERE id = ?", (libro_id,)
        ).fetchone()
        if not libro:
            flash("Ese ejemplar no existe.", "error")
            return redirect(url_for("libros"))
        if not libro["activo"]:
            flash("Este ejemplar ya estaba dado de baja.", "error")
            return redirect(url_for("libro_detalle", libro_id=libro_id))
        if prestamo_activo_de(con, libro_id):
            flash(
                "No se puede dar de baja mientras esté prestado. Registra la devolución primero.",
                "error",
            )
            return redirect(url_for("libro_detalle", libro_id=libro_id))
        con.execute("UPDATE libros SET activo = 0 WHERE id = ?", (libro_id,))
    flash(
        "Ejemplar dado de baja. Ya no aparece en el catálogo ni se puede prestar, "
        "pero el historial se conserva.",
        "ok",
    )
    return redirect(url_for("libros"))


@app.route("/admin/libros/<int:libro_id>/reactivar", methods=["POST"])
@solo_admin
def libro_reactivar(libro_id):
    with db.conectar() as con:
        libro = con.execute(
            "SELECT activo FROM libros WHERE id = ?", (libro_id,)
        ).fetchone()
        if not libro:
            flash("Ese ejemplar no existe.", "error")
            return redirect(url_for("libros"))
        if libro["activo"]:
            flash("Este ejemplar ya está activo.", "ok")
            return redirect(url_for("libro_detalle", libro_id=libro_id))
        con.execute("UPDATE libros SET activo = 1 WHERE id = ?", (libro_id,))
    flash("Ejemplar reactivado. Vuelve a aparecer en el catálogo.", "ok")
    return redirect(url_for("libro_detalle", libro_id=libro_id))


@app.route("/admin/duenos")
@solo_admin
def duenos():
    with db.conectar() as con:
        filas = con.execute(
            """SELECT d.*,
                      (SELECT COUNT(*) FROM libros l
                        WHERE l.dueno_id = d.id AND l.activo = 1) AS total,
                      (SELECT COUNT(*) FROM libros l
                        JOIN prestamos p ON p.libro_id = l.id
                                        AND p.fecha_devolucion IS NULL
                       WHERE l.dueno_id = d.id AND l.activo = 1) AS prestados
               FROM duenos d ORDER BY d.nombre"""
        ).fetchall()
    return render_template("duenos.html", duenos=filas)


@app.route("/admin/duenos/nuevo", methods=["POST"])
@solo_admin
def dueno_nuevo():
    f = request.form
    nombre = limpiar(f.get("nombre"), MAX["nombre"])
    if not nombre:
        flash("El nombre del dueño es obligatorio.", "error")
        return redirect(url_for("duenos"))
    with db.conectar() as con:
        con.execute(
            "INSERT INTO duenos (nombre, contacto, notas) VALUES (?,?,?)",
            (
                nombre,
                limpiar(f.get("contacto"), MAX["contacto"]),
                limpiar(f.get("notas"), MAX["notas"]),
            ),
        )
    flash("Dueño registrado.", "ok")
    return redirect(url_for("duenos"))


@app.route("/admin/duenos/<int:dueno_id>")
@solo_admin
def dueno_detalle(dueno_id):
    with db.conectar() as con:
        dueno = con.execute("SELECT * FROM duenos WHERE id = ?", (dueno_id,)).fetchone()
        if not dueno:
            return redirect(url_for("duenos"))
        libros_dueno = con.execute(
            """SELECT l.*, p.fecha_limite, e.nombre AS estudiante
               FROM libros l
               LEFT JOIN prestamos p ON p.libro_id = l.id
                                    AND p.fecha_devolucion IS NULL
               LEFT JOIN estudiantes e ON e.id = p.estudiante_id
               WHERE l.dueno_id = ? ORDER BY l.titulo""",
            (dueno_id,),
        ).fetchall()
    return render_template("dueno_detalle.html", dueno=dueno, libros=libros_dueno)


@app.route("/admin/estudiantes")
@solo_admin
def estudiantes():
    with db.conectar() as con:
        filas = con.execute(
            """SELECT e.*,
                      (SELECT COUNT(*) FROM prestamos p
                        WHERE p.estudiante_id = e.id
                          AND p.fecha_devolucion IS NULL) AS activos,
                      (SELECT COUNT(*) FROM prestamos p
                        WHERE p.estudiante_id = e.id) AS total
               FROM estudiantes e ORDER BY e.nombre"""
        ).fetchall()
    return render_template("estudiantes.html", estudiantes=filas)


@app.route("/admin/estudiantes/nuevo", methods=["POST"])
@solo_admin
def estudiante_nuevo():
    f = request.form
    nombre = limpiar(f.get("nombre"), MAX["nombre"])
    if not nombre:
        flash("El nombre del estudiante es obligatorio.", "error")
        return redirect(url_for("estudiantes"))
    destino = correo_valido(f.get("correo")) if limpiar(f.get("correo")) else None
    with db.conectar() as con:
        if destino and con.execute(
            "SELECT 1 FROM estudiantes WHERE correo = ?", (destino,)
        ).fetchone():
            flash("Ya hay un estudiante con ese correo.", "error")
            return redirect(url_for("estudiantes"))
        con.execute(
            """INSERT INTO estudiantes (nombre, correo, matricula, contacto, notas)
               VALUES (?,?,?,?,?)""",
            (
                nombre,
                destino,
                limpiar(f.get("matricula"), MAX["matricula"]),
                limpiar(f.get("contacto"), MAX["contacto"]),
                limpiar(f.get("notas"), MAX["notas"]),
            ),
        )
    flash("Estudiante registrado.", "ok")
    return redirect(url_for("estudiantes"))


@app.route("/admin/estudiantes/<int:estudiante_id>")
@solo_admin
def estudiante_detalle(estudiante_id):
    with db.conectar() as con:
        est = con.execute(
            "SELECT * FROM estudiantes WHERE id = ?", (estudiante_id,)
        ).fetchone()
        if not est:
            return redirect(url_for("estudiantes"))
        historial = con.execute(
            BASE_PRESTAMO + " WHERE p.estudiante_id = ? ORDER BY p.fecha_prestamo DESC",
            (estudiante_id,),
        ).fetchall()
    return render_template(
        "estudiante_detalle.html", estudiante=est, historial=historial
    )


@app.route("/admin/estudiantes/<int:estudiante_id>/bloquear", methods=["POST"])
@solo_admin
def estudiante_bloquear(estudiante_id):
    with db.conectar() as con:
        est = con.execute(
            "SELECT bloqueado FROM estudiantes WHERE id = ?", (estudiante_id,)
        ).fetchone()
        nuevo = 0 if est and est["bloqueado"] else 1
        con.execute(
            "UPDATE estudiantes SET bloqueado = ? WHERE id = ?", (nuevo, estudiante_id)
        )
    flash("Cuenta suspendida." if nuevo else "Cuenta reactivada.", "ok")
    return redirect(url_for("estudiante_detalle", estudiante_id=estudiante_id))


@app.route("/admin/prestamos")
@solo_admin
def prestamos():
    filtro = request.args.get("filtro", "activos")
    hoy = date.today().isoformat()
    where, params = {
        "activos": (" WHERE p.fecha_devolucion IS NULL", []),
        "vencidos": (
            " WHERE p.fecha_devolucion IS NULL AND p.fecha_limite < ?",
            [hoy],
        ),
        "devueltos": (" WHERE p.fecha_devolucion IS NOT NULL", []),
        "todos": ("", []),
    }.get(filtro, (" WHERE p.fecha_devolucion IS NULL", []))
    with db.conectar() as con:
        filas = con.execute(
            BASE_PRESTAMO + where + " ORDER BY p.fecha_prestamo DESC, p.id DESC",
            params,
        ).fetchall()
    return render_template("prestamos.html", prestamos=filas, filtro=filtro)


@app.route("/admin/prestamos/nuevo", methods=["POST"])
@solo_admin
def prestamo_nuevo():
    f = request.form
    libro_id = id_entero(f.get("libro_id"))
    estudiante_id = id_entero(f.get("estudiante_id"))
    if not libro_id or not estudiante_id:
        flash("Faltan el libro o el estudiante.", "error")
        return redirect(url_for("prestamos"))
    with db.conectar() as con:
        problema = crear_prestamo(
            con,
            libro_id,
            estudiante_id,
            "encargado",
            limpiar(f.get("fecha_limite")) or db.fecha_limite_default(),
            limpiar(f.get("notas"), MAX["notas"]),
        )
    if problema:
        flash(problema, "error")
        return redirect(url_for("libro_detalle", libro_id=libro_id))
    flash("Préstamo registrado.", "ok")
    return redirect(url_for("libro_detalle", libro_id=libro_id))


@app.route("/prestamos/<int:prestamo_id>/devolver", methods=["POST"])
def prestamo_devolver(prestamo_id):
    yo = estudiante_actual()
    with db.conectar() as con:
        prestamo = con.execute(
            "SELECT * FROM prestamos WHERE id = ?", (prestamo_id,)
        ).fetchone()
        if not prestamo:
            flash("Ese préstamo no existe.", "error")
            return redirect(url_for("catalogo"))
        propio = yo and prestamo["estudiante_id"] == yo["id"]
        if not es_admin() and not propio:
            flash("Solo puedes devolver los libros que tú tomaste.", "error")
            return redirect(url_for("catalogo"))
        fecha = date.today().isoformat()
        if es_admin():
            fecha = limpiar(request.form.get("fecha_devolucion")) or fecha
        con.execute(
            "UPDATE prestamos SET fecha_devolucion = ? WHERE id = ? AND fecha_devolucion IS NULL",
            (fecha, prestamo_id),
        )
    flash("Devolución registrada.", "ok")
    destino = request.form.get("volver_a")
    if destino:
        seguro = destino_seguro(destino, "")
        if seguro:
            return redirect(seguro)
    return redirect(url_for("prestamos") if es_admin() else url_for("mis_prestamos"))


@app.route("/admin/etiquetas")
@solo_admin
def etiquetas():
    ids = request.args.getlist("id")
    with db.conectar() as con:
        if ids:
            marcas = ",".join("?" * len(ids))
            filas = con.execute(
                f"""SELECT l.*, d.nombre AS dueno FROM libros l
                    LEFT JOIN duenos d ON d.id = l.dueno_id
                    WHERE l.id IN ({marcas}) AND l.activo = 1 ORDER BY l.titulo""",
                ids,
            ).fetchall()
        else:
            filas = con.execute(
                """SELECT l.*, d.nombre AS dueno FROM libros l
                   LEFT JOIN duenos d ON d.id = l.dueno_id
                   WHERE l.activo = 1 ORDER BY l.titulo"""
            ).fetchall()
    return render_template("etiquetas.html", libros=filas)


@app.route("/qr/<codigo>.png")
@limiter.limit("120 per minute")
def qr(codigo):
    if len(codigo) > 64:
        return "Código demasiado largo", 400
    img = qrcode.make(codigo, box_size=8, border=1)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)
    return send_file(buf, mimetype="image/png")


@app.route("/admin/exportar.csv")
@solo_admin
def exportar():
    with db.conectar() as con:
        filas = con.execute(
            BASE_PRESTAMO + " ORDER BY p.fecha_prestamo DESC"
        ).fetchall()
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(
        [
            "Código",
            "Título",
            "Autor",
            "Dueño",
            "Estudiante",
            "Correo",
            "Matrícula",
            "Préstamo",
            "Fecha límite",
            "Devolución",
            "Registrado por",
            "Notas",
        ]
    )
    for p in filas:
        w.writerow(
            [
                p["codigo"],
                p["titulo"],
                p["autor"] or "",
                p["dueno"] or "",
                p["estudiante"],
                p["correo"] or "",
                p["matricula"] or "",
                p["fecha_prestamo"],
                p["fecha_limite"],
                p["fecha_devolucion"] or "",
                p["registrado_por"],
                p["notas"] or "",
            ]
        )
    datos = io.BytesIO(buf.getvalue().encode("utf-8-sig"))
    return send_file(
        datos, mimetype="text/csv", as_attachment=True, download_name="prestamos.csv"
    )


# ---------------------------------------------------------------- recordatorios


def clase_de_recordatorio(dias):
    """Qué aviso toca según los días que faltan, o None si no toca ninguno."""
    if dias is None:
        return None
    if dias < 0:
        # Ya venció: se insiste cada semana, y cada insistencia es un aviso distinto.
        semana = (abs(dias) - 1) // db.DIAS_ENTRE_INSISTENCIAS
        return f"atraso-{semana}"
    if dias == 0:
        return "hoy"
    if dias <= db.DIAS_AVISO_PREVIO:
        return "previo"
    return None


def mandar_recordatorios():
    """Avisa por correo de los préstamos por vencer, vencidos hoy y atrasados."""
    enlace = url_for("mis_prestamos", _external=True)
    enviados, saltados, sin_correo = 0, 0, 0

    with db.conectar() as con:
        activos = prestamos_activos(con)
        for p in activos:
            dias = db.dias_restantes(p["fecha_limite"])
            clase = clase_de_recordatorio(dias)
            if not clase:
                continue
            if not p["correo"]:
                sin_correo += 1
                continue
            ya = con.execute(
                "SELECT 1 FROM recordatorios WHERE prestamo_id = ? AND clase = ?",
                (p["id"], clase),
            ).fetchone()
            if ya:
                saltados += 1
                continue
            servicio_correo.enviar_recordatorio(
                p["correo"],
                p["estudiante"],
                p["titulo"],
                p["fecha_limite"],
                dias,
                NOMBRE_SITIO,
                enlace,
            )
            con.execute(
                "INSERT INTO recordatorios (prestamo_id, clase) VALUES (?,?)",
                (p["id"], clase),
            )
            enviados += 1

    return {
        "enviados": enviados,
        "ya_avisados": saltados,
        "sin_correo": sin_correo,
        "prestamos_activos": len(activos),
        "correo_configurado": servicio_correo.configurado(),
    }


@app.route("/tareas/recordatorios", methods=["GET", "POST"])
def tarea_recordatorios():
    """La llama un servicio de cron una vez al día, o el encargado a mano."""
    token = os.environ.get("TOKEN_TAREAS", "")
    # El token puede venir por cabecera (no queda en los logs) o por parámetro.
    clave = request.headers.get("X-Token", "") or request.values.get("clave", "")
    autorizado = es_admin() or (token and secrets.compare_digest(clave, token))
    if not autorizado:
        return jsonify({"ok": False, "error": "No autorizado."}), 401

    resumen = mandar_recordatorios()
    if request.method == "POST" and es_admin():
        flash(
            f"Recordatorios enviados: {resumen['enviados']}. "
            f"Ya avisados antes: {resumen['ya_avisados']}.",
            "ok",
        )
        return redirect(url_for("panel"))
    return jsonify({"ok": True, **resumen})


# ---------------------------------------------------------------- API del escáner


@app.route("/api/buscar")
@limiter.limit("120 per minute")
def api_buscar():
    """Busca un ejemplar por código interno (QR) o por ISBN (código de barras).

    El público ve solo si está disponible; el encargado ve además quién lo tiene.
    """
    codigo = (request.args.get("codigo") or "").strip()
    if not codigo or len(codigo) > 64:
        return jsonify({"encontrado": False, "codigo": codigo, "libros": []})
    solo_digitos = "".join(c for c in codigo if c.isdigit())
    yo = estudiante_actual()
    solo_activos = "" if es_admin() else " AND l.activo = 1"
    with db.conectar() as con:
        filas = con.execute(
            f"""SELECT l.*, d.nombre AS dueno FROM libros l
               LEFT JOIN duenos d ON d.id = l.dueno_id
               WHERE (l.codigo = ? OR l.isbn = ? OR l.isbn = ?){solo_activos}""",
            (codigo, codigo, solo_digitos),
        ).fetchall()
        resultado = []
        for libro in filas:
            activo_prestamo = prestamo_activo_de(con, libro["id"])
            prestamo = None
            if activo_prestamo:
                mio = bool(yo) and activo_prestamo["estudiante_id"] == yo["id"]
                prestamo = {
                    "id": activo_prestamo["id"] if (es_admin() or mio) else None,
                    "fecha_prestamo": activo_prestamo["fecha_prestamo"],
                    "fecha_limite": activo_prestamo["fecha_limite"],
                    "vencido": activo_prestamo["fecha_limite"] < date.today().isoformat(),
                    "dias": db.dias_restantes(activo_prestamo["fecha_limite"]),
                    "mio": mio,
                    "estudiante": activo_prestamo["estudiante"],
                }
            resultado.append(
                {
                    "id": libro["id"],
                    "codigo": libro["codigo"],
                    "titulo": libro["titulo"],
                    "autor": libro["autor"],
                    "isbn": libro["isbn"],
                    "portada": libro["portada"],
                    "dueno": libro["dueno"],
                    "ficha": url_for("ficha", libro_id=libro["id"]),
                    "baja": not libro["activo"],
                    "prestamo": prestamo,
                }
            )
    return jsonify(
        {
            "encontrado": bool(resultado),
            "codigo": codigo,
            "libros": resultado,
            "verificado": bool(yo),
            "admin": es_admin(),
        }
    )


@app.route("/api/prestar", methods=["POST"])
@limiter.limit("60 per hour; 20 per minute")
def api_prestar():
    datos = request.get_json(silent=True) or {}
    libro_id = id_entero(datos.get("libro_id"))
    if not libro_id:
        return jsonify({"ok": False, "error": "Falta el libro."}), 400

    yo = estudiante_actual()
    if es_admin():
        estudiante_id = id_entero(datos.get("estudiante_id"))
        if not estudiante_id:
            return jsonify({"ok": False, "error": "Falta el estudiante."}), 400
        registrado_por = "encargado"
    else:
        if not yo:
            return (
                jsonify(
                    {
                        "ok": False,
                        "error": "Verifica tu correo para poder llevarte un libro.",
                        "necesita_acceso": True,
                    }
                ),
                401,
            )
        if yo["bloqueado"]:
            return jsonify({"ok": False, "error": "Tu cuenta está suspendida."}), 403
        if not datos.get("compromiso"):
            return (
                jsonify(
                    {
                        "ok": False,
                        "error": "Marca el compromiso de devolución para continuar.",
                    }
                ),
                400,
            )
        estudiante_id = yo["id"]
        registrado_por = "estudiante"

    fecha_limite = db.fecha_limite_default()
    if es_admin() and datos.get("fecha_limite"):
        fecha_limite = datos["fecha_limite"]

    with db.conectar() as con:
        problema = crear_prestamo(
            con, libro_id, estudiante_id, registrado_por, fecha_limite
        )
    if problema:
        return jsonify({"ok": False, "error": problema}), 409
    return jsonify({"ok": True, "fecha_limite": fecha_limite})


@app.route("/api/devolver", methods=["POST"])
@limiter.limit("60 per hour; 20 per minute")
def api_devolver():
    datos = request.get_json(silent=True) or {}
    prestamo_id = id_entero(datos.get("prestamo_id"))
    if not prestamo_id:
        return jsonify({"ok": False, "error": "Falta el préstamo."}), 400
    yo = estudiante_actual()
    with db.conectar() as con:
        prestamo = con.execute(
            "SELECT * FROM prestamos WHERE id = ?", (prestamo_id,)
        ).fetchone()
        if not prestamo:
            return jsonify({"ok": False, "error": "Ese préstamo no existe."}), 404
        propio = bool(yo) and prestamo["estudiante_id"] == yo["id"]
        if not es_admin() and not propio:
            return (
                jsonify(
                    {"ok": False, "error": "Solo puedes devolver los libros que tomaste."}
                ),
                403,
            )
        con.execute(
            "UPDATE prestamos SET fecha_devolucion = ? WHERE id = ? AND fecha_devolucion IS NULL",
            (date.today().isoformat(), prestamo_id),
        )
    return jsonify({"ok": True})


@app.route("/api/libro", methods=["POST"])
@solo_admin
def api_libro():
    """Registra un ejemplar nuevo desde el escáner."""
    datos = request.get_json(silent=True) or {}
    titulo = limpiar(datos.get("titulo"), MAX["titulo"])
    if not titulo:
        return jsonify({"ok": False, "error": "Falta el título."}), 400
    codigo = limpiar(datos.get("codigo"), MAX["codigo"]) or db.siguiente_codigo()
    with db.conectar() as con:
        if con.execute("SELECT 1 FROM libros WHERE codigo = ?", (codigo,)).fetchone():
            codigo = db.siguiente_codigo()
        libro_id = con.insertar(
            """INSERT INTO libros (codigo, titulo, autor, isbn, editorial, portada,
                                   dueno_id, notas)
               VALUES (?,?,?,?,?,?,?,?)""",
            (
                codigo,
                titulo,
                limpiar(datos.get("autor"), MAX["autor"]),
                isbn_valido(datos.get("isbn")),
                limpiar(datos.get("editorial"), MAX["editorial"]),
                url_imagen_valida(datos.get("portada")),
                id_entero(datos.get("dueno_id")),
                limpiar(datos.get("notas"), MAX["notas"]),
            ),
        )
    return jsonify({"ok": True, "libro_id": libro_id, "codigo": codigo})


@app.route("/api/duenos")
@solo_admin
def api_duenos():
    with db.conectar() as con:
        filas = con.execute("SELECT id, nombre FROM duenos ORDER BY nombre").fetchall()
    return jsonify([dict(f) for f in filas])


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Control de préstamo de libros")
    # 5050 y no 5000: en macOS el 5000 lo usa el receptor de AirPlay.
    parser.add_argument("--puerto", type=int, default=int(os.environ.get("PORT", 5050)))
    parser.add_argument(
        "--https",
        action="store_true",
        help="Certificado temporal, para usar la cámara del celular en red local",
    )
    args = parser.parse_args()

    app.run(
        host="0.0.0.0",
        port=args.puerto,
        debug=bool(os.environ.get("DEPURAR")),
        ssl_context="adhoc" if args.https else None,
    )
