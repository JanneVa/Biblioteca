"""Acceso a la base de datos.

En internet usa Postgres (variable de entorno DATABASE_URL). En tu computadora,
si esa variable no existe, usa un archivo SQLite local para que puedas probar
sin instalar nada.
"""

import os
import sqlite3
from datetime import date, datetime, timedelta, timezone

RUTA_SQLITE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "biblioteca.db")

# Prefijo de los códigos de ejemplar, tipo IIMAS-0001
PREFIJO_CODIGO = "IIMAS"

# Días que dura un préstamo por defecto
DIAS_PRESTAMO = 30
# Cuántos libros puede tener un estudiante al mismo tiempo
LIMITE_PRESTAMOS = 1
# Minutos que vale el código que se envía por correo
MINUTOS_CODIGO = 20
# Cuántos días antes del vencimiento se manda el primer recordatorio
DIAS_AVISO_PREVIO = 3
# Cada cuántos días se insiste cuando un libro ya está vencido
DIAS_ENTRE_INSISTENCIAS = 7

TEXTO_COMPROMISO = (
    "Me comprometo a cuidar el libro y a devolverlo a más tardar en "
    f"{DIAS_PRESTAMO} días."
)


def url_postgres():
    url = os.environ.get("DATABASE_URL", "").strip()
    if url.startswith("postgres://"):
        url = url.replace("postgres://", "postgresql://", 1)
    return url or None


USA_POSTGRES = bool(url_postgres())


ESQUEMA_SQLITE = """
CREATE TABLE IF NOT EXISTS duenos (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    nombre   TEXT NOT NULL,
    contacto TEXT,
    notas    TEXT
);
CREATE TABLE IF NOT EXISTS estudiantes (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    nombre    TEXT NOT NULL,
    correo    TEXT UNIQUE,
    matricula TEXT,
    contacto  TEXT,
    notas     TEXT,
    bloqueado INTEGER NOT NULL DEFAULT 0,
    creado    TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS libros (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    codigo    TEXT NOT NULL UNIQUE,
    titulo    TEXT NOT NULL,
    autor     TEXT,
    isbn      TEXT,
    editorial TEXT,
    portada   TEXT,
    dueno_id  INTEGER REFERENCES duenos(id),
    notas     TEXT,
    activo    INTEGER NOT NULL DEFAULT 1,
    creado    TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS prestamos (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    libro_id         INTEGER NOT NULL REFERENCES libros(id),
    estudiante_id    INTEGER NOT NULL REFERENCES estudiantes(id),
    fecha_prestamo   TEXT NOT NULL,
    fecha_limite     TEXT NOT NULL,
    fecha_devolucion TEXT,
    registrado_por   TEXT NOT NULL DEFAULT 'estudiante',
    compromiso       INTEGER NOT NULL DEFAULT 0,
    notas            TEXT
);
CREATE TABLE IF NOT EXISTS resenas (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    libro_id      INTEGER NOT NULL REFERENCES libros(id),
    estudiante_id INTEGER NOT NULL REFERENCES estudiantes(id),
    estrellas     INTEGER NOT NULL,
    texto         TEXT,
    creado        TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (libro_id, estudiante_id)
);
CREATE TABLE IF NOT EXISTS recordatorios (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    prestamo_id INTEGER NOT NULL REFERENCES prestamos(id),
    clase       TEXT NOT NULL,
    enviado     TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (prestamo_id, clase)
);
CREATE TABLE IF NOT EXISTS codigos (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    correo   TEXT NOT NULL,
    codigo   TEXT NOT NULL,
    expira   TEXT NOT NULL,
    usado    INTEGER NOT NULL DEFAULT 0,
    intentos INTEGER NOT NULL DEFAULT 0,
    creado   TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""

ESQUEMA_POSTGRES = """
CREATE TABLE IF NOT EXISTS duenos (
    id       SERIAL PRIMARY KEY,
    nombre   TEXT NOT NULL,
    contacto TEXT,
    notas    TEXT
);
CREATE TABLE IF NOT EXISTS estudiantes (
    id        SERIAL PRIMARY KEY,
    nombre    TEXT NOT NULL,
    correo    TEXT UNIQUE,
    matricula TEXT,
    contacto  TEXT,
    notas     TEXT,
    bloqueado INTEGER NOT NULL DEFAULT 0,
    creado    TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE TABLE IF NOT EXISTS libros (
    id        SERIAL PRIMARY KEY,
    codigo    TEXT NOT NULL UNIQUE,
    titulo    TEXT NOT NULL,
    autor     TEXT,
    isbn      TEXT,
    editorial TEXT,
    portada   TEXT,
    dueno_id  INTEGER REFERENCES duenos(id),
    notas     TEXT,
    activo    INTEGER NOT NULL DEFAULT 1,
    creado    TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE TABLE IF NOT EXISTS prestamos (
    id               SERIAL PRIMARY KEY,
    libro_id         INTEGER NOT NULL REFERENCES libros(id),
    estudiante_id    INTEGER NOT NULL REFERENCES estudiantes(id),
    fecha_prestamo   TEXT NOT NULL,
    fecha_limite     TEXT NOT NULL,
    fecha_devolucion TEXT,
    registrado_por   TEXT NOT NULL DEFAULT 'estudiante',
    compromiso       INTEGER NOT NULL DEFAULT 0,
    notas            TEXT
);
CREATE TABLE IF NOT EXISTS resenas (
    id            SERIAL PRIMARY KEY,
    libro_id      INTEGER NOT NULL REFERENCES libros(id),
    estudiante_id INTEGER NOT NULL REFERENCES estudiantes(id),
    estrellas     INTEGER NOT NULL,
    texto         TEXT,
    creado        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (libro_id, estudiante_id)
);
CREATE TABLE IF NOT EXISTS recordatorios (
    id          SERIAL PRIMARY KEY,
    prestamo_id INTEGER NOT NULL REFERENCES prestamos(id),
    clase       TEXT NOT NULL,
    enviado     TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (prestamo_id, clase)
);
CREATE TABLE IF NOT EXISTS codigos (
    id       SERIAL PRIMARY KEY,
    correo   TEXT NOT NULL,
    codigo   TEXT NOT NULL,
    expira   TEXT NOT NULL,
    usado    INTEGER NOT NULL DEFAULT 0,
    intentos INTEGER NOT NULL DEFAULT 0,
    creado   TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
"""

INDICES = """
CREATE INDEX IF NOT EXISTS idx_prestamos_libro ON prestamos(libro_id);
CREATE INDEX IF NOT EXISTS idx_prestamos_activos ON prestamos(fecha_devolucion);
CREATE INDEX IF NOT EXISTS idx_libros_isbn ON libros(isbn);
CREATE INDEX IF NOT EXISTS idx_codigos_correo ON codigos(correo);
CREATE INDEX IF NOT EXISTS idx_resenas_libro ON resenas(libro_id);
"""


class Conexion:
    """Envoltura que deja escribir el mismo SQL para SQLite y Postgres.

    Las consultas se escriben siempre con ? y aquí se traducen a %s cuando hace
    falta, para no duplicar cada consulta de la aplicación.
    """

    def __init__(self):
        if USA_POSTGRES:
            import psycopg
            from psycopg.rows import dict_row

            self.cruda = psycopg.connect(url_postgres(), row_factory=dict_row)
        else:
            self.cruda = sqlite3.connect(RUTA_SQLITE)
            self.cruda.row_factory = sqlite3.Row
            self.cruda.execute("PRAGMA foreign_keys = ON")

    def execute(self, sql, parametros=()):
        if USA_POSTGRES:
            sql = sql.replace("?", "%s")
            cur = self.cruda.cursor()
            cur.execute(sql, tuple(parametros))
            return cur
        return self.cruda.execute(sql, tuple(parametros))

    def insertar(self, sql, parametros=()):
        """INSERT que devuelve el id de la fila creada."""
        if USA_POSTGRES:
            cur = self.execute(sql + " RETURNING id", parametros)
            return cur.fetchone()["id"]
        return self.execute(sql, parametros).lastrowid

    def ejecutar_guion(self, guion):
        if USA_POSTGRES:
            cur = self.cruda.cursor()
            cur.execute(guion)
        else:
            self.cruda.executescript(guion)

    def commit(self):
        self.cruda.commit()

    def close(self):
        self.cruda.close()

    def __enter__(self):
        return self

    def __exit__(self, tipo, valor, rastro):
        if tipo is None:
            self.cruda.commit()
        else:
            self.cruda.rollback()
        self.cruda.close()
        return False


def conectar():
    return Conexion()


def inicializar():
    with conectar() as con:
        con.ejecutar_guion(ESQUEMA_POSTGRES if USA_POSTGRES else ESQUEMA_SQLITE)
        con.ejecutar_guion(INDICES)
        _migrar_activo(con)


def _migrar_activo(con):
    """Añade la columna activo en bases de datos creadas antes de la baja lógica."""
    if USA_POSTGRES:
        con.execute(
            "ALTER TABLE libros ADD COLUMN IF NOT EXISTS activo INTEGER NOT NULL DEFAULT 1"
        )
    else:
        columnas = con.execute("PRAGMA table_info(libros)").fetchall()
        if not any(c["name"] == "activo" for c in columnas):
            con.execute(
                "ALTER TABLE libros ADD COLUMN activo INTEGER NOT NULL DEFAULT 1"
            )


def siguiente_codigo():
    """Genera el siguiente código interno de ejemplar, tipo IIMAS-0007."""
    patron = f"{PREFIJO_CODIGO}-%"
    with conectar() as con:
        fila = con.execute(
            f"SELECT codigo FROM libros WHERE codigo LIKE ? ORDER BY id DESC LIMIT 1",
            (patron,),
        ).fetchone()
    ultimo = 0
    if fila:
        try:
            ultimo = int(fila["codigo"].split("-")[-1])
        except ValueError:
            ultimo = 0
    return f"{PREFIJO_CODIGO}-{ultimo + 1:04d}"


def fecha_limite_default(desde=None):
    desde = desde or date.today()
    return (desde + timedelta(days=DIAS_PRESTAMO)).isoformat()


def ahora_utc():
    return datetime.now(timezone.utc)


def dias_restantes(fecha_limite):
    """Días que faltan para devolver. Negativo si ya se pasó la fecha."""
    if not fecha_limite:
        return None
    try:
        limite = date.fromisoformat(fecha_limite)
    except ValueError:
        return None
    return (limite - date.today()).days
