"""Parchea index.html sin reconstruir el resto de la aplicación.
Uso: python parchear_index.py index.html
Crea index.html.bak antes de modificarlo.
"""
from pathlib import Path
import re, sys

path = Path(sys.argv[1] if len(sys.argv) > 1 else "index.html")
if not path.is_file():
    raise SystemExit(f"No encuentro {path}. Ejecuta el script en la carpeta de index.html.")
source = path.read_text(encoding="utf-8")
start = source.find("async function autoLoadData()")
end_marker = "// --- CARGA MANUAL ---"
end = source.find(end_marker, start)
if start < 0 or end < 0:
    raise SystemExit("No localizo el bloque autoLoadData esperado. No se ha modificado ningún archivo.")

replacement = r'''async function autoLoadData() {
  const subtitle = document.getElementById("header-subtitle");
  const manualBtn = document.getElementById("manual-load-btn");
  try {
    if (location.protocol === "file:") throw new Error("Abre Diab desde su dirección web para conectar con el catálogo AESAN.");
    subtitle.textContent = "Conectando con el catálogo AESAN…";
    const first = await fetch("/api/status", { headers: { "Accept": "application/json" } });
    if (!first.ok) throw new Error("El servidor no ha podido confirmar el estado del catálogo.");
    const status = await first.json();
    if (status.catalogo !== "cargado") throw new Error(status.detalle || "El catálogo AESAN no está disponible en el servidor.");

    const pageSize = 500;
    const firstPageResponse = await fetch(`/api/alimentos?limit=${pageSize}&offset=0`);
    if (!firstPageResponse.ok) throw new Error("No se pudo consultar la API de alimentos.");
    const firstPage = await firstPageResponse.json();
    const total = Number(firstPage.total) || 0;
    const rows = Array.isArray(firstPage.resultados) ? firstPage.resultados : [];
    for (let offset = rows.length; offset < total; offset += pageSize) {
      const response = await fetch(`/api/alimentos?limit=${pageSize}&offset=${offset}`);
      if (!response.ok) throw new Error(`Error al cargar el catálogo (registros ${offset}–${Math.min(offset + pageSize, total)}).`);
      const page = await response.json();
      if (!Array.isArray(page.resultados)) throw new Error("La API devolvió un formato de datos inesperado.");
      rows.push(...page.resultados);
      subtitle.textContent = `Cargando AESAN… ${Math.min(rows.length, total)} de ${total}`;
    }
    const toNum = v => v === null || v === undefined || v === "" || !Number.isFinite(Number(v)) ? null : Number(v);
    FOODS = deepFreeze(rows.map(r => ({
      id: r.id, cat: r.categoria || "", sub: r.subcategoria || "", ean: r.ean || "",
      name: r.nombre || r.nombre_comercial || r.denominacion_legal || "",
      brand: r.marca || "", legal: r.denominacion_legal || "", ing: r.ingredientes || "",
      kj: toNum(r.energia_kj), kcal: toNum(r.energia_kcal), fat: toNum(r.grasas_g),
      sat: toNum(r.saturadas_g), carbs: toNum(r.hidratos_g), sugar: toNum(r.azucares_g),
      prot: toNum(r.proteinas_g), salt: toNum(r.sal_g)
    })).filter(f => f.name));
    if (!FOODS.length) throw new Error("La API no ha devuelto alimentos utilizables.");
    subtitle.textContent = `Catálogo AESAN conectado · ${FOODS.length.toLocaleString("es-ES")} registros`;
    buildFilters();
    renderCatalogList();
    renderSpotlight();
    renderWeeklyMenus();
    if (manualBtn) manualBtn.style.display = "none";
    showBanner(`Catálogo AESAN cargado desde el servidor: ${FOODS.length.toLocaleString("es-ES")} registros.`, "ok");
  } catch (err) {
    console.error("Error de conexión con la API AESAN:", err);
    subtitle.textContent = "No se pudo conectar con AESAN";
    if (manualBtn) manualBtn.style.display = "flex";
    showBanner(`No se pudo cargar el catálogo desde el servidor: ${esc(err.message)}. Comprueba /api/status.`, "err");
    FOODS = deepFreeze([]);
    buildFilters();
    renderCatalogList();
    renderSpotlight();
    renderWeeklyMenus();
  }
}
'''
backup = path.with_suffix(path.suffix + ".bak")
if not backup.exists(): backup.write_text(source, encoding="utf-8")
updated = source[:start] + replacement + source[end:]
path.write_text(updated, encoding="utf-8")
print(f"OK: {path} actualizado. Copia de seguridad: {backup}")
print("Nota: las recetas siguen sin calcularse cuando no hay cantidades verificables y correspondencias AESAN inequívocas.")
