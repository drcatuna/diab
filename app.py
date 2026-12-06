"""Servidor web de Diab y API de consulta del catálogo AESAN.
Colocar junto a index.html y BasedatosWeb(2).xlsx. Render: gunicorn app:app
"""
from __future__ import annotations
import os, re
from pathlib import Path
from threading import Lock
from typing import Any
import pandas as pd
from flask import Flask, jsonify, request, send_from_directory

BASE_DIR = Path(__file__).resolve().parent
EXCEL_PATH = Path(os.environ.get("AESAN_FILE", str(BASE_DIR / "BasedatosWeb(2).xlsx")))
SHEET_NAME = os.environ.get("AESAN_SHEET", "DATOS")
app = Flask(__name__, static_folder=None)
_data: pd.DataFrame | None = None
_data_lock = Lock()

def _clean(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value)).strip()

def _find(columns: list[str], *needles: str) -> str | None:
    for col in columns:
        name = col.casefold()
        if all(n.casefold() in name for n in needles):
            return col
    return None

def _load() -> pd.DataFrame:
    global _data
    if _data is not None:
        return _data
    with _data_lock:
        if _data is None:
            if not EXCEL_PATH.is_file():
                raise FileNotFoundError(f"No se encuentra {EXCEL_PATH.name}")
            df = pd.read_excel(EXCEL_PATH, sheet_name=SHEET_NAME, header=1, engine="openpyxl")
            df.columns = [_clean(c) for c in df.columns]
            df = df.astype(object).where(pd.notna(df), None)
            _data = df
    return _data

def _val(v: Any) -> Any:
    if v is None or (not isinstance(v, (list, dict)) and pd.isna(v)):
        return None
    if hasattr(v, "item"):
        try: v = v.item()
        except (ValueError, AttributeError): pass
    return v if isinstance(v, (str, int, float, bool)) else str(v)

def _record(row: pd.Series, row_id: int) -> dict[str, Any]:
    cols = list(row.index)
    def get(*keys: str) -> Any:
        col = _find(cols, *keys)
        return _val(row[col]) if col else None
    commercial = get("nombre comercial")
    legal = get("denominacion legal")
    return {
        "id": row_id, "categoria": get("categoría"), "subcategoria": get("subcategoría"),
        "anio": get("año"), "fuente": get("fuente"), "ean": get("ean"),
        "nombre_comercial": commercial, "marca": get("marca"),
        "denominacion_legal": legal, "nombre": commercial or legal,
        "ingredientes": get("lista de ingredientes"), "energia_kj": get("energía", "kj"),
        "energia_kcal": get("energía", "kcal"), "grasas_g": get("grasa total"),
        "saturadas_g": get("ácidos grasos saturados"),
        "hidratos_g": get("hidratos de carbono"), "azucares_g": get("azúcares"),
        "proteinas_g": get("proteínas"), "sal_g": get("sal"),
        "unidad_referencia": "por 100 g o 100 ml, según el registro AESAN"
    }

@app.get("/")
def home():
    if not (BASE_DIR / "index.html").is_file():
        return "No se encuentra index.html en la raíz del repositorio.", 404
    return send_from_directory(BASE_DIR, "index.html")

@app.get("/api/status")
def status():
    result = {"app": "Diab", "archivo_excel": EXCEL_PATH.name, "excel_aesan_encontrado": EXCEL_PATH.is_file()}
    try:
        result.update(status="ok", catalogo="cargado", registros_aesan=len(_load()))
        return jsonify(result)
    except Exception as exc:
        result.update(status="error", catalogo="error", detalle=str(exc))
        return jsonify(result), 503

@app.get("/api/alimentos")
def alimentos():
    try: df = _load()
    except Exception as exc: return jsonify(error=str(exc)), 503
    q = request.args.get("q", "").strip().casefold()
    cat = request.args.get("categoria", "").strip().casefold()
    try:
        limit = min(max(int(request.args.get("limit", 100)), 1), 500)
        offset = max(int(request.args.get("offset", 0)), 0)
    except ValueError:
        return jsonify(error="limit y offset deben ser enteros."), 400
    filtered = df
    if q:
        cols = [c for c in df.columns if any(k in c.casefold() for k in ("nombre comercial", "marca", "denominacion legal", "categoría", "subcategoría", "ean"))]
        if cols:
            mask = pd.Series(False, index=df.index)
            for col in cols:
                mask |= df[col].astype("string").str.casefold().str.contains(re.escape(q), na=False)
            filtered = filtered[mask]
    if cat:
        col = _find(list(filtered.columns), "categoría")
        if col: filtered = filtered[filtered[col].astype("string").str.casefold().str.contains(re.escape(cat), na=False)]
    total = len(filtered)
    page = filtered.iloc[offset:offset + limit]
    return jsonify(total=total, limit=limit, offset=offset,
                   resultados=[_record(row, int(i)) for i, row in page.iterrows()])

@app.get("/api/alimentos/<int:food_id>")
def alimento(food_id: int):
    try: df = _load()
    except Exception as exc: return jsonify(error=str(exc)), 503
    if food_id < 0 or food_id >= len(df): return jsonify(error="No se encuentra ese registro."), 404
    return jsonify(_record(df.iloc[food_id], food_id))

@app.get("/api/categorias")
def categorias():
    try: df = _load()
    except Exception as exc: return jsonify(error=str(exc)), 503
    col = _find(list(df.columns), "categoría")
    vals = sorted({str(v).strip() for v in df[col].dropna() if str(v).strip()}) if col else []
    return jsonify(categorias=vals)

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", "10000")))
