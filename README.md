# Libros IIMAS — préstamo de libros en línea

Sitio para prestar libros a estudiantes. La pantalla de entrada tiene tres
acciones grandes y claras:

- **Prestar un libro**: cualquiera que tenga un libro puede ofrecerlo. Registra
  sus datos y los del libro (con el ISBN se llenan solos el título, el autor y la
  portada) y el ejemplar queda disponible para la comunidad.
- **Tomar un libro**: muestra el catálogo de lo disponible; se elige uno, se
  llena un formulario corto —nombre, correo y el compromiso de devolverlo en 30
  días— y el libro queda a su nombre. También se puede escanear el QR del libro.
- **Devolver un libro**: en un par de clics se marca como devuelto.

El correo se verifica una sola vez con un código de 6 dígitos, tanto para prestar
como para tomar. Todos pueden ver quién está leyendo cada libro, cuántos días
faltan y las reseñas con estrellas que dejan los lectores.

Además hay una cara de **encargados**: con una contraseña compartida se da de alta
libros y dueños, se ve quién tiene qué, se imprimen etiquetas QR y se exporta
todo a Excel.

## Probarlo en tu computadora

Doble clic en `iniciar.command`. Usa un archivo local `biblioteca.db` y la
contraseña de encargado es `pruebas`. Nada de esto afecta al sitio publicado.

## Publicarlo en internet

Son tres pasos. Necesitas una cuenta en Neon (base de datos) y otra en Render
(el servidor); ambas tienen plan gratuito suficiente.

### 1. Base de datos en Neon

1. Entra a [neon.com](https://neon.com) y crea un proyecto.
2. Copia la cadena de conexión que empieza con `postgresql://`.

Es importante que la base esté en Neon y no en el disco de Render: el plan
gratuito de Render borra el disco en cada reinicio, y con él se iría el
historial de préstamos.

### 2. Correo saliente

Los códigos de verificación se envían por SMTP. Con Gmail:

1. Activa la verificación en dos pasos de la cuenta.
2. Crea una **contraseña de aplicación** (16 letras) en la configuración de
   seguridad de Google.
3. Usa esa contraseña en `SMTP_PASSWORD`, no la de tu cuenta.

Si no configuras el correo el sistema sigue funcionando, pero muestra el código
en pantalla en lugar de enviarlo, y entonces cualquiera podría registrarse con
un correo que no es suyo. El panel del encargado te avisa mientras siga así.

### 3. Servidor en Render

1. Sube esta carpeta a un repositorio de GitHub.
2. En [render.com](https://render.com) elige *New → Web Service* y conecta el
   repositorio. El archivo `render.yaml` ya trae la configuración.
3. En *Environment* pega estas variables (los nombres están en `.env.ejemplo`):

| Variable | Qué poner |
| --- | --- |
| `DATABASE_URL` | La cadena de Neon |
| `ADMIN_PASSWORD` | La contraseña que compartirás con los encargados |
| `SECRET_KEY` | Render la genera sola |
| `TOKEN_TAREAS` | Render la genera sola; la usa el cron de recordatorios |
| `COOKIES_SEGURAS` | `1` |
| `NOMBRE_SITIO` | Cómo quieres que se llame el sitio |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM` | Datos del correo |

Render te da una dirección `https://…onrender.com` con certificado válido, así
que la cámara del celular funciona sin advertencias. Las tablas se crean solas
la primera vez que arranca.

Un detalle del plan gratuito de Render: el servidor se duerme si nadie lo usa
en 15 minutos, y la primera visita después tarda unos 30 segundos en responder.
Si eso molesta, el plan de 7 USD al mes lo mantiene despierto.

### 4. Recordatorios automáticos (opcional pero muy útil)

El sistema avisa por correo 3 días antes de la fecha de entrega, el día que
vence, y luego una vez por semana mientras el libro siga afuera. Nunca repite el
mismo aviso, aunque la tarea se ejecute varias veces al día.

Para que se envíen solos hace falta algo que "toque el timbre" una vez al día.
Los cron jobs de Render son de paga, así que lo más sencillo es un servicio
gratuito como [cron-job.org](https://cron-job.org):

1. Copia el valor de `TOKEN_TAREAS` desde Render.
2. Crea un trabajo que visite esta dirección una vez al día, por ejemplo a las
   9 de la mañana:

   ```
   https://tu-sitio.onrender.com/tareas/recordatorios?clave=EL_TOKEN
   ```

Sin ese cron todo funciona igual, solo que los recordatorios se mandan cuando
aprietas *Enviar ahora* en el panel del encargado.

## QR o código de barras: los dos

- **Código de barras (ISBN)**: el que ya viene impreso. Sirve para dar de alta
  un libro rápido, porque el sistema baja solo el título, el autor y la portada
  desde Open Library.
- **Etiqueta QR propia**: el ISBN identifica la *edición*, no el *ejemplar*. Si
  dos personas prestan el mismo título, el ISBN no los distingue. Por eso cada
  ejemplar recibe un código interno tipo `IIMAS-0001`. En *Libros → Etiquetas QR*
  sale una hoja lista para imprimir, cortar y pegar.

El escáner lee ambos formatos. Un lector USB de códigos de barras también sirve:
se comporta como un teclado, basta poner el cursor en el campo del código.

## Cómo queda el día a día

La pantalla de inicio pregunta qué quieres hacer: **prestar**, **tomar** o
**devolver**.

1. Quien tiene un libro entra a *Prestar un libro*, pone su nombre y correo (lo
   verifica con un código) y los datos del libro. Con el ISBN se llenan solos el
   título, el autor y la portada. El ejemplar queda disponible al instante.
2. Un encargado también puede dar de alta ejemplares en lote y escanearlos por
   ISBN; imprime las etiquetas QR y las pega en los libros.
3. Quien quiere leer entra a *Tomar un libro*, elige del catálogo (o escanea el
   QR), llena el formulario corto y marca el compromiso de devolución. Tiene 30
   días para devolverlo (el número de libros a la vez se ajusta en `db.py`).
4. Para regresarlo entra a *Devolver un libro* y aprieta "Ya lo devolví"; también
   puede hacerlo el encargado desde el escáner.
5. Después puede calificar el libro con estrellas y dejar un comentario, que se
   ve en la ficha y en el catálogo.
6. El panel muestra lo prestado y lo vencido; *Préstamos → Exportar* da un CSV.

Los límites se cambian en `db.py`: `DIAS_PRESTAMO`, `LIMITE_PRESTAMOS`,
`MINUTOS_CODIGO`, `DIAS_AVISO_PREVIO`, `DIAS_ENTRE_INSISTENCIAS` y el texto del
compromiso en `TEXTO_COMPROMISO`.

## Seguridad al publicar

Lo que ya trae el sistema para poder abrirlo a internet:

- **Límite de requests** (Flask-Limiter): un tope general por visitante y topes
  más estrictos donde importa —intentar la contraseña de encargado, pedir o
  verificar códigos por correo, llevarse un libro y las llamadas a la API—. Así
  nadie puede adivinar la contraseña ni el código a fuerza de intentos. Cuando
  alguien se pasa recibe un 429 y debe esperar. En memoria el límite es por
  worker; si quieres un tope global exacto entre varios workers, apunta
  `RATE_LIMIT_URI` a un Redis.
- **Las llaves viven en el backend**: contraseña de encargado, `SECRET_KEY`,
  token del cron y datos de correo salen de variables de entorno, nunca del
  HTML ni del JavaScript. El navegador solo recibe una pista de si eres
  encargado para acomodar los botones; el permiso real siempre se revisa en el
  servidor.
- **Endpoints protegidos**: todo `/admin/…` exige sesión de encargado; la tarea
  de recordatorios pide el token (por cabecera `X-Token` o parámetro `clave`);
  nadie puede devolver ni reseñar libros de otra persona.
- **Se filtra lo que entra**: los correos, ISBN, IDs y URLs de portada se
  validan (se rechazan esquemas peligrosos como `javascript:`), y todos los
  campos de texto tienen tope de longitud. El tamaño máximo de una petición es
  de 1 MB. Toda consulta a la base usa parámetros, así que no hay inyección de
  SQL y no existe ningún endpoint que exponga tablas al público.
- **Cabeceras de seguridad**: `Content-Security-Policy` (limita de dónde se
  cargan scripts, estilos e imágenes), `X-Frame-Options: DENY` (evita que
  incrusten el sitio para engañar al usuario), `nosniff`, `Referrer-Policy`,
  `Permissions-Policy` (solo el propio sitio puede pedir la cámara) y `HSTS`
  cuando `COOKIES_SEGURAS=1`.
- **Cookies de sesión** firmadas, `HttpOnly`, `SameSite=Lax` (frena el CSRF
  clásico entre sitios) y `Secure` en producción.
- **Errores discretos**: las páginas 400/403/404/413/429/500 no muestran
  detalles internos ni rastros del error.

## Qué protege el sistema y qué no

Protege: para prestar un libro hay que verificar el correo (así se sabe de quién
es y no se llena de basura); solo los encargados editan o dan de baja ejemplares;
nadie puede devolver un libro ajeno; solo quien se llevó un libro puede reseñarlo,
y una vez (si vuelve a opinar, se reemplaza su reseña anterior); hay tope de
códigos por correo para evitar abuso; y una cuenta se puede suspender desde la
ficha del estudiante.

Ten en cuenta que los nombres de los lectores son públicos, porque pediste que
se pueda ver quién ha leído cada libro. Si algún día quieres que solo aparezcan
las iniciales o el primer nombre, es un cambio pequeño.

No protege: la contraseña de encargado es una sola y compartida, así que si se
filtra hay que cambiarla en Render y volver a desplegar. Tampoco comprueba que
el correo sea realmente suyo; si quieres eso, se puede exigir que el
dominio termine en un dominio concreto (por ejemplo `@iimas.unam.mx`).

## Archivos

| Archivo | Para qué |
| --- | --- |
| `app.py` | Servidor web, páginas y permisos |
| `db.py` | Base de datos, tablas y límites configurables |
| `correo.py` | Envío de códigos y recordatorios |
| `templates/` | Las páginas HTML |
| `static/` | Estilos y el escáner de cámara |
| `render.yaml` | Configuración para publicar en Render |
| `.env.ejemplo` | Lista de variables a configurar |
| `prueba_rapida.py` | Prueba automática del flujo y de los permisos |
