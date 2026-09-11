/** Escaneo de ISBN / QR en el formulario de registro de libros. */
(function () {
  const lectorEl = document.getElementById("lector-registro");
  const btnCamara = document.getElementById("btn-camara-registro");
  const btnDetener = document.getElementById("btn-detener-registro");
  const btnUsb = document.getElementById("btn-usb-registro");
  const estado = document.getElementById("estado-registro");
  const aviso = document.getElementById("aviso-registro");
  const form = document.getElementById("form-libro");
  if (!lectorEl || !form) return;

  const campos = {
    isbn: document.getElementById("isbn"),
    titulo: document.getElementById("titulo"),
    autor: document.getElementById("autor"),
    editorial: document.getElementById("editorial"),
    portada: document.getElementById("portada"),
    codigo: document.getElementById("codigo"),
  };

  function resaltar(el) {
    if (!el) return;
    el.classList.add("campo-llenado");
    setTimeout(() => el.classList.remove("campo-llenado"), 1200);
  }

  function mostrarAviso(html, tipo) {
    aviso.className = "aviso " + (tipo || "ok");
    aviso.innerHTML = html;
    aviso.hidden = false;
  }

  async function aplicarCodigo(codigo) {
    const limpio = LibroIsbn.normalizar(codigo);
    estado.textContent = "Código leído: " + limpio;

    if (LibroIsbn.esIsbn(limpio)) {
      await rellenarDesdeIsbn(limpio);
      return;
    }

    if (/^IIMAS-\d+/i.test(limpio)) {
      mostrarAviso(
        "Leíste un código de ejemplar (<strong>" +
          escapar(limpio.toUpperCase()) +
          "</strong>). " +
          "Para dar de alta un libro nuevo, escanea el <strong>código de barras ISBN</strong> " +
          "de la contraportada.",
        "error"
      );
      return;
    }

    mostrarAviso(
      "Código leído: <strong>" +
        escapar(limpio) +
        "</strong>. Si es ISBN, acerca más la barra o usa el lector USB.",
      "error"
    );
  }

  async function rellenarDesdeIsbn(isbn) {
    campos.isbn.value = isbn;
    resaltar(campos.isbn);
    mostrarAviso("ISBN <strong>" + escapar(isbn) + "</strong>. Buscando datos…", "ok");

    const r = await fetch("/api/buscar?codigo=" + encodeURIComponent(isbn));
    const datos = await r.json();
    if (datos.encontrado && datos.libros.length) {
      const lista = datos.libros
        .map(
          (l) =>
            `<a href="/admin/libros/${l.id}">${escapar(l.titulo)}</a> (${escapar(l.codigo)})`
        )
        .join(", ");
      mostrarAviso(
        "Ya hay " +
          datos.libros.length +
          " ejemplar(es) con este ISBN: " +
          lista +
          ". Puedes registrar otro ejemplar del mismo título abajo.",
        "error"
      );
    }

    const info = await LibroIsbn.datosDesdeIsbn(isbn);
    if (info) {
      if (info.titulo) {
        campos.titulo.value = info.titulo;
        resaltar(campos.titulo);
      }
      if (info.autor) {
        campos.autor.value = info.autor;
        resaltar(campos.autor);
      }
      if (info.editorial && campos.editorial) {
        campos.editorial.value = info.editorial;
        resaltar(campos.editorial);
      }
      if (info.portada) {
        campos.portada.value = info.portada;
        resaltar(campos.portada);
      }
      mostrarAviso(
        "Listo: <strong>" +
          escapar(info.titulo) +
          "</strong>. Revisa los datos, elige dueño y guarda.",
        "ok"
      );
      campos.titulo.focus();
    } else {
      mostrarAviso(
        "ISBN guardado. No encontramos título en internet; escríbelo a mano.",
        "error"
      );
      campos.titulo.focus();
    }
  }

  function escapar(t) {
    return (t || "").replace(/[&<>"]/g, (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c])
    );
  }

  btnCamara.onclick = async () => {
    estado.textContent = "Encendiendo cámara…";
    try {
      await CamaraCodigos.iniciar("lector-registro", aplicarCodigo, { pausaMs: 2000 });
      estado.textContent =
        "Apunta al código de barras de la contraportada. " +
        "Mantén 15–25 cm, buena luz y la barra horizontal dentro del recuadro.";
      btnCamara.hidden = true;
      btnDetener.hidden = false;
    } catch (e) {
      estado.textContent = String(e.message || e);
    }
  };

  btnDetener.onclick = async () => {
    await CamaraCodigos.detener();
    estado.textContent = "Cámara apagada.";
    btnCamara.hidden = false;
    btnDetener.hidden = true;
  };

  btnUsb.onclick = () => {
    campos.isbn.focus();
    campos.isbn.select();
    estado.textContent =
      "Modo lector USB: el cursor está en ISBN. Dispara el escáner del código de barras.";
  };

  /* Lector USB: detecta tecleo rápido + Enter al final */
  let bufferUsb = "";
  let ultimaTecla = 0;
  campos.isbn.addEventListener("keydown", (ev) => {
    const ahora = Date.now();
    if (ahora - ultimaTecla > 80) bufferUsb = "";
    ultimaTecla = ahora;
    if (ev.key === "Enter") {
      ev.preventDefault();
      const valor = (bufferUsb || campos.isbn.value).trim();
      bufferUsb = "";
      if (valor) aplicarCodigo(valor);
      return;
    }
    if (ev.key.length === 1) bufferUsb += ev.key;
  });

  window.addEventListener("beforeunload", () => CamaraCodigos.detener());
})();
