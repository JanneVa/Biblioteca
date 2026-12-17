const cajaResultado = document.getElementById("resultado");
const estadoCamara = document.getElementById("estado-camara");
const btnCamara = document.getElementById("btn-camara");
const btnDetener = document.getElementById("btn-detener");
const esAdmin = window.MODO_ADMIN === true;
let modo = "prestar";

if (document.getElementById("modo-prestar")) {
  document.getElementById("modo-prestar").onclick = () => cambiarModo("prestar");
  document.getElementById("modo-devolver").onclick = () => cambiarModo("devolver");
}

function cambiarModo(nuevo) {
  modo = nuevo;
  document.getElementById("modo-prestar").setAttribute("aria-pressed", nuevo === "prestar");
  document.getElementById("modo-devolver").setAttribute("aria-pressed", nuevo === "devolver");
}

document.getElementById("form-manual").onsubmit = (ev) => {
  ev.preventDefault();
  const campo = document.getElementById("codigo-manual");
  const codigo = campo.value.trim();
  if (codigo) buscar(codigo);
  campo.value = "";
};

btnCamara.onclick = async () => {
  estadoCamara.textContent = "Encendiendo cámara…";
  try {
    await CamaraCodigos.iniciar("lector", (texto) => buscar(texto));
    estadoCamara.textContent =
      "Cámara encendida. Para ISBN: alinea la barra dentro del recuadro, " +
      "deja unos 15–25 cm y evita reflejos. También sirve el QR del ejemplar.";
    btnCamara.hidden = true;
    btnDetener.hidden = false;
  } catch (e) {
    estadoCamara.textContent = String(e.message || e);
  }
};

btnDetener.onclick = async () => {
  await CamaraCodigos.detener();
  estadoCamara.textContent = "Cámara apagada.";
  btnCamara.hidden = false;
  btnDetener.hidden = true;
};

async function buscar(codigo) {
  cajaResultado.innerHTML = '<div class="tarjeta vacio">Buscando…</div>';
  let datos;
  try {
    const r = await fetch("/api/buscar?codigo=" + encodeURIComponent(codigo));
    datos = await r.json();
  } catch (e) {
    cajaResultado.innerHTML =
      '<div class="tarjeta aviso error">Se perdió la conexión. Intenta de nuevo.</div>';
    return;
  }
  if (!datos.encontrado) {
    if (esAdmin) mostrarNoEncontrado(codigo);
    else
      cajaResultado.innerHTML = elementoHtml(`
        <div class="tarjeta">
          <strong>Este libro no está en el sistema</strong>
          <p class="suave">Avísale a la persona encargada para que lo dé de alta.
          Código leído: ${escapar(codigo)}</p>
        </div>`);
    return;
  }
  cajaResultado.innerHTML = "";
  datos.libros.forEach((libro) => cajaResultado.appendChild(tarjetaLibro(libro)));
}

function elemento(html) {
  const cont = document.createElement("div");
  cont.innerHTML = html.trim();
  return cont.firstElementChild;
}

function elementoHtml(html) {
  return html.trim();
}

function escapar(t) {
  return (t || "").replace(/[&<>"]/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c])
  );
}

function tarjetaLibro(libro) {
  const p = libro.prestamo;
  if (libro.baja) {
    return elemento(`
      <div class="tarjeta">
        <strong>${escapar(libro.titulo)}</strong>
        <span class="pastilla baja">de baja</span>
        <p class="suave" style="margin:0.5rem 0 0">
          El ejemplar ${escapar(libro.codigo)} ya no está disponible para préstamo.
          <a href="/admin/libros/${libro.id}">Ver ficha del encargado</a>
        </p>
      </div>
    `);
  }
  const estado = !p
    ? '<span class="pastilla disponible">disponible</span>'
    : p.vencido
    ? '<span class="pastilla vencido">vencido</span>'
    : '<span class="pastilla prestado">prestado</span>';

  const tarjeta = elemento(`
    <div class="tarjeta">
      <div style="display:flex; gap:1rem; align-items:flex-start">
        <img class="portada" src="${escapar(libro.portada) || "/static/sin-portada.svg"}" alt="">
        <div style="flex:1">
          <strong>${escapar(libro.titulo)}</strong> ${estado}
          <div class="suave">
            ${escapar(libro.autor) || "Autor no registrado"} ·
            código ${escapar(libro.codigo)}
            ${libro.dueno ? " · presta " + escapar(libro.dueno) : ""}
          </div>
          <div class="cuerpo" style="margin-top:0.8rem"></div>
        </div>
      </div>
    </div>
  `);
  const cuerpo = tarjeta.querySelector(".cuerpo");

  if (p) {
    prestamoEnCurso(cuerpo, libro, p);
  } else if (modo === "devolver") {
    cuerpo.appendChild(
      elemento('<p class="suave" style="margin:0">Este ejemplar no está prestado.</p>')
    );
  } else if (!esAdmin) {
    cuerpo.appendChild(
      elemento(`<p style="margin:0">
        <a class="boton principal" href="${escapar(libro.ficha)}">Llevármelo</a>
      </p>`)
    );
  } else if (!window.HAY_ESTUDIANTES) {
    cuerpo.appendChild(
      elemento('<p class="suave" style="margin:0">Primero registra un estudiante.</p>')
    );
  } else {
    formularioPrestamo(cuerpo, libro);
  }
  return tarjeta;
}

function prestamoEnCurso(cuerpo, libro, p) {
  const falta =
    p.dias === null || p.dias === undefined
      ? ""
      : p.dias < 0
      ? `vencido hace ${Math.abs(p.dias)} día(s)`
      : p.dias === 0
      ? "se vence hoy"
      : `faltan ${p.dias} día(s)`;
  const quien = p.estudiante
    ? `Lo está leyendo <strong>${escapar(p.estudiante)}</strong>`
    : "Está prestado";
  cuerpo.appendChild(
    elemento(`<p style="margin:0 0 0.7rem">
      ${quien} desde el ${p.fecha_prestamo}. Lo regresa el ${p.fecha_limite}, ${falta}.
      <a class="suave" href="${escapar(libro.ficha)}">Ver la ficha</a>
    </p>`)
  );

  if (!p.id) return;

  const boton = elemento('<button class="exito" type="button">Registrar devolución</button>');
  boton.onclick = async () => {
    boton.disabled = true;
    const r = await fetch("/api/devolver", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ prestamo_id: p.id }),
    });
    const datos = await r.json();
    if (!datos.ok) {
      alert(datos.error || "No se pudo registrar.");
      boton.disabled = false;
      return;
    }
    buscar(libro.codigo);
  };
  cuerpo.appendChild(boton);
}

function formularioPrestamo(cuerpo, libro) {
  const fila = elemento(`
    <div class="campos">
      <div><label>Prestar a</label><span class="hueco-estudiante"></span></div>
      <div><label>Devolver antes de</label>
        <input type="date" class="fecha" value="${window.FECHA_LIMITE_DEFAULT}"></div>
    </div>
  `);
  const select = document.getElementById("tpl-estudiantes").content.cloneNode(true);
  fila.querySelector(".hueco-estudiante").replaceWith(select.firstElementChild);
  cuerpo.appendChild(fila);

  const boton = elemento(
    '<button class="principal" type="button" style="margin-top:0.4rem">Registrar préstamo</button>'
  );
  boton.onclick = async () => {
    const cuerpoPeticion = { libro_id: libro.id };
    const estudiante = cuerpo.querySelector(".sel-estudiante").value;
    if (!estudiante) {
      alert("Elige un estudiante.");
      return;
    }
    cuerpoPeticion.estudiante_id = estudiante;
    cuerpoPeticion.fecha_limite = cuerpo.querySelector(".fecha").value;
    boton.disabled = true;
    const r = await fetch("/api/prestar", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(cuerpoPeticion),
    });
    const datos = await r.json();
    if (!datos.ok) {
      if (datos.necesita_acceso) {
        alert(
          "Abre la ficha del libro en el catálogo y pon tu nombre y correo ahí."
        );
        window.location = "/catalogo";
        return;
      }
      alert(datos.error || "No se pudo registrar.");
      boton.disabled = false;
      return;
    }
    buscar(libro.codigo);
  };
  cuerpo.appendChild(boton);
}

async function mostrarNoEncontrado(codigo) {
  const esIsbn = LibroIsbn.esIsbn(codigo);
  const tarjeta = elemento(`
    <div class="tarjeta">
      <strong>No hay ningún ejemplar con el código ${escapar(codigo)}</strong>
      <p class="suave">Puedes registrarlo ahora mismo.</p>
      <div class="campos">
        <div><label>Título *</label><input class="n-titulo"></div>
        <div><label>Autor</label><input class="n-autor"></div>
        <div><label>ISBN</label><input class="n-isbn" value="${esIsbn ? escapar(LibroIsbn.normalizar(codigo)) : ""}"></div>
        <div><label>Dueño</label><select class="n-dueno"><option value="">Sin asignar</option></select></div>
      </div>
      <p style="margin:1rem 0 0"><button class="principal" type="button">Guardar ejemplar</button></p>
    </div>
  `);
  cajaResultado.innerHTML = "";
  cajaResultado.appendChild(tarjeta);

  const duenos = await (await fetch("/api/duenos")).json();
  const selDueno = tarjeta.querySelector(".n-dueno");
  if (Array.isArray(duenos)) {
    duenos.forEach((d) => {
      const op = document.createElement("option");
      op.value = d.id;
      op.textContent = d.nombre;
      selDueno.appendChild(op);
    });
  }

  if (esIsbn) {
    const datos = await LibroIsbn.datosDesdeIsbn(codigo);
    if (datos) {
      tarjeta.querySelector(".n-titulo").value = datos.titulo || "";
      tarjeta.querySelector(".n-autor").value = datos.autor || "";
      tarjeta.dataset.portada = datos.portada || "";
    }
  }

  tarjeta.querySelector("button").onclick = async () => {
    const titulo = tarjeta.querySelector(".n-titulo").value.trim();
    if (!titulo) {
      alert("El título es obligatorio.");
      return;
    }
    const r = await fetch("/api/libro", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        codigo: esIsbn ? "" : codigo,
        titulo,
        autor: tarjeta.querySelector(".n-autor").value.trim(),
        isbn: tarjeta.querySelector(".n-isbn").value.trim(),
        dueno_id: selDueno.value,
        portada: tarjeta.dataset.portada || "",
      }),
    });
    const datos = await r.json();
    if (datos.ok) buscar(datos.codigo);
    else alert(datos.error || "No se pudo guardar.");
  };
}
