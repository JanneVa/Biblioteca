/**
 * Lector de cámara mejorado para QR y códigos de barras (ISBN).
 * Usa la caja de escaneo ancha (mejor para EAN-13) y BarcodeDetector nativo si existe.
 */
window.CamaraCodigos = (function () {
  let lector = null;
  let activo = false;
  let ultimoTexto = "";
  let ultimoMomento = 0;

  const FORMATOS = [
    Html5QrcodeSupportedFormats.QR_CODE,
    Html5QrcodeSupportedFormats.EAN_13,
    Html5QrcodeSupportedFormats.EAN_8,
    Html5QrcodeSupportedFormats.UPC_A,
    Html5QrcodeSupportedFormats.UPC_E,
    Html5QrcodeSupportedFormats.CODE_128,
    Html5QrcodeSupportedFormats.CODE_39,
    Html5QrcodeSupportedFormats.ITF,
  ];

  /** Zona de escaneo horizontal: los ISBN son barras anchas, no cuadrados. */
  function cajaEscaneo(ancho, alto) {
    const w = Math.min(Math.floor(ancho * 0.92), 520);
    const h = Math.min(Math.floor(alto * 0.42), 240);
    return { width: w, height: Math.max(h, 100) };
  }

  async function idCamaraTrasera() {
    try {
      const lista = await Html5Qrcode.getCameras();
      if (!lista.length) return { facingMode: "environment" };
      const trasera = lista.find((c) =>
        /back|rear|environment|trás|trasera/i.test(c.label || "")
      );
      return trasera ? trasera.id : lista[lista.length - 1].id;
    } catch (e) {
      return { facingMode: "environment" };
    }
  }

  function envolver(alLeer, pausaMs) {
    return (texto) => {
      const limpio = (texto || "").trim();
      if (!limpio) return;
      const ahora = Date.now();
      if (limpio === ultimoTexto && ahora - ultimoMomento < pausaMs) return;
      ultimoTexto = limpio;
      ultimoMomento = ahora;
      if (navigator.vibrate) navigator.vibrate(60);
      alLeer(limpio);
    };
  }

  async function iniciar(elementoId, alLeer, opciones = {}) {
    if (
      !window.isSecureContext &&
      location.hostname !== "localhost" &&
      location.hostname !== "127.0.0.1"
    ) {
      throw new Error(
        "La cámara solo funciona en https o en localhost. Usa http://localhost:5050"
      );
    }

    await detener();

    lector = new Html5Qrcode(elementoId, {
      formatsToSupport: FORMATOS,
      verbose: false,
      experimentalFeatures: { useBarCodeDetectorIfSupported: true },
    });

    const camara = opciones.camaraId || (await idCamaraTrasera());
    const config = {
      fps: 20,
      disableFlip: false,
      qrbox: cajaEscaneo,
    };

    await lector.start(
      camara,
      config,
      envolver(alLeer, opciones.pausaMs || 2500),
      () => {}
    );
    activo = true;
  }

  async function detener() {
    if (!lector) return;
    try {
      if (activo) await lector.stop();
      lector.clear();
    } catch (e) {
      /* ignorar si ya estaba detenido */
    }
    lector = null;
    activo = false;
  }

  return {
    iniciar,
    detener,
    activa: () => activo,
  };
})();
