/** Utilidades para ISBN y autocompletado desde Open Library. */
window.LibroIsbn = {
  soloDigitos(texto) {
    return (texto || "").replace(/\D/g, "");
  },

  esIsbn(texto) {
    const d = this.soloDigitos(texto);
    return d.length === 10 || d.length === 13;
  },

  normalizar(texto) {
    const d = this.soloDigitos(texto);
    if (d.length === 13 || d.length === 10) return d;
    return (texto || "").trim();
  },

  async datosDesdeIsbn(isbn) {
    const limpio = this.soloDigitos(isbn);
    if (!this.esIsbn(limpio)) return null;
    try {
      const r = await fetch(`https://openlibrary.org/isbn/${limpio}.json`);
      if (!r.ok) return null;
      const libro = await r.json();
      let autor = "";
      if (libro.authors && libro.authors.length) {
        const a = await fetch(`https://openlibrary.org${libro.authors[0].key}.json`);
        if (a.ok) autor = (await a.json()).name || "";
      }
      let editorial = "";
      if (libro.publishers && libro.publishers.length) {
        editorial = libro.publishers[0];
      }
      return {
        titulo: libro.title || "",
        autor,
        editorial,
        isbn: limpio,
        portada: `https://covers.openlibrary.org/b/isbn/${limpio}-M.jpg`,
      };
    } catch (e) {
      return null;
    }
  },
};
