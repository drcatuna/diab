"""Servidor web de Diab y API de consulta del catálogo AESAN.

Coloca este archivo en la raíz del repositorio, junto a index.html y
BasedatosWeb(2).xlsx. En Render utiliza: gunicorn app:app
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from threading import Lock
from typing import Any

import pandas as pd
from flask import Flask, jsonify, request, send_from_directory

BASE_DIR = Path(__file__).resolve().parent
EXCEL_PATH = Path(os.environ.get("AESAN_FILE", BASE_DIR / "BasedatosWeb(2).xlsx"))
SHEET_NAME = os.environ.get("AESAN_SHEET", "DATOS")

app = Flask(__name__, static_folder=None)
_data_lock = Lock()
_data: pd.DataFrame | None = None
_data_error: str | None = None


def _clean_column(value: Any) -> str:
    """Normaliza nombres de columnas sin depender de saltos de línea."""
    return re.sub(r"\s+", " ", str(value)).strip()


def _find_column(columns: list[str], *needles: str) -> str | None:
    for column in columns:
        normalized = column.casefold()
        if all(needle.casefold() in normalized for needle in needles):
            return column
    return None


def _load_data() -> pd.DataFrame:
    """Carga el Excel una vez por proceso. El encabezado AESAN está en fila 2."""
    global _data, _data_error
    if _data is not None:
        return _data

    with _data_lock:
        if _data is not None:
            return _data
        if not EXCEL_PATH.is_file():
            _data_error = f"No se encuentra el Excel de AESAN: {EXCEL_PATH.name}"
            raise FileNotFoundError(_data_error)
        try:
            frame = pd.read_excel(
                EXCEL_PATH,
                sheet_name=SHEET_NAME,
                header=1,
                engine="openpyxl",
            )
            frame.columns = [_clean_column(column) for column in frame.columns]
            frame = frame.where(pd.notna(frame), None)
            _data = frame
            _data_error = None
            return frame
        except Exception as exc:  # se devuelve un error legible en la API
            _data_error = f"No se ha podido leer el Excel ({type(exc).__name__}): {exc}"
            raise RuntimeError(_data_error) from exc


def _json_value(value: Any) -> Any:
    if value is None:
        return None
    if pd.isna(value):
        return None
    if hasattr(value, "item"):
        try:
            value = value.item()
        except (ValueError, AttributeError):
            pass
    if isinstance(value, (int, float, str, bool)):
        return value
    return str(value)


def _record(row: pd.Series, row_id: int) -> dict[str, Any]:
    columns = list(row.index)

    def get(*needles: str) -> Any:
        column = _find_column(columns, *needles)
        return _json_value(row[column]) if column else None

    return {
        "id": row_id,
        "categoria": get("categoría"),
        "subcategoria": get("subcategoría"),
        "anio": get("año"),
        "fuente": get("fuente"),
        "ean": get("ean"),
        "nombre_comercial": get("nombre comercial"),
        "marca": get("marca"),
        "denominacion_legal": get("denominacion legal"),
        "ingredientes": get("lista de ingredientes"),
        "energia_kj": get("energía", "kj"),
        "energia_kcal": get("energía", "kcal"),
        "grasas_g": get("grasa total"),
        "saturadas_g": get("ácidos grasos saturados"),
        "hidratos_g": get("hidratos de carbono"),
        "azucares_g": get("azúcares"),
        "proteinas_g": get("proteínas"),
        "sal_g": get("sal"),
        "unidad_referencia": "por 100 g o 100 ml, según el registro AESAN",
    }


@app.get("/")
def home():
    index_file = BASE_DIR / "index.html"
    if not index_file.is_file():
        return (
            "No se encuentra index.html. Sube index.html a la raíz del repositorio.",
            404,
        )
    return send_from_directory(BASE_DIR, "index.html")


@app.get("/api/status")
def status():
    excel_exists = EXCEL_PATH.is_file()
    result = {
        "status": "ok",
        "app": "Diab",
        "excel_aesan_encontrado": excel_exists,
        "archivo_excel": EXCEL_PATH.name,
    }
    if excel_exists:
        try:
            result["registros_aesan"] = len(_load_data())
            result["catalogo"] = "cargado"
        except Exception as exc:
            result["catalogo"] = "error"
            result["detalle"] = str(exc)
            return jsonify(result), 503
    else:
        result["catalogo"] = "pendiente"
        result["detalle"] = "Coloca el Excel AESAN junto a app.py o configura AESAN_FILE."
    return jsonify(result)


@app.get("/api/alimentos")
def alimentos():
    """Busca alimentos. Parámetros: q, categoria, limit (máx. 100), offset."""
    try:
        frame = _load_data()
    except Exception as exc:
        return jsonify({"error": str(exc)}), 503

    q = request.args.get("q", "").strip().casefold()
    categoria = request.args.get("categoria", "").strip().casefold()
    try:
        limit = min(max(int(request.args.get("limit", 50)), 1), 100)
        offset = max(int(request.args.get("offset", 0)), 0)
    except ValueError:
        return jsonify({"error": "limit y offset deben ser números enteros."}), 400

    filtered = frame
    if q:
        searchable = [
            column for column in frame.columns
            if any(key in column.casefold() for key in (
                "nombre comercial", "marca", "denominacion legal", "categoría",
                "subcategoría", "ean"
            ))
        ]
        if searchable:
            mask = pd.Series(False, index=filtered.index)
            for column in searchable:
                mask |= filtered[column].astype("string").str.casefold().str.contains(
                    re.escape(q), na=False
                )
            filtered = filtered[mask]

    if categoria:
        category_column = _find_column(list(filtered.columns), "categoría")
        if category_column:
            filtered = filtered[
                filtered[category_column].astype("string").str.casefold().str.contains(
                    re.escape(categoria), na=False
                )
            ]

    total = len(filtered)
    page = filtered.iloc[offset : offset + limit]
    records = [_record(row, int(index)) for index, row in page.iterrows()]
    return jsonify({
        "total": total,
        "limit": limit,
        "offset": offset,
        "resultados": records,
    })


@app.get("/api/alimentos/<int:food_id>")
def alimento_por_id(food_id: int):
    try:
        frame = _load_data()
    except Exception as exc:
        return jsonify({"error": str(exc)}), 503
    if food_id < 0 or food_id >= len(frame):
        return jsonify({"error": "No se encuentra ese registro."}), 404
    row = frame.iloc[food_id]
    return jsonify(_record(row, food_id))


@app.get("/api/categorias")
def categorias():
    try:
        frame = _load_data()
    except Exception as exc:
        return jsonify({"error": str(exc)}), 503
    column = _find_column(list(frame.columns), "categoría")
    if not column:
        return jsonify({"categorias": []})
    values = sorted({str(value).strip() for value in frame[column].dropna() if str(value).strip()})
    return jsonify({"categorias": values})


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "10000"))
    app.run(host="0.0.0.0", port=port)
