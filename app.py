"""Punto de entrada: precios, inventario y análisis.  Ejecutar con:  streamlit run app.py"""
import base64
import datetime
import hashlib
import html
import io
import json
import math
import mimetypes
import os
import re
import sys
import threading
import tempfile
import shutil
import importlib.util
import time
import unicodedata
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st

from inventario.contexto import _estatica, BASE_DIR, backend, cfg, empresa_id, refrescar_conexion

# La configuración de página debe ser lo primero; usa solo la configuración estática.
_est = _estatica(empresa_id())
_icono = next((os.path.join(BASE_DIR, r) for r in (_est.favicon_ruta, _est.logo_ruta)
               if r and os.path.isfile(os.path.join(BASE_DIR, r))), "📦")
try:
    st.set_page_config(page_title=f"{_est.app_titulo} | {_est.nombre}", page_icon=_icono,
                       layout="wide", initial_sidebar_state="auto")
except Exception:
    pass

# Al ingresar, Streamlit mantiene la portada anterior mientras carga la app.
# Se oculta de inmediato para que el logo no quede ocupando la pantalla.
if st.session_state.get("autenticado"):
    st.markdown("<style>.st-key-premium_portada, .premium-login-footer {display:none !important;}</style>",
                unsafe_allow_html=True)

_cargando = None
if st.session_state.get("autenticado"):
    _cargando = st.empty()
    if not st.session_state.get("_app_lista"):
        _cargando.info("Cargando inventario…", icon="⏳")

from inventario.navegacion import _cerrar_sesion
from inventario.nucleo import errores, permisos
from inventario.pantallas.acceso import asistente_inicial, necesita_asistente, pantalla_login
from inventario.pantallas.admin import pantalla_admin
from inventario.pantallas.configuracion import pantalla_configuracion
from inventario.pantallas.conteo import pantalla_inventario, pantalla_sesion, pantalla_zonas
from inventario.pantallas.importar import pantalla_importar
from inventario.pantallas.inicio import pantalla_inicio
from inventario.pantallas.precios import pantalla_precios
from inventario.pantallas.resultados import pantalla_analisis, pantalla_resultados
from inventario.pantallas.seguridad import pantalla_seguridad_y_respaldo
from inventario.ui.componentes import header, ui_pwa_inyectar
from inventario.ui.estilos import inyectar_estilos
from inventario.utilidades import mostrar_error_google, limpiar_codigo
from inventario.contexto import tabla, datos
from inventario import servicios as sv
from inventario.nucleo import importadores as imp
from inventario.nucleo.esquemas import HEADERS_INVENTARIO
from inventario.nucleo.backend import num_a_col
from inventario.pantallas import importar as imp_ui


# Resalta en la búsqueda los productos que ya tienen un conteo registrado
# en la sesión activa. Se sustituye únicamente esta vista; el flujo de conteo
# y el resto de las pantallas permanecen intactos.
_mod_conteo = sys.modules.get(pantalla_inventario.__module__)

def _pantalla_busqueda_con_estado(sesion):
    _mod = _mod_conteo
    _mod.header("Buscar producto", "Encuentra el producto por nombre, código, descripción o marca")
    texto = st.text_input("Buscar", placeholder="Ej. Inca Kola, 775..., Coca...")
    inv_completo = _mod.cargar_inventario()
    c1, c2 = st.columns(2)
    with c1:
        categorias = ["Todas"] + sorted([str(c) for c in inv_completo["Categoria"].dropna().unique() if str(c)]) if not inv_completo.empty else ["Todas"]
        cat_sel = st.selectbox("Filtrar por categoría", categorias)
    with c2:
        sucursales = ["Todas"] + sorted([str(x) for x in inv_completo["Sucursal"].dropna().unique() if str(x)]) if not inv_completo.empty else ["Todas"]
        suc_sel = st.selectbox("Filtrar por sucursal", sucursales)

    # Una sola lectura de conteos para toda la lista (evita consultar Google
    # Sheets producto por producto).
    claves_contadas = set()
    nombres_contados = set()
    detalle_conteos = {}
    try:
        _conteos = sv.conteos_vigentes(sv.cargar_conteos())
        if _conteos is not None and not _conteos.empty and "IdSesion" in _conteos.columns:
            _conteos = _conteos[_conteos["IdSesion"].astype(str) == str(sesion["IdSesion"])]
            for _, _r in _conteos.iterrows():
                _detalle = {
                    "fisico": _r.get("StockFisico", 0),
                    "persona": _r.get("NombreUsuario", _r.get("Usuario", _r.get("UsuarioConteo", "Sin dato"))),
                }
                for _col in ("CodigoBarras", "CodigoProducto"):
                    _v = limpiar_codigo(_r.get(_col, ""))
                    if _v:
                        claves_contadas.add(_v.casefold())
                        detalle_conteos[_v.casefold()] = _detalle
                _nom = str(_r.get("Producto", "")).strip().casefold()
                if _nom:
                    nombres_contados.add(_nom)
                    detalle_conteos["nombre:" + _nom] = _detalle
    except Exception as _exc:
        st.warning(f"No se pudo consultar el estado de los conteos: {_exc}")

    df = _mod.buscar_productos(texto)
    if cat_sel != "Todas":
        df = df[df["Categoria"] == cat_sel]
    if suc_sel != "Todas":
        df = df[df["Sucursal"] == suc_sel]

    if df.empty:
        st.info("No se encontraron productos.")
    else:
        st.caption(f"Mostrando {len(df):,} resultado(s). Los productos con borde verde ya fueron inventariados en esta sesión.")
        _ciego = _mod.conteo_ciego_usuario(st.session_state.usuario)
        for idx, producto in df.iterrows():
            codigo = limpiar_codigo(producto.get("CodigoBarras", ""))
            sku = limpiar_codigo(producto.get("CodigoProducto", ""))
            nombre = str(producto.get("Producto", "Sin nombre"))
            _clave_codigo = codigo.casefold() if codigo else ""
            _clave_sku = sku.casefold() if sku else ""
            _clave_nombre = "nombre:" + nombre.strip().casefold()
            _ya_contado = bool((_clave_codigo and _clave_codigo in claves_contadas) or
                               (_clave_sku and _clave_sku in claves_contadas) or
                               nombre.strip().casefold() in nombres_contados)
            _detalle = (detalle_conteos.get(_clave_codigo) or detalle_conteos.get(_clave_sku)
                        or detalle_conteos.get(_clave_nombre)) if _ya_contado else None
            _borde = "2px solid #16a34a" if _ya_contado else "1px solid #e5e7eb"
            _fondo = "#f0fdf4" if _ya_contado else "#ffffff"
            _marca = "<span style='display:inline-block;margin-left:8px;padding:3px 8px;border-radius:999px;background:#dcfce7;color:#166534;font-size:.72rem;font-weight:700;'>✓ INVENTARIADO</span>" if _ya_contado else ""
            _stock = "Oculto" if _ciego else f"{_mod.limpiar_numero(producto.get('StockSistema',0)):,.0f}"
            _linea_validacion = ""
            if _ya_contado and _detalle:
                _real = "Oculto" if _ciego else f"{_mod.limpiar_numero(_detalle.get('fisico', 0)):,.0f}"
                _persona = str(_detalle.get("persona", "Sin dato") or "Sin dato").strip()
                _linea_validacion = (
                    f"<div style='display:flex;flex-wrap:wrap;gap:7px;margin-top:10px;'>"
                    f"<span style='background:#fff;border:1px solid #d1d5db;border-radius:8px;padding:5px 9px;font-size:.82rem;color:#374151;'>Stock sistema: <b>{_stock}</b></span>"
                    f"<span style='background:#dcfce7;border:1px solid #86efac;border-radius:8px;padding:5px 9px;font-size:.82rem;color:#166534;'>Conteo real: <b>{_real}</b></span></div>"
                    f"<div style='color:#64748b;font-size:.8rem;margin-top:7px;'>Contado por: <b>{html.escape(_persona)}</b></div>"
                )
            st.markdown(
                f"<div style='background:{_fondo};border:{_borde};border-radius:16px;padding:16px 18px;margin:10px 0 6px;box-shadow:0 2px 7px rgba(0,0,0,.045);'>"
                f"<div style='font-weight:700;color:#172033;font-size:1.02rem;'>{html.escape(nombre)}{_marca}</div>"
                f"<div style='color:#737b87;font-size:.84rem;margin-top:6px;'>Código: {html.escape(str(producto.get('CodigoProducto','')))} · Barras: {html.escape(codigo)} · Stock: {_stock}</div>"
                f"{_linea_validacion}</div>",
                unsafe_allow_html=True,
            )
            _texto_boton = "Ver / seleccionar" if _ya_contado else "Seleccionar"
            if st.button(_texto_boton, key=f"sel_prod_{idx}_{codigo or sku}", use_container_width=True):
                st.session_state.producto_pendiente = producto.to_dict()
                st.session_state.codigo_pendiente = codigo or sku
                st.session_state.modo_inventario = "producto"
                st.rerun()

    if st.button("📷 Volver al escáner", use_container_width=True):
        st.session_state.modo_inventario = "scanner"
        st.rerun()

if _mod_conteo is not None:
    _mod_conteo.pantalla_busqueda = _pantalla_busqueda_con_estado

# ruta interna -> (nombre visible, pantalla). El orden es el orden del menú.
PRINCIPALES = {
    "Inicio": ("Panel", pantalla_inicio),
    "Precios": ("Consulta de precios", pantalla_precios),
    "Sesión": ("Conteo por sesión", pantalla_sesion),
    "Inventario": ("Inventario", pantalla_inventario),
    "Zonas": ("Zonas", pantalla_zonas),
    "Resultados": ("Resultados", pantalla_resultados),
    "Análisis": ("Análisis", pantalla_analisis),
}
AJUSTES = {
    "Importar datos": ("Importar datos", pantalla_importar),
    "Configuración": ("Configuración", pantalla_configuracion),
    "Administración": ("Usuarios y administración", pantalla_admin),
    "Seguridad y respaldos": ("Seguridad y respaldos", pantalla_seguridad_y_respaldo),
}
PAGINAS = {**PRINCIPALES, **AJUSTES}

CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Geist:wght@400;500;600;700&display=swap');
.stApp, .stApp input, .stApp button, .stApp button p, .stApp h1, .stApp h2, .stApp h3, .stApp label p { font-family: 'Geist', system-ui, sans-serif !important; }
.stApp { background: #fafafa; }
.stApp [data-testid="stSidebar"] { background: #fff; border-right: 1px solid #eaeaea; }
.stApp [data-testid="stSidebar"] [data-testid="stSidebarUserContent"] { padding-top: 0; }
.stApp [data-testid="stSidebar"] [data-testid="stVerticalBlock"] { gap: .15rem !important; }
.stApp [data-testid="stSidebar"] [data-testid="stButton"] button { min-height: 36px !important; border: 0 !important; border-radius: 6px !important; background: transparent !important; box-shadow: none !important; justify-content: flex-start !important; }
.stApp [data-testid="stSidebar"] [data-testid="stButton"] button * { color: #555 !important; font-weight: 500 !important; }
.stApp [data-testid="stSidebar"] [data-testid="stButton"] button:hover { background: #f5f5f5 !important; }
.stApp [data-testid="stSidebar"] [data-testid="stButton"] button[kind="primary"] { background: #f0f0f0 !important; }
.stApp [data-testid="stSidebar"] [data-testid="stButton"] button[kind="primary"] * { color: #000 !important; font-weight: 600 !important; }
.stApp [data-testid="stMain"] [data-testid="stButton"] button, .stApp [data-testid="stFormSubmitButton"] button { min-height: 42px; border-radius: 8px !important; border: 1px solid #eaeaea !important; background: #fff !important; box-shadow: none !important; }
.stApp [data-testid="stMain"] [data-testid="stButton"] button *, .stApp [data-testid="stFormSubmitButton"] button * { color: #171717 !important; }
.stApp { --rojo: #d32630; --rojo-oscuro: #a91b24; --verde: #2e7d32; --ambar: #8a5a00; }
.stApp [data-testid="stMain"] button[kind="primary"], .stApp [data-testid="stFormSubmitButton"] button { background: var(--rojo) !important; border-color: var(--rojo) !important; }
.stApp [data-testid="stMain"] button[kind="primary"]:hover, .stApp [data-testid="stFormSubmitButton"] button:hover { background: var(--rojo-oscuro) !important; }
.stApp [data-testid="stMain"] button[kind="primary"] *, .stApp [data-testid="stFormSubmitButton"] button * { color: #fff !important; }
.stApp [data-testid="stAlertContainer"]:has([data-testid="stAlertContentWarning"]) { background: #fff4d6; }
.stApp [data-testid="stAlertContentWarning"] * { color: var(--ambar) !important; }
.stApp [data-testid="stForm"], .stApp [data-testid="stMetric"], .stApp [data-testid="stMain"] [data-testid="stExpander"] details { background: #fff; border: 1px solid #eaeaea !important; border-radius: 12px !important; box-shadow: none !important; padding: 16px; }
.stApp [data-testid="stMain"] input { min-height: 46px; font-size: 17px; }
.marca { display: flex; align-items: center; gap: 10px; padding-bottom: 12px; margin-bottom: 10px; border-bottom: 1px solid #eaeaea; }
.marca img { width: 76px; height: 34px; object-fit: contain; }
.marca strong { display: block; color: #171717; font-size: .9rem; line-height: 1.3; }
.marca span { color: #666; font-size: .75rem; }
.titulo { color: #171717; font-size: 1.6rem; font-weight: 700; letter-spacing: -.03em; padding-bottom: 12px; border-bottom: 1px solid #eaeaea; }
.etiqueta { background: #fff; color: #171717; border: 1px solid #eaeaea; border-radius: 12px; padding: 24px; margin-bottom: 8px; }
.etiqueta h2 { font-size: 1.2rem; margin: 0; }
.etiqueta .precio { font-size: clamp(3.5rem, 10vw, 6rem); font-weight: 700; letter-spacing: -.04em; line-height: 1.15; }
.etiqueta small { font-size: .35em; margin-right: 8px; }
.premium-lecturas { display: grid; gap: 6px; }
.premium-lectura {
    display: flex; gap: 12px; align-items: center; justify-content: space-between;
    background: #fff; border: 1px solid #eaeaea; border-radius: 10px; padding: 11px 12px;
    color: #171717; min-width: 0;
}
.premium-lectura > div:first-child { min-width: 0; flex: 1; overflow-wrap: anywhere; }
.premium-lectura strong { font-size: .87rem; font-weight: 600; }
.premium-lectura span { display: block; color: #666; font-size: .75rem; overflow-wrap: anywhere; }
.premium-unidades { text-align: right; min-width: 72px; color: #2e7d32; font-size: .76rem; }
.premium-unidades b { font-size: 1.15rem; font-variant-numeric: tabular-nums; }
.premium-unidades span { color: #a91b24; }

.stApp [data-testid="stMain"] [data-testid="stMainBlockContainer"] { max-width: 100% !important; width: 100% !important; padding: 3.5rem 2.5rem 2rem !important; }
.stApp [data-testid="stSidebar"] [data-testid="stExpander"], .stApp [data-testid="stSidebar"] [data-testid="stExpander"] details, .stApp [data-testid="stSidebar"] [data-testid="stExpander"] summary { background: transparent !important; border: 0 !important; box-shadow: none !important; padding-left: 0 !important; padding-right: 0 !important; }
.stApp [data-testid="stSidebar"] [data-testid="stExpander"] summary { padding-left: 12px !important; }
.stApp [data-testid="stSidebar"] [data-testid="stButton"] button > div { width: 100%; justify-content: flex-start !important; text-align: left; }
.stApp [data-testid="stSidebar"] [data-testid="stButton"] button p { text-align: left; width: 100%; }
.stApp .titulo { margin: 0 0 14px; }
/* La navegación operativa queda oculta en escritorio. */
.stApp :is(.st-key-premium_movil_nav, [data-testid="stVerticalBlockBorderWrapper"]:has(> .st-key-premium_movil_nav)) {
    display: none !important;
}
@media (max-width: 767px) {
    .stApp [data-testid="stMain"] [data-testid="stMainBlockContainer"] {
        width: 100% !important;
        max-width: 100% !important;
        padding: 3.5rem 12px calc(24px + env(safe-area-inset-bottom, 0px)) !important;
        box-sizing: border-box !important;
    }
    /* Los grupos de columnas se convierten en una sola pila, salvo los
       accesos rápidos, para no comprimir formularios ni indicadores. */
    .stApp [data-testid="stMain"] [data-testid="stHorizontalBlock"] {
        display: flex !important;
        flex-direction: column !important;
        flex-wrap: nowrap !important;
        gap: .65rem !important;
        min-width: 0 !important;
        max-width: 100% !important;
    }
    .stApp [data-testid="stMain"] [data-testid="stHorizontalBlock"] > [data-testid="stColumn"] {
        width: 100% !important;
        max-width: 100% !important;
        min-width: 0 !important;
        flex: 1 1 auto !important;
    }
    .stApp :is(.st-key-premium_movil_nav, [data-testid="stVerticalBlockBorderWrapper"]:has(> .st-key-premium_movil_nav)) {
        display: flex !important;
        flex-direction: column !important;
        width: 100% !important;
        min-width: 0 !important;
    }
    .stApp [data-testid="stMain"] :is(.st-key-premium_movil_nav, [data-testid="stVerticalBlockBorderWrapper"]:has(> .st-key-premium_movil_nav)) {
        position: sticky;
        top: 3.75rem;
        z-index: 6;
        background: #fafafa;
        padding: 6px 0;
    }
    /* Si la clase de la clave está en el bloque interior, solo se fija el
       envoltorio exterior para que la barra no tenga dos niveles sticky. */
    .stApp [data-testid="stMain"] [data-testid="stVerticalBlockBorderWrapper"] > .st-key-premium_movil_nav {
        position: static;
        padding: 0;
    }
    .stApp .st-key-premium_movil_nav [data-testid="stHorizontalBlock"] {
        flex-direction: row !important;
        gap: 8px !important;
    }
    .stApp .st-key-premium_movil_nav [data-testid="stHorizontalBlock"] > [data-testid="stColumn"] {
        width: 0 !important;
        flex: 1 1 0 !important;
    }
    .stApp [data-testid="stMain"] :is([data-testid="stButton"], [data-testid="stFormSubmitButton"], [data-testid="stDownloadButton"]) {
        width: 100% !important;
        max-width: 100% !important;
        min-width: 0 !important;
    }
    .stApp :is([data-testid="stMain"], [data-testid="stSidebar"]) :is([data-testid="stButton"], [data-testid="stFormSubmitButton"], [data-testid="stDownloadButton"]) button {
        width: 100% !important;
        min-height: 46px !important;
        height: auto !important;
        white-space: normal !important;
        padding: 9px 12px !important;
        touch-action: manipulation;
    }
    .stApp :is([data-testid="stMain"], [data-testid="stSidebar"]) button p {
        white-space: normal !important;
        overflow-wrap: anywhere;
        line-height: 1.3;
    }
    .stApp [data-testid="stMain"] :is(input, textarea, [role="combobox"]) {
        font-size: 16px !important;
    }
    .stApp [data-testid="stMain"] :is([data-baseweb="input"], [data-baseweb="select"]) {
        min-height: 46px !important;
        max-width: 100%;
    }
    .stApp [data-testid="stMain"] :is([data-testid="stCheckbox"], [data-testid="stRadio"], [data-testid="stToggle"]) label {
        min-height: 44px;
        display: flex;
        align-items: center;
        padding: 5px 0;
    }
    .stApp [data-testid="stMain"] [role="radiogroup"] {
        flex-wrap: wrap;
    }
    .stApp [data-testid="stMain"] :is([data-testid="stForm"], [data-testid="stMetric"], [data-testid="stExpander"] details) {
        padding: 12px;
        min-width: 0;
        box-sizing: border-box;
    }
    .stApp [data-testid="stMain"] :is([data-testid="stMetricLabel"], [data-testid="stMetricValue"]) * {
        white-space: normal !important;
        overflow-wrap: anywhere;
    }
    .stApp [data-testid="stMain"] [data-testid="stMetricValue"] {
        font-size: clamp(1.35rem, 6vw, 2rem);
    }
    .stApp [data-testid="stMain"] :is([data-testid="stDataFrame"], [data-testid="stTable"], [data-testid="stPlotlyChart"], [data-testid="stElementContainer"]) {
        min-width: 0;
        max-width: 100%;
    }
    /* Las tablas nativas conservan su desplazamiento y sus columnas. */
    .stApp [data-testid="stMain"] [data-testid="stTable"] {
        overflow-x: auto;
    }
    .stApp [data-testid="stMain"] [data-testid="stText"] :is(pre, code, div) {
        white-space: pre-wrap !important;
        overflow-wrap: anywhere;
    }
    .stApp [data-testid="stSidebar"] {
        max-width: min(88vw, 340px) !important;
    }
    .stApp [data-testid="stMain"] .titulo {
        font-size: clamp(1.25rem, 5.5vw, 1.6rem);
        overflow-wrap: anywhere;
    }
    .stApp [data-testid="stMain"] .etiqueta {
        padding: 16px;
        overflow-wrap: anywhere;
    }
    .stApp [data-testid="stMain"] .etiqueta .precio {
        font-size: clamp(2.1rem, 10vw, 4.5rem);
        font-variant-numeric: tabular-nums;
        overflow-wrap: anywhere;
    }
}
.stApp [data-testid="stSidebar"] [data-testid="stButton"] button[kind="primary"] { background: #fdecee !important; box-shadow: inset 3px 0 0 var(--rojo) !important; }
.stApp [data-testid="stSidebar"] [data-testid="stButton"] button[kind="primary"] * { color: var(--rojo-oscuro) !important; }
.stApp [data-testid="stAlertContainer"]:has([data-testid="stAlertContentSuccess"]) { background: #e8f5e9; }
.stApp [data-testid="stAlertContentSuccess"] * { color: #1b5e20 !important; }
.stApp .titulo { border-bottom: 3px solid var(--rojo); }
.stApp .marca { flex-direction: column; text-align: center; gap: 6px; border-bottom: 3px solid var(--verde); }
.stApp .marca img { width: 160px; height: 64px; }
.stApp .marca strong { font-size: 1.05rem; }
.grupo { color: var(--verde); font-size: .72rem; font-weight: 700; letter-spacing: .08em; text-transform: uppercase; padding: 14px 12px 4px; }
.usuario { font-size: .85rem; color: #171717; padding: 0 12px 8px; }
.usuario span { display: block; color: #666; font-size: .72rem; }
.stApp [data-testid="stSidebar"] [data-testid="stMarkdownContainer"] { margin-bottom: 0 !important; }
.stApp [data-testid="stMain"] :is([data-testid="stButton"],[data-testid="stFormSubmitButton"],[data-testid="stDownloadButton"]) button:disabled {
    background: #f2f2f2 !important;
    border-color: #e3e3e3 !important;
    cursor: not-allowed;
}
.stApp [data-testid="stMain"] :is([data-testid="stButton"],[data-testid="stFormSubmitButton"],[data-testid="stDownloadButton"]) button:disabled * {
    color: #8a8a8a !important;
}
.stApp { background: #f7f7f5; }
.stApp [data-testid="stSidebar"] { background: #27536b; border-right: 0; }
.stApp [data-testid="stSidebar"] [data-testid="stButton"] button * { color: #e3eef4 !important; }
.stApp [data-testid="stSidebar"] [data-testid="stButton"] button:hover { background: #356780 !important; }
.stApp [data-testid="stSidebar"] [data-testid="stButton"] button[kind="primary"] { background: #f7f7f5 !important; box-shadow: none !important; }
.stApp [data-testid="stSidebar"] [data-testid="stButton"] button[kind="primary"] * { color: #1f1f1f !important; }
.stApp [data-testid="stSidebar"] :is(.grupo, .usuario, .usuario span, summary, summary *) { color: #cfe0ea !important; }
.stApp .marca { background: #fff; border: 0; border-radius: 12px; padding: 10px; margin-top: 8px; }
.stApp .titulo { color: #1f1f1f; border: 0; background: #fff; border-radius: 10px; padding: 14px 18px; }
.stApp [data-testid="stMain"] [data-testid="stMetric"] { border: 0 !important; }
.tablero { display: grid; gap: 14px; margin-bottom: 14px; color: #1f1f1f; }
.fila-kpi { grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); }
.fila-graf { grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)); }
.caja { background: #fff; border-radius: 12px; padding: 16px; min-width: 0; }
.kpi { border: 1px solid #b9d8d0; background: #f3faf8; }
.kpi.alerta { border-color: #e8bda8; background: #fdf4ef; }
.kpi b { display: block; font-size: 1.7rem; }
.dona { width: 150px; height: 150px; border-radius: 50%; margin: 14px auto; display: grid; place-items: center; }
.dona span { background: #fff; width: 96px; height: 96px; border-radius: 50%; display: grid; place-items: center; font-size: 1.4rem; font-weight: 700; }
.barra { display: grid; grid-template-columns: 38% 1fr auto; gap: 8px; align-items: center; font-size: .76rem; margin-top: 8px; }
.barra i { display: block; height: 9px; border-radius: 5px; background: #2e7d32; }
html body .stApp section[data-testid="stSidebar"][data-testid="stSidebar"] { background: #27536b !important; background-image: none !important; }
html body .stApp section[data-testid="stSidebar"] > div, html body .stApp [data-testid="stSidebarContent"] { background: transparent !important; }
html body .stApp section[data-testid="stSidebar"] [data-testid="stButton"] button { background: transparent !important; min-height: 34px !important; }
html body .stApp section[data-testid="stSidebar"] [data-testid="stButton"] button * { color: #eef6fa !important; opacity: 1 !important; }
html body .stApp section[data-testid="stSidebar"] [data-testid="stButton"] button[kind="primary"] { background: #f7f7f5 !important; }
html body .stApp section[data-testid="stSidebar"] [data-testid="stButton"] button[kind="primary"] * { color: #1f1f1f !important; }
.avatar { width: 58px; height: 58px; border-radius: 50%; background: #f7f7f5; color: #1f1f1f !important; display: grid; place-items: center; margin: 0 auto 6px; font-size: 1.4rem; font-weight: 700; }
.stApp .usuario { text-align: center; }
.tablero-2 { display: grid; grid-template-columns: minmax(0,1fr) minmax(0,1.3fr) minmax(0,1.3fr); gap: 14px; color: #1f1f1f; margin-bottom: 14px; }
.tablero-2 .top { grid-column: 3; grid-row: 1 / span 2; }
.tablero-2 .ancha { grid-column: 1 / span 2; }
.columnas { display: flex; align-items: flex-end; gap: 12px; height: 170px; margin-top: 12px; }
.columnas > div { flex: 1; min-width: 0; height: 100%; display: flex; flex-direction: column; justify-content: flex-end; text-align: center; font-size: .7rem; }
.columnas p { display: flex; align-items: flex-end; justify-content: center; gap: 3px; height: 140px; margin: 0; }
.columnas i { width: 40%; max-width: 22px; background: #2e7d32; border-radius: 4px 4px 0 0; }
.columnas i + i { background: #d32630; }
.columnas span { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
@media (max-width: 1100px) { .tablero-2 { grid-template-columns: minmax(0,1fr); } .tablero-2 > div { grid-column: auto !important; grid-row: auto !important; } }
img.avatar { object-fit: cover; width: 72px; height: 72px; display: block; }
html body .stApp [data-testid="stSidebar"] .usuario strong { color: #fff !important; }
html body .stApp section[data-testid="stSidebar"][data-testid="stSidebar"] { background: #fff !important; border-right: 1px solid #e8e8e8 !important; }
html body .stApp section[data-testid="stSidebar"] [data-testid="stButton"] button * { color: #333 !important; }
html body .stApp section[data-testid="stSidebar"] [data-testid="stButton"] button:hover { background: #f4f4f2 !important; }
html body .stApp section[data-testid="stSidebar"] [data-testid="stButton"] button[kind="primary"] { background: #d32630 !important; }
html body .stApp section[data-testid="stSidebar"] [data-testid="stButton"] button[kind="primary"] * { color: #fff !important; }
html body .stApp section[data-testid="stSidebar"] .grupo { color: #2e7d32 !important; }
html body .stApp section[data-testid="stSidebar"] .usuario strong { color: #1f1f1f !important; }
html body .stApp section[data-testid="stSidebar"] :is(.usuario span, summary, summary *) { color: #666 !important; }
html body .stApp section[data-testid="stSidebar"] .avatar { border: 3px solid #2e7d32; }
.stApp .titulo { border-left: 6px solid #d32630; color: #1f1f1f; }
.kpi, .kpi.alerta { border: 1px solid #e8e8e8; border-top: 4px solid #2e7d32; background: #fff; }
.kpi.alerta { border-top-color: #d32630; }
</style>
"""


# Ajustes de pantalla estrecha: la navegación no tapa el visor y los
# controles, precios y tablas permanecen dentro del ancho útil.
CSS_MOVIL_FINAL = """
<style>
.stApp iframe[title*="premium_camera_movil"] {
    width:100%!important;max-width:100%!important;display:block;border:0!important;
}
.stApp [class*="st-key-camera_"] {width:100%!important;min-width:0!important;max-width:100%!important;}
.stApp [class*="st-key-camera_"] [data-testid="stCustomComponentV1"] {max-width:100%;min-width:0;}
@media (max-width:900px) {
    html {-webkit-text-size-adjust:100%;text-size-adjust:100%;}
    .stApp :is([data-testid="stMain"],[data-testid="stMainBlockContainer"],.block-container) {min-width:0!important;max-width:100%!important;}
    .stApp [data-testid="stMainBlockContainer"] {
        padding: max(3.4rem,calc(env(safe-area-inset-top,0px) + 3rem)) max(12px,env(safe-area-inset-right,0px)) calc(28px + env(safe-area-inset-bottom,0px)) max(12px,env(safe-area-inset-left,0px))!important;
        width:100%!important;box-sizing:border-box!important;overflow-x:clip!important;
    }
    .stApp [data-testid="stMain"] :is([data-testid="stVerticalBlock"],[data-testid="stVerticalBlockBorderWrapper"],[data-testid="stElementContainer"],[data-testid="stColumn"],[data-testid="stCustomComponentV1"],[data-testid="stMarkdownContainer"],[data-testid="stForm"],[data-testid="stExpander"],[data-testid="stDataFrame"],[data-testid="stDataEditor"],[data-testid="stPlotlyChart"]) {min-width:0!important;max-width:100%!important;box-sizing:border-box!important;}
    .stApp [data-testid="stMain"] [data-testid="stHorizontalBlock"] {flex-direction:column!important;flex-wrap:nowrap!important;align-items:stretch!important;gap:8px!important;}
    .stApp [data-testid="stMain"] [data-testid="stHorizontalBlock"] > [data-testid="stColumn"] {width:100%!important;flex:1 1 auto!important;min-width:0!important;max-width:100%!important;}
    .stApp :is(.st-key-premium_movil_nav,[data-testid="stVerticalBlockBorderWrapper"]:has(> .st-key-premium_movil_nav)) {display:flex!important;position:static!important;top:auto!important;padding:0!important;z-index:auto!important;background:transparent!important;min-width:0!important;width:100%!important;}
    .stApp [data-testid="stMain"] .st-key-premium_movil_nav [data-testid="stHorizontalBlock"] {flex-direction:row!important;gap:6px!important;}
    .stApp [data-testid="stMain"] .st-key-premium_movil_nav [data-testid="stHorizontalBlock"] > [data-testid="stColumn"] {flex:1 1 0!important;width:0!important;min-width:0!important;}
    .stApp .st-key-premium_movil_nav button {padding:8px 4px!important;min-height:48px!important;}
    .stApp .st-key-premium_movil_nav button p {font-size:.82rem!important;line-height:1.1!important;}
    .stApp [data-testid="stMain"] button {white-space:normal!important;overflow-wrap:anywhere!important;min-height:46px;}
    .stApp [data-testid="stMain"] :is(input,textarea,[role="combobox"]) {font-size:16px!important;max-width:100%!important;}
    .stApp [data-testid="stMain"] :is([data-baseweb="input"],[data-baseweb="select"],[data-testid="stNumberInput"],[data-testid="stDateInput"],[data-testid="stTextInput"]) {min-width:0!important;max-width:100%!important;}
    .stApp [data-testid="stMain"] [data-testid="stMarkdownContainer"] :is(p,li,h1,h2,h3,h4) {overflow-wrap:anywhere;}
    .stApp [data-testid="stMain"] :is(.card,.mobile-note,.price-hero,.price-info-item,.etiqueta,.caja,.kpi) {max-width:100%!important;min-width:0!important;box-sizing:border-box!important;overflow-wrap:anywhere;}
    .stApp .price-hero {padding:20px 12px!important;}
    .stApp .price-value {font-size:clamp(2rem,10vw,3.4rem)!important;line-height:1.15!important;overflow-wrap:anywhere;}
    .stApp .price-label {font-size:clamp(1rem,5vw,1.3rem)!important;overflow-wrap:anywhere;}
    .stApp .price-info-grid {grid-template-columns:repeat(2,minmax(0,1fr))!important;gap:8px!important;}
    .stApp .price-info-item .val {overflow-wrap:anywhere;}
    .stApp .fila-kpi {grid-template-columns:repeat(2,minmax(0,1fr))!important;gap:8px!important;}
    .stApp .fila-kpi .caja {padding:12px!important;}
    .stApp .fila-kpi .kpi b {font-size:clamp(1.25rem,6vw,1.7rem)!important;}
    .stApp .fila-graf {grid-template-columns:minmax(0,1fr)!important;}
    .stApp .barra {grid-template-columns:minmax(0,1fr) minmax(0,1fr) auto;}
    .stApp .titulo {font-size:1.35rem!important;padding:10px 12px!important;margin:0!important;}
    .stApp [data-testid="stMain"] :is([data-testid="stTable"],[data-testid="stDataFrame"],[data-testid="stDataEditor"]) {overflow-x:auto!important;}
    .stApp [data-testid="stMain"] [data-testid="stTabs"] [role="tablist"] {max-width:100%;overflow-x:auto!important;}
    /* Streamlit desplaza el panel cerrado 300px. El ancho anterior de 330px
       dejaba 30px sobre la pantalla. Mantener igual el ancho y el desplazamiento. */
    .stApp [data-testid="stSidebar"] {width:300px!important;max-width:min(88vw,300px)!important;border-right:0!important;}
    .stApp .st-key-pm_precios [data-testid="stHorizontalBlock"] {flex-direction:row!important;gap:8px!important;}
    .stApp .st-key-pm_precios [data-testid="stHorizontalBlock"] > [data-testid="stColumn"] {flex:1 1 0!important;width:0!important;min-width:0!important;}
    .stApp .st-key-pm_precios :is([data-testid="stDivider"],[data-testid="stElementContainer"]:has(hr),[data-testid="stElementContainer"]:has(.mobile-note)) {display:none!important;}
    .stApp .st-key-pm_precios [data-testid="stButton"] button {padding:8px!important;}
    .stApp .st-key-pm_precios .mobile-note {font-size:.83rem!important;padding:8px!important;}
    .stApp .st-key-premium_portada {width:100%!important;max-width:420px!important;padding:16px!important;}
}
@media (max-width:900px) {
    html body .stApp [data-testid="stMain"] .st-key-pm_venc_tramos [data-testid="stHorizontalBlock"] {flex-direction:row!important;flex-wrap:wrap!important;}
    html body .stApp [data-testid="stMain"] .st-key-pm_venc_tramos [data-testid="stHorizontalBlock"] > [data-testid="stColumn"] {flex:1 1 calc(50% - 8px)!important;width:calc(50% - 8px)!important;}
}
@media(max-width:360px) {
    .stApp .price-info-grid {grid-template-columns:minmax(0,1fr)!important;}
    .stApp .st-key-premium_movil_nav button [data-testid="stIconMaterial"] {display:none!important;}
}
</style>
"""

# La portada se aplica únicamente mientras no hay una sesión autenticada.
# El módulo de acceso sigue siendo responsable de validar las credenciales,
# seleccionar la empresa y mantener todas las reglas de seguridad.
CSS_PORTADA = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Geist:wght@400;500;600;700&display=swap');
.stApp:has(.premium-login-brand) {
    --premium-red: #d32630;
    --premium-green: #2e7d32;
    background: #fafafa !important;
    background-image: none !important;
    color: #171717;
    font-family: 'Geist', system-ui, sans-serif !important;
}
.stApp:has(.premium-login-brand) [data-testid="stMain"],
.stApp:has(.premium-login-brand) [data-testid="stMainBlockContainer"] {
    background: transparent !important;
    background-image: none !important;
}
.stApp:has(.premium-login-brand) [data-testid="stMainBlockContainer"] {
    width: 100% !important;
    max-width: 100% !important;
    min-height: 90vh;
    min-height: 90dvh;
    padding: clamp(2.8rem, 6vh, 4.5rem) 1rem 1.5rem !important;
    box-sizing: border-box;
    display: flex;
    flex-direction: column;
    justify-content: center;
    align-items: center;
}
.stApp:has(.premium-login-brand) [data-testid="stMainBlockContainer"] > [data-testid="stVerticalBlock"] {
    width: 100% !important;
    align-items: center;
}
.stApp:has(.premium-login-brand) [data-testid="stMainBlockContainer"] > [data-testid="stVerticalBlock"] > [data-testid="stVerticalBlockBorderWrapper"] {
    width: 100%;
    max-width: 440px;
}
.stApp .st-key-premium_portada {
    width: 100% !important;
    max-width: 440px !important;
    margin: 0 auto !important;
    color: #171717 !important;
    border: 1px solid #eaeaea !important;
    background: #fff !important;
    background-image: none !important;
    border-radius: 16px !important;
    box-shadow: 0 8px 30px rgba(23,23,23,.045) !important;
    padding: clamp(20px, 4vw, 32px) !important;
    box-sizing: border-box !important;
}
.stApp .st-key-premium_portada [data-testid="stVerticalBlock"] {
    gap: .8rem !important;
}
.stApp .st-key-premium_portada :is(h1,h2,h3,p,label,input,button) {
    font-family: 'Geist', system-ui, sans-serif !important;
}
/* Neutraliza fondos y tamaños de los paneles decorativos del acceso anterior,
   sin cambiar el fondo de campos, botones ni mensajes de validación. */
.stApp .st-key-premium_portada :is(div,section)[class*="login-"]:not(.premium-login-brand):not(.premium-login-footer) {
    max-width: 100% !important;
    min-width: 0 !important;
    background-image: none !important;
    box-shadow: none !important;
}
.stApp .st-key-premium_portada :is(div,section)[class*="login-card"],
.stApp .st-key-premium_portada :is(div,section)[class*="login-shell"],
.stApp .st-key-premium_portada :is(div,section)[class*="login-panel"] {
    background: transparent !important;
    border: 0 !important;
    padding: 0 !important;
    margin: 0 !important;
    min-height: 0 !important;
}
.premium-login-brand {
    text-align: center;
    padding: 0 0 12px;
    border-bottom: 1px solid #eeeeee;
    margin: 0 0 4px;
}
.premium-login-brand img {
    display: block;
    width: 178px;
    max-width: 80%;
    height: 70px;
    object-fit: contain;
    margin: 0 auto 8px;
}
.premium-login-brand strong {
    display: block;
    font-weight: 700;
    font-size: 1.45rem;
    color: #d32630;
    letter-spacing: -.035em;
}
.premium-login-brand span {
    display: block;
    color: #666;
    font-size: .82rem;
    letter-spacing: .01em;
}
/* El acceso original usa columnas para la bienvenida y las credenciales.
   Solo se retira una columna promocional sin controles; no se oculta
   ninguna columna que contenga campos, botones o selectores. */
.stApp .st-key-premium_portada [data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"] [data-testid="stTextInput"]) {
    flex-direction: column !important;
    gap: .65rem !important;
    align-items: stretch !important;
}
.stApp .st-key-premium_portada [data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"] [data-testid="stTextInput"]) > [data-testid="stColumn"] {
    flex: 1 1 auto !important;
    width: 100% !important;
    min-width: 0 !important;
    max-width: 100% !important;
    background: transparent !important;
    box-shadow: none !important;
}
.stApp .st-key-premium_portada [data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"] [data-testid="stTextInput"]) > [data-testid="stColumn"]:first-child:not(:only-child):has(img):not(:has(input,button,select,textarea,a,[data-testid="stForm"],[data-testid="stExpander"],[data-testid="stSelectbox"],[data-testid="stCheckbox"],[data-testid="stRadio"])) {
    display: none !important;
}
.stApp .st-key-premium_portada :is([data-testid="stForm"],[data-testid="stVerticalBlockBorderWrapper"]) {
    background: transparent !important;
    background-image: none !important;
    border: 0 !important;
    box-shadow: none !important;
    padding: 0 !important;
}
.stApp .st-key-premium_portada :is(h1,h2,h3) {
    color: #171717 !important;
    font-size: 1.45rem !important;
    font-weight: 700 !important;
    letter-spacing: -.035em;
    line-height: 1.3 !important;
}
.stApp .st-key-premium_portada [data-testid="stWidgetLabel"] p {
    color: #171717 !important;
    font-weight: 600 !important;
    font-size: .88rem !important;
}
.stApp .st-key-premium_portada [data-baseweb="input"] {
    border-radius: 8px !important;
    border-color: #e5e5e5 !important;
    box-shadow: none !important;
    background: #fff !important;
}
.stApp .st-key-premium_portada [data-baseweb="input"]:focus-within {
    border-color: #d32630 !important;
    box-shadow: 0 0 0 2px rgba(211,38,48,.12) !important;
}
.stApp .st-key-premium_portada input {
    min-height: 46px !important;
    font-size: 16px !important;
    color: #171717 !important;
    background: #fff !important;
}
.stApp .st-key-premium_portada input::placeholder { color: #8a8a8a !important; }
.stApp .st-key-premium_portada :is([data-testid="stFormSubmitButton"],[data-testid="stButton"]) button {
    min-height: 46px !important;
    border-radius: 8px !important;
    font-weight: 600 !important;
    box-shadow: none !important;
}
.stApp .st-key-premium_portada :is([data-testid="stFormSubmitButton"],[data-testid="stButton"]) button:not(:disabled) {
    background: #d32630 !important;
    border: 1px solid #d32630 !important;
    color: #fff !important;
}
.stApp .st-key-premium_portada :is([data-testid="stFormSubmitButton"],[data-testid="stButton"]) button:not(:disabled) * { color: #fff !important; }
.stApp .st-key-premium_portada :is([data-testid="stFormSubmitButton"],[data-testid="stButton"]) button:not(:disabled):hover {
    background: #a91b24 !important;
    border-color: #a91b24 !important;
}
.stApp .st-key-premium_portada [data-testid="stExpander"] details {
    border: 1px solid #eaeaea !important;
    border-radius: 8px !important;
    background: #fff !important;
    color: #555 !important;
    box-shadow: none !important;
}
.premium-login-footer {
    text-align: center;
    color: #666;
    font-size: .78rem;
    padding: 2px 0;
}
@media (max-width: 767px) {
    .stApp:has(.premium-login-brand) [data-testid="stMainBlockContainer"] {
        padding: 3rem .8rem 1rem !important;
        justify-content: flex-start;
    }
    .stApp .st-key-premium_portada {
        padding: 20px !important;
        border-radius: 12px !important;
    }
    .premium-login-brand img { height: 56px; }
}
</style>
"""


def pantalla_login_premium():
    """Portada corporativa; conserva el formulario nativo y su autenticación."""
    st.markdown(CSS_PORTADA, unsafe_allow_html=True)
    st.markdown(CSS_MOVIL_FINAL, unsafe_allow_html=True)
    ruta = os.path.join(BASE_DIR, _est.logo_ruta) if _est.logo_ruta else ""
    nombre = html.escape(str(_est.nombre))
    logo = ""
    if os.path.isfile(ruta):
        try:
            tipo = mimetypes.guess_type(ruta)[0] or "image/png"
            with open(ruta, "rb") as f:
                datos = base64.b64encode(f.read()).decode("ascii")
            logo = f'<img src="data:{tipo};base64,{datos}" alt="{nombre}" style="width:178px;max-width:80%;height:70px;object-fit:contain">'
        except OSError:
            pass
    marca = logo or f"<strong>{nombre}</strong>"
    with st.container(key="premium_portada"):
        st.markdown(
            f'<div class="premium-login-brand">{marca}<span>Gestión interna</span></div>',
            unsafe_allow_html=True,
        )
        # Se ejecuta exactamente la función original: no se replica el login.
        pantalla_login()
    st.markdown(
        f'<div class="premium-login-footer">{nombre} · Plataforma de gestión</div>',
        unsafe_allow_html=True,
    )



@st.cache_resource
def _cerrojo():
    """Un solo candado compartido por todas las sesiones del servidor."""
    return threading.Lock()


def escribir_lista(lista):
    # Conserva una copia del catálogo local anterior a la unificación para
    # consulta/recuperación, sin utilizarlo como una segunda fuente de precios.
    anterior = leer_historial_lista()
    if "catalogo_anterior" not in lista:
        lista["catalogo_anterior"] = anterior.get("catalogo_anterior", {
            "fecha": anterior.get("fecha", ""), "productos": anterior.get("productos", {}),
            "extras": anterior.get("extras", {})
        })
    # Mantener metadatos de productos retirados aunque otra pantalla guarde solo activos.
    lista["extras"] = {**anterior.get("extras", {}), **lista.get("extras", {})}
    with open(ruta_lista() + ".tmp", "w", encoding="utf-8") as f:
        json.dump(lista, f, ensure_ascii=False)
    os.replace(ruta_lista() + ".tmp", ruta_lista())


def codigo_actual(codigo, lista):
    """Acepta el SKU o un código anterior y devuelve el código vigente."""
    vistos = set()
    while codigo not in lista["productos"] and codigo not in vistos:
        vistos.add(codigo)
        sku = next((k for k, e in lista.get("extras", {}).items() if e.get("sku", "").upper() == codigo), None)
        codigo = sku or lista.get("alias", {}).get(codigo, codigo)
    return codigo


def datos_producto(codigo, lista):
    nombre, precio = lista["productos"][codigo]
    return {"codigo": codigo, "nombre": nombre, "precio": precio,
            "categoria": lista.get("extras", {}).get(codigo, {}).get("categoria", "")}


def guardar_producto(anterior, nuevo, nombre, precio, categoria):
    """Corrección individual en Ajustes: actualiza la tabla oficial y conserva la bitácora."""
    if not permisos.tiene(st.session_state.usuario, "importar"):
        return "No tienes permiso para modificar el catálogo."
    with _cerrojo(), backend()._cerrojo:
        sv.cargar_inventario.clear()
        lista = leer_lista()
        productos = lista["productos"]
        extras = lista.setdefault("extras", {})
        if not nuevo or not nombre:
            return "El código y el nombre son obligatorios."
        if nuevo != anterior and nuevo in productos:
            return f"El código {nuevo} ya pertenece a «{productos[nuevo][0]}»."
        antes = datos_producto(anterior, lista) if anterior in productos else {}
        # No inventar stock ni costo para productos nuevos: el archivo de productos es el alta.
        if not antes:
            return "Para registrar un producto nuevo, inclúyelo en el archivo del catálogo de Ajustes."
        ws = tabla("inventario")
        grid = ws.get_all_values()
        head = grid[0]
        candidatos = [(i, dict(zip(head, r))) for i, r in enumerate(grid[1:], 2)
                      if clave_catalogo(dict(zip(head, r))) == anterior]
        if not candidatos:
            return "No se encontró el producto oficial con ese código."
        if len(candidatos)>1 and nuevo!=anterior:
            return "Puedes corregir el nombre, precio y categoría de la fila utilizada. Para cambiar el código, primero revisa los registros repetidos."
        i, reg = candidatos[-1]
        # Conserva el SKU y los datos de stock, costo y demás campos sin alterarlos.
        if nuevo != anterior:
            reg["CodigoBarras"] = nuevo
        reg.update(Producto=nombre, PrecioVenta=precio, Categoria=categoria)
        ws.update("A"+str(i), [[reg.get(c, "") for c in head]], value_input_option="RAW")
        sv.actualizar_datos()
        extra = extras.pop(anterior, {})
        clave = extra.get("sku") or extra.setdefault("id", anterior)
        if nuevo != anterior:
            productos.pop(anterior, None)
            lista.setdefault("alias", {})[anterior] = nuevo
        productos[nuevo] = [nombre, precio]
        fila = dict(extra.get("fila", {}))
        fila.update({"CODIGO BARRAS": reg.get("CodigoBarras", ""), "PRODUCTO": nombre,
                     "PRECIO VENTA": str(precio), "CATEGORÍA": categoria})
        extras[nuevo] = {**extra, "categoria": categoria, "fila": fila}
        despues = datos_producto(nuevo, lista)
        modificados = lista.setdefault("modificados", {})
        previo = modificados.get(clave)
        if previo:
            antes = previo["despues"] if previo["hecho"] else previo["antes"]
        if antes == despues:
            modificados.pop(clave, None)
        else:
            modificados[clave] = {"antes": antes, "despues": despues, "hecho": False,
                                  "fecha": ahora().strftime("%d/%m/%Y %H:%M"),
                                  "usuario": st.session_state.usuario.get("Usuario", "")}
        escribir_lista(lista)
        sv.registrar_auditoria("MODIFICACION_PRODUCTO", f"{anterior} → {nuevo} · {nombre}")
        st.session_state.pop("precio_producto", None)


def editor_producto(codigo):
    lista = leer_lista()
    existe = codigo in lista["productos"]
    nombre, precio = lista["productos"].get(codigo, ["", 0.0])
    extra = lista.get("extras", {}).get(codigo, {})
    es_admin = bool({"Importar datos", "Configuración"} & set(permitidas))
    # La versión en la clave refresca el formulario si el producto cambió.
    version = hashlib.sha1(f"{codigo}|{nombre}|{precio}|{extra}".encode()).hexdigest()[:8]
    with st.expander(f"Editar: {nombre}" if existe else f"Registrar el código {codigo}"):
        with st.form(f"editar_{version}"):
            n_nombre = st.text_input("Nombre y presentación (ej. Mazamorra 90 g)", nombre, key=f"n_{version}")
            n_codigo = st.text_input("Código de barras", codigo, key=f"c_{version}")
            n_categoria = st.text_input("Categoría", extra.get("categoria", ""), key=f"t_{version}")
            n_precio = st.number_input("Precio (S/)", min_value=0.0, value=float(precio), step=0.10,
                                       format="%.2f", disabled=not es_admin, key=f"r_{version}",
                                       help="Solo un administrador puede cambiar el precio.")
            if st.form_submit_button("Guardar cambios", type="primary", use_container_width=True):
                error = guardar_producto(codigo, n_codigo.strip().upper(), n_nombre.strip(),
                                         precio if not es_admin else round(n_precio, 4), n_categoria.strip())
                if error:
                    st.error(error)
                else:
                    st.session_state.aviso_edicion = "Producto guardado."
                    st.rerun()


ETIQUETAS = {"codigo": "Código de barras", "nombre": "Nombre", "precio": "Precio venta", "categoria": "Categoría"}
COLUMNAS = ["N", "CODIGO BARRAS", "SKU", "PRODUCTO", "VOLUMEN(m²)", "PESO(Kg)", "CATEGORÍA", "SUBCATEGORÍA",
            "PRECIO COMPRA", "PRECIO VENTA", "STOCK", "VENCIMIENTO", "CONTROL STOCK", "TIPO IMPUESTO"]


def marcar(clave):
    with _cerrojo():
        lista = leer_lista()
        lista["modificados"][clave]["hecho"] = st.session_state[f"h_{clave}"]
        escribir_lista(lista)


def pantalla_modificados():
    titulo_simple("Productos modificados")
    lista = leer_lista()
    modificados = lista.get("modificados", {})
    if not modificados:
        st.info("Todavía no hay productos modificados.")
        return
    ver_todos = st.checkbox("Mostrar también los ya actualizados en facturación")
    filas_excel = []
    for clave, m in reversed(list(modificados.items())):
        if m["hecho"] and not ver_todos:
            continue
        antes, despues = m["antes"], m["despues"]
        extra = lista.get("extras", {}).get(despues["codigo"], {})
        fila = {**extra.get("fila", {}), "N": len(filas_excel) + 1, "CODIGO BARRAS": despues["codigo"],
                "SKU": extra.get("sku", ""), "PRODUCTO": despues["nombre"],
                "CATEGORÍA": despues["categoria"], "PRECIO VENTA": despues["precio"]}
        filas_excel.append([fila.get(c, "") for c in COLUMNAS])
        with st.container(border=True):
            st.text(f"{despues['nombre']}  |  SKU: {extra.get('sku') or 'sin SKU'}")
            if not antes:
                st.text(f"PRODUCTO NUEVO, código {despues['codigo']}")
            for campo, etiqueta in ETIQUETAS.items():
                if antes and antes[campo] != despues[campo]:
                    st.text(f"{etiqueta}: {antes[campo] or '(vacío)'} → {despues[campo] or '(vacío)'}")
            st.caption(f"{m['fecha']} por {m['usuario']}")
            st.session_state[f"h_{clave}"] = m["hecho"]
            st.checkbox("Ya lo actualicé en facturación", key=f"h_{clave}", on_change=marcar, args=(clave,))
    if not filas_excel:
        st.success("No queda nada pendiente.")
        return
    salida = io.BytesIO()
    with pd.ExcelWriter(salida, engine="openpyxl") as libro:
        pd.DataFrame(filas_excel, columns=COLUMNAS).to_excel(libro, index=False, startrow=1, sheet_name="productos")
        libro.sheets["productos"]["A1"] = "LISTADO DE PRODUCTOS"
    st.download_button("Descargar estos productos (Excel)", salida.getvalue(), file_name="productos_modificados.xlsx",
                       use_container_width=True)
    st.download_button("Descargar reporte para archivo (Excel)",
                       excel_reporte({"Modificados": pd.DataFrame(filas_excel, columns=COLUMNAS)},
                                     "Reporte de productos modificados"),
                       file_name="reporte_modificados.xlsx", use_container_width=True)



def guardar_codigo_barras(anterior, nuevo):
    """Actualiza únicamente el código de barras del producto en el catálogo oficial."""
    if not permisos.tiene(st.session_state.usuario, "contar"):
        return "No tienes permiso para actualizar códigos de barras."
    anterior = limpiar_codigo(anterior).upper()
    nuevo = limpiar_codigo(nuevo).upper()
    if not anterior or not nuevo:
        return "Selecciona un producto e ingresa el nuevo código de barras."
    if anterior == nuevo:
        return "El nuevo código es igual al código actual."
    with _cerrojo(), backend()._cerrojo:
        sv.cargar_inventario.clear()
        lista = leer_lista(incluir_inactivos=True)
        if anterior not in lista.get("productos", {}):
            return "El producto ya no figura en el catálogo. Actualiza la pantalla e inténtalo nuevamente."
        extra = lista.get("extras", {}).get(anterior, {})
        sku = str(extra.get("sku", "")).strip()
        nombre = lista["productos"][anterior][0]

        ws = tabla("inventario")
        grid = ws.get_all_values()
        if not grid:
            return "La hoja de inventario está vacía."
        head = grid[0]
        if "CodigoBarras" not in head or "CodigoProducto" not in head:
            return "El catálogo no contiene las columnas CodigoBarras y CodigoProducto."
        idx_barra, idx_sku = head.index("CodigoBarras"), head.index("CodigoProducto")
        filas = []
        for i, row in enumerate(grid[1:], 2):
            row = row + [""] * max(0, len(head) - len(row))
            barra = limpiar_codigo(row[idx_barra]).upper()
            sku_fila = str(row[idx_sku]).strip()
            if (sku and sku_fila.upper() == sku.upper() and barra == anterior) or (not sku and barra == anterior):
                filas.append((i, row))
        if not filas:
            return "No se encontró la fila oficial del producto. No se realizó ningún cambio."

        # Un código no puede quedar asignado a otro SKU/producto.
        for i, row in enumerate(grid[1:], 2):
            row = row + [""] * max(0, len(head) - len(row))
            existente = limpiar_codigo(row[idx_barra]).upper()
            otro_sku = str(row[idx_sku]).strip()
            if existente == nuevo and (not sku or otro_sku.upper() != sku.upper()):
                return f"El código {nuevo} ya está asignado a otro producto (SKU: {otro_sku or 'sin SKU'})."

        # Actualiza las filas que representan exactamente ese SKU y código anterior.
        for numero, row in filas:
            row[idx_barra] = nuevo
            ws.update(f"A{numero}", [row], value_input_option="RAW")

        # Mantiene la referencia histórica de conteos y registra una bitácora exclusiva.
        lista.setdefault("alias", {})[anterior] = nuevo
        extra = lista.setdefault("extras", {}).pop(anterior, extra)
        fila = dict(extra.get("fila", {}))
        fila["CODIGO BARRAS"] = nuevo
        extra["fila"] = fila
        lista["extras"][nuevo] = extra
        registro_id = hashlib.sha1(f"{sku}|{anterior}|{nuevo}|{ahora().isoformat()}".encode()).hexdigest()[:16]
        lista.setdefault("codigos_barras", {})[registro_id] = {
            "anterior": anterior, "nuevo": nuevo, "sku": sku, "nombre": nombre,
            "fecha": ahora().strftime("%d/%m/%Y %H:%M"),
            "usuario": st.session_state.usuario.get("Usuario", ""), "hecho": False
        }
        escribir_lista(lista)
        sv.actualizar_datos()
        sv.registrar_auditoria("CAMBIO_CODIGO_BARRAS", f"{anterior} → {nuevo} · {nombre} · SKU {sku}")
        st.session_state.pop("precio_producto", None)
    return None


def pantalla_actualizar_codigo_barras():
    """Búsqueda manual y corrección de código durante el flujo de inventario."""
    if not permisos.tiene(st.session_state.usuario, "contar"):
        return
    lista = leer_lista(incluir_inactivos=True)
    productos = lista.get("productos", {})
    if not productos:
        return
    with st.expander("¿No puedes escanear? Buscar producto y actualizar código de barras", expanded=False):
        st.caption("Busca el producto por nombre o código. Esta opción solo cambia el código de barras; conserva el resto de sus datos.")
        consulta = st.text_input("Buscar producto", key="pm_buscar_producto_codigo",
                                 placeholder="Escribe el nombre, SKU o código actual")
        q = limpio(consulta.strip())
        opciones = []
        for cod, datos_prod in productos.items():
            nombre = str(datos_prod[0])
            sku = str(lista.get("extras", {}).get(cod, {}).get("sku", ""))
            texto = f"{nombre} · {cod}" + (f" · SKU {sku}" if sku else "")
            if not q or q in limpio(f"{nombre} {cod} {sku}"):
                opciones.append((texto, cod))
        opciones.sort(key=lambda x: limpio(x[0]))
        if not opciones:
            st.warning("No encontramos productos con esa búsqueda.")
            return
        etiquetas = [x[0] for x in opciones]
        elegido = st.selectbox("Selecciona el producto", etiquetas, index=None,
                               placeholder="Selecciona un producto", key="pm_producto_codigo_sel")
        if elegido:
            anterior = dict(opciones)[elegido]
            nombre, _ = productos[anterior]
            sku = lista.get("extras", {}).get(anterior, {}).get("sku", "")
            st.info(f"Producto: **{nombre}**  ·  Código actual: `{anterior}`  ·  SKU: `{sku or 'Sin SKU'}`")
            with st.form("pm_form_cambio_codigo_barras"):
                nuevo = st.text_input("Nuevo código de barras", placeholder="Escribe o pega el nuevo código")
                confirmar = st.checkbox("Confirmo que el nuevo código corresponde a este producto.")
                enviar = st.form_submit_button("Guardar nuevo código", type="primary", use_container_width=True)
            if enviar:
                if not confirmar:
                    st.error("Confirma que el código corresponde al producto.")
                else:
                    error = guardar_codigo_barras(anterior, nuevo)
                    if error:
                        st.error(error)
                    else:
                        st.success("Código de barras actualizado. Se agregó al reporte para actualizar Negosy.")
                        st.session_state.pop("pm_producto_codigo_sel", None)
                        st.session_state.pop("pm_buscar_producto_codigo", None)
                        st.rerun()


def marcar_codigo_barras(registro_id):
    with _cerrojo():
        lista = leer_historial_lista()
        registro = lista.get("codigos_barras", {}).get(registro_id)
        if registro:
            registro["hecho"] = bool(st.session_state.get(f"pm_cb_hecho_{registro_id}", False))
            escribir_lista(lista)


def pantalla_codigos_barras():
    titulo_simple("Códigos de barras actualizados")
    lista = leer_historial_lista()
    registros = lista.get("codigos_barras", {})
    if not registros:
        st.info("Todavía no se han cambiado códigos de barras desde el inventario.")
        return
    ver_todos = st.checkbox("Mostrar también los códigos ya actualizados en Negosy", key="pm_cb_ver_todos")
    pendientes = [(rid, r) for rid, r in reversed(list(registros.items())) if ver_todos or not r.get("hecho")]
    if not pendientes:
        st.success("No quedan códigos pendientes de actualizar en Negosy.")
        return
    st.caption("Este reporte contiene exclusivamente cambios de códigos de barras. No incluye cambios de precios ni otras ediciones.")
    filas = []
    for rid, r in pendientes:
        filas.append({"Producto": r.get("nombre", ""), "SKU": r.get("sku", ""),
                      "Código anterior": r.get("anterior", ""), "Código nuevo": r.get("nuevo", ""),
                      "Fecha": r.get("fecha", ""), "Usuario": r.get("usuario", ""),
                      "Actualizado en Negosy": "Sí" if r.get("hecho") else "No"})
        with st.container(border=True):
            st.markdown(f"**{r.get('nombre', 'Producto')}**")
            st.write(f"SKU: {r.get('sku') or 'Sin SKU'}")
            st.write(f"Código anterior: `{r.get('anterior', '')}` → Código nuevo: `{r.get('nuevo', '')}`")
            st.caption(f"{r.get('fecha', '')} · {r.get('usuario', '')}")
            st.session_state[f"pm_cb_hecho_{rid}"] = bool(r.get("hecho"))
            st.checkbox("Ya actualicé este código en Negosy", key=f"pm_cb_hecho_{rid}",
                        on_change=marcar_codigo_barras, args=(rid,))
    df = pd.DataFrame(filas)
    st.dataframe(df, hide_index=True, use_container_width=True)
    salida = io.BytesIO()
    with pd.ExcelWriter(salida, engine="openpyxl") as libro:
        df.to_excel(libro, index=False, sheet_name="Codigos de barras")
    st.download_button("Descargar lista para Negosy (Excel)", salida.getvalue(),
                       file_name="codigos_barras_actualizados.xlsx",
                       mime=MIME_EXCEL, use_container_width=True)

def pdf_etiquetas(etiquetas):
    """Etiquetas de 5 x 2 cm en A4. Recibe (nombre, precio, código, con_barras)."""
    from reportlab.graphics.barcode import code128
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm
    from reportlab.lib.utils import simpleSplit
    from reportlab.pdfbase.pdfmetrics import stringWidth
    from reportlab.pdfgen import canvas

    salida = io.BytesIO()
    pdf = canvas.Canvas(salida, pagesize=A4)
    ancho, alto, columnas, filas = 50 * mm, 20 * mm, 4, 14
    margen_x, margen_y = (A4[0] - columnas * ancho) / 2, (A4[1] - filas * alto) / 2
    for i, (nombre, precio, codigo, barras) in enumerate(etiquetas):
        pos = i % (columnas * filas)
        if i and not pos:
            pdf.showPage()
        x = margen_x + (pos % columnas) * ancho
        y = A4[1] - margen_y - (pos // columnas + 1) * alto
        centro = x + ancho / 2
        pdf.setLineWidth(0.4)
        pdf.rect(x, y, ancho, alto)  # línea de corte
        pdf.setFont("Helvetica-Bold", 6.5)
        for n, linea in enumerate(simpleSplit(nombre.upper(), "Helvetica-Bold", 6.5, ancho - 4 * mm)[:2]):
            pdf.drawCentredString(centro, y + alto - 2.8 * mm - n * 2.4 * mm, linea)
        texto = f"S/ {precio:,.2f}"
        grande = 17 if barras else 25
        grande *= min(1, (ancho - 4 * mm) / stringWidth(texto, "Helvetica-Bold", grande))
        pdf.setFont("Helvetica-Bold", grande)
        pdf.drawCentredString(centro, y + (9 if barras else 4.5) * mm, texto)
        if barras:
            # Code 128 imprime el código exacto, sea de barras o SKU.
            modulo = 0.33 * mm
            dibujo = code128.Code128(codigo, barWidth=modulo, barHeight=5 * mm, quiet=0)
            if dibujo.width > ancho - 6 * mm:
                modulo *= (ancho - 6 * mm) / dibujo.width
                dibujo = code128.Code128(codigo, barWidth=modulo, barHeight=5 * mm, quiet=0)
            dibujo.drawOn(pdf, centro - dibujo.width / 2, y + 3 * mm)
            pdf.setFont("Helvetica", 5)
            pdf.drawCentredString(centro, y + 1 * mm, codigo)
    pdf.save()
    return salida.getvalue()


def agregar_etiquetas(codigos):
    actuales = st.session_state.get("etq", [])
    st.session_state.etq = list(dict.fromkeys(actuales + codigos))


def marcar_precios(claves):
    with _cerrojo():
        lista = leer_lista()
        for clave in claves:
            lista["precios"][clave]["hecho"] = True
        escribir_lista(lista)


def imprimir_cambiados(codigos):
    st.session_state.etq = codigos
    ir("Etiquetas")


def pantalla_cambios():
    titulo_simple("Cambios de precio")
    lista = leer_lista()
    pendientes = {k: m for k, m in lista.get("precios", {}).items() if not m["hecho"] and m["codigo"] in lista["productos"]}
    if not pendientes:
        st.info("No hay cambios pendientes. Aparecen al subir un listado con precios distintos al anterior.")
        return
    filas = []
    for clave, m in pendientes.items():
        (costo_antes, venta_antes), (costo, venta) = m["antes"], m["ahora"]
        sugerido, aviso = None, "Revisar"
        if venta <= costo:
            aviso = "Venta igual o menor al costo"
        elif costo > costo_antes + 0.005 and venta <= venta_antes + 0.005:
            aviso = "Costo mayor: revisar precio de venta"
        elif abs(venta - venta_antes) >= 0.005:
            aviso = "Precio de venta actualizado: imprimir etiqueta"
        if costo > costo_antes + 0.005 and costo_antes > 0:
            # Mismo porcentaje de ganancia que antes, redondeado hacia arriba a 10 céntimos.
            objetivo = math.ceil(round(costo * venta_antes / costo_antes * 10, 4)) / 10
            sugerido = objetivo if objetivo > venta + 0.005 else None
        filas.append({"clave": clave, "Aviso": aviso, "Producto": m["nombre"], "Costo antes": costo_antes,
                      "Costo ahora": costo, "Venta antes": venta_antes, "Venta ahora": venta,
                      "Ganancia": venta - costo, "Venta sugerida": sugerido, "Revisado": False})
    tabla = pd.DataFrame(filas).sort_values("Ganancia").set_index("clave")
    dinero = {c: st.column_config.NumberColumn(format="S/ %.2f")
              for c in ("Costo antes", "Costo ahora", "Venta antes", "Venta ahora", "Ganancia", "Venta sugerida")}
    editada = st.data_editor(tabla, column_config=dinero, disabled=[c for c in tabla.columns if c != "Revisado"],
                             hide_index=True, use_container_width=True)
    revisados = list(editada.index[editada["Revisado"]])
    st.button(f"Marcar como revisados ({len(revisados)})", on_click=marcar_precios, args=(revisados,),
              disabled=not revisados)
    cambiados = [m["codigo"] for m in pendientes.values()
                 if abs(m["ahora"][1] - m["antes"][1]) >= 0.005 and m["codigo"] in lista["productos"]]
    st.button(f"Imprimir etiquetas de los que cambiaron de venta ({len(cambiados)})", type="primary",
              on_click=imprimir_cambiados, args=(cambiados,), disabled=not cambiados)


@st.cache_data(show_spinner="Preparando las etiquetas...", max_entries=4)
def pdf_completo(etiquetas):
    return pdf_etiquetas(etiquetas)


def alternar_etiqueta(codigo):
    if st.session_state[f"ck_{codigo}"]:
        agregar_etiquetas([codigo])
    else:
        st.session_state.etq = [c for c in st.session_state.etq if c != codigo]


def vista_etiqueta(nombre, precio, codigo):
    barras = ""
    try:
        from reportlab.graphics import renderSVG
        from reportlab.graphics.barcode import createBarcodeDrawing
        dibujo = createBarcodeDrawing("Code128", value=codigo, barHeight=30, barWidth=1, humanReadable=False)
        svg = renderSVG.drawToString(dibujo).encode("utf-8")
        barras = (f'<img src="data:image/svg+xml;base64,{base64.b64encode(svg).decode()}" '
                  'style="height:28px;max-width:100%">')
    except ImportError:
        pass  # el aviso de instalación aparece al generar el PDF
    return ('<div style="background:#fff;color:#000;text-align:center;padding:3px;aspect-ratio:5/2;max-width:300px;margin:auto;overflow:hidden">'
            f'<div style="font-weight:700;font-size:.65rem;line-height:1.2;height:2.4em;overflow:hidden">{html.escape(nombre.upper())}</div>'
            f'<div style="font-weight:700;font-size:1.4rem;line-height:1.2">S/ {precio:,.2f}</div>'
            f'{barras}<div style="font-size:.6rem;line-height:1.2">{html.escape(codigo)}</div></div>')


def pantalla_etiquetas():
    titulo_simple("Etiquetas de góndola")
    lista = leer_lista()
    productos = lista["productos"]
    if not productos:
        st.info("Primero sube el listado de productos en «Ajustes → Importar datos».")
        return
    _, conflictos = diagnostico_duplicados()
    if conflictos:
        st.caption("Los códigos con discrepancias usan la última fila. Revisa los casos en Ajustes antes de imprimir etiquetas.")
    st.session_state.etq = [c for c in st.session_state.get("etq", []) if c in productos]
    con_barras = st.checkbox("Incluir código de barras", value=True, key="etq_barras")
    todas = tuple((v[0], v[1], k, con_barras) for k, v in sorted(productos.items(), key=lambda x: x[1][0].casefold())
                  if v[1] > 0)
    with st.expander(f"Todas las etiquetas ({len(todas)}, {math.ceil(len(todas) / 56)} hojas)"):
        if st.checkbox("Preparar PDF completo", key="etq_pdf_completo", disabled=not todas):
            try:
                st.download_button("Descargar todas las etiquetas (PDF)", pdf_completo(todas),
                                   file_name="todas_las_etiquetas.pdf", mime="application/pdf",
                                   use_container_width=True)
            except ImportError:
                st.error("No se pudo generar el PDF. Contacte al administrador.")
    pendientes = [m["despues"]["codigo"] for m in lista.get("modificados", {}).values() if not m["hecho"]]
    pendientes = [c for c in pendientes if c in productos]
    st.button(f"Agregar los modificados ({len(pendientes)})", on_click=agregar_etiquetas,
              args=(pendientes,), disabled=not pendientes)
    palabras = limpio(st.text_input("Buscar por nombre o código", key="etq_buscar")).split()
    visibles = [k for k, v in productos.items()
                if all(p in limpio(f"{v[0]} {k} {lista.get('extras', {}).get(k, {}).get('sku', '')}") for p in palabras)]
    if not visibles:
        st.warning("No hay productos con esa búsqueda.")
    paginas = max(1, (len(visibles) + 11) // 12)
    st.session_state.etq_pag = min(st.session_state.get("etq_pag", 1), paginas)
    pagina = st.number_input(f"Página (de {paginas})", 1, paginas, key="etq_pag")
    en_pagina = visibles[(pagina - 1) * 12:pagina * 12]
    a, b = st.columns(2)
    a.button("Marcar toda la página", on_click=agregar_etiquetas, args=(en_pagina,), use_container_width=True)
    b.button("Quitar todas las marcas", on_click=st.session_state.update, kwargs={"etq": []},
             use_container_width=True)
    for inicio in range(0, len(en_pagina), 3):
        for columna, k in zip(st.columns(3), en_pagina[inicio:inicio + 3]):
            nombre, precio = productos[k]
            with columna.container(border=True):
                st.markdown(vista_etiqueta(nombre, precio, k), unsafe_allow_html=True)
                st.session_state[f"ck_{k}"] = k in st.session_state.etq
                st.checkbox("Imprimir", key=f"ck_{k}", on_change=alternar_etiqueta, args=(k,))
    elegidos = st.session_state.etq
    if not elegidos:
        st.caption("Marca los productos que quieras imprimir.")
        return
    st.subheader(f"Para imprimir: {len(elegidos)}")
    st.caption("Tamaño de cada etiqueta: 5 cm de ancho x 2 cm de alto (56 por hoja A4).")
    tabla = st.data_editor(
        pd.DataFrame([(productos[k][0], productos[k][1], 1, True) for k in elegidos],
                     columns=["Producto", "Precio", "Copias", "Código de barras"]),
        column_config={"Copias": st.column_config.NumberColumn(min_value=1, max_value=100, step=1, required=True)},
        disabled=["Producto", "Precio"], hide_index=True, use_container_width=True,
        key="tabla_etq_" + hashlib.sha1("|".join(elegidos).encode()).hexdigest()[:8])
    etiquetas = [(productos[k][0], productos[k][1], k, bool(barras))
                 for k, copias, barras in zip(elegidos, tabla["Copias"], tabla["Código de barras"])
                 for _ in range(int(copias))]
    try:
        pdf = pdf_etiquetas(etiquetas)
    except ImportError:
        st.error("No se pudo generar el PDF. Contacte al administrador.")
        return
    st.download_button(f"Descargar {len(etiquetas)} etiquetas (PDF)", pdf, file_name="etiquetas.pdf",
                       mime="application/pdf", type="primary", use_container_width=True)


PLANTILLA = [
    "NOMBRE PRODUCTO*", "PRECIO DE VENTA*", "CÓDIGO DE BARRAS(1)", "PRECIO DE COMPRA", "ALMACEN(2)",
    "CONTROL STOCK(3)", "CANTIDAD(4)", "SKU(5)", "UNIDAD MEDIDA(6)", "TIPO IMPUESTO(7)", "TIPO PRODUCTO(8)",
    "CATEGORIA(9)", "FECHA VENCIMIENTO(9)", "GANANCIA DESEADA(10)", "COD. DIGEMID(11)",
    "PRECIO EMPAQUE DIGEMID(12)", "UNIDAD MEDIDA-2(13)", "CANTIDAD-2(14)", "PRECIO DE VENTA-2(15)",
    "UNIDAD MEDIDA-3(16)", "CANTIDAD-3(17)", "PRECIO DE VENTA-3(18)", "SUBCATEGORÍA(19)", "CÓDIGO SUNAT(20)",
    "REFERENCIA(21)"]


def resumir(entradas, lista):
    """Une las lecturas: código -> [unidades buenas, unidades vencidas, vencimiento más próximo]."""
    resumen = {}
    for codigo, cantidad, *resto in entradas:
        vencido, fecha, vencidas = resto + [False, "", 0][len(resto):]
        r = resumen.setdefault(codigo_actual(codigo, lista), [0, 0, ""])
        r[1 if vencido else 0] += cantidad
        r[1] += vencidas
        if fecha and not vencido:
            r[2] = min(r[2] or fecha, fecha)
    return resumen


def archivos_conteo(lista):
    rutas = [os.path.join(BASE_DIR, n) for n in lista.get("conteos", [])]
    return [r for r in rutas if os.path.isfile(r)]


def registrar_conteo(ruta):
    with _cerrojo():
        lista = leer_lista()
        nombre = os.path.basename(ruta)
        if nombre not in lista.setdefault("conteos", []):
            lista["conteos"].append(nombre)
            escribir_lista(lista)


def reiniciar_inventario():
    with _cerrojo():
        for ruta in archivos_conteo(leer_lista()):
            os.replace(ruta, f"{ruta}.{ahora().strftime('%Y%m%d%H%M%S')}.bak")
    st.session_state.confirmar_cierre = False


def excel(hojas):
    salida = io.BytesIO()
    with pd.ExcelWriter(salida, engine="openpyxl") as libro:
        for nombre, tabla in hojas.items():
            tabla.to_excel(libro, sheet_name=nombre, index=False)
    return salida.getvalue()


def datos_de_sesion(id_sesion, lista):
    """Catálogo al abrir la sesión y cantidades contadas (incluye zonas y reconteos)."""
    productos, extras = {}, {}
    for r in sv.universo_sesion(id_sesion).to_dict("records"):
        k = codigo_vencimiento(r.get("CodigoBarras") or r.get("CodigoProducto"), r.get("CodigoProducto"), lista)
        productos[k] = [str(r.get("Producto", "")), a_precio(r.get("PrecioVenta", ""))]
        extras[k] = {"sku": str(r.get("CodigoProducto", "")), "categoria": str(r.get("Categoria", "")),
                     "fila": {"STOCK": str(r.get("StockSistema", "")), "PRECIO COMPRA": str(r.get("CostoUnitario", ""))}}
    fechas = {}
    for (k, dia, _), r in vigentes_vencimiento(registros_vencimiento(), lista).items():
        if (cantidad_vencimiento(r.get("Cantidad")) or 0) > 0:
            fechas[k] = min(fechas.get(k, dia), dia)
    historico = {**lista, "productos": productos, "extras": extras}
    df = sv.conteos_vigentes(sv.cargar_conteos())
    entradas = []
    for r in df[df["IdSesion"].astype(str) == str(id_sesion)].to_dict("records"):
        k = codigo_vencimiento(r.get("CodigoBarras") or r.get("CodigoProducto"), r.get("CodigoProducto"), historico)
        entradas.append([k, float(r["StockFisico"]), False, fechas[k].isoformat() if k in fechas else "", 0])
    return historico, entradas


def pantalla_cierre():
    titulo_simple("Cierre de inventario")
    lista = leer_lista()
    sesiones = sv.cargar_sesiones()
    opciones = {}
    if not sesiones.empty:
        for r in reversed(sesiones.to_dict("records")):
            opciones[str(r["IdSesion"])] = f"{r['NombreSesion']} · {r['FechaInicio']} · {r['Estado']}"
    if archivos_conteo(lista):
        opciones["lector"] = "Conteo anterior (lector)"
    if not opciones:
        st.info("Todavía no hay sesiones de inventario.")
        return
    origen = st.selectbox("Inventario a cerrar", list(opciones), format_func=opciones.get)
    if origen != "lector":
        lista, entradas = datos_de_sesion(origen, lista)
        conteo = resumir(entradas, lista)
        if not conteo:
            st.info("Esta sesión todavía no tiene productos contados.")
            return
        if "ABIERTA" in opciones[origen]:
            st.warning("La sesión sigue abierta. Ciérrala en «Sesiones» antes de descargar el reporte final.")
        st.caption("Stock comparado con el que había al abrir la sesión.")
    else:
        entradas = []
        for ruta in archivos_conteo(lista):
            with open(ruta, encoding="utf-8") as f:
                entradas += json.load(f)["hist"]
        historico = leer_lista(incluir_inactivos=True)
        # Un retirado que ya fue contado permanece visible en el cierre del lector;
        # no se agrega como faltante si nunca se contó.
        for codigo in resumir(entradas, historico):
            if codigo not in lista["productos"] and codigo in historico["productos"]:
                lista["productos"][codigo] = historico["productos"][codigo]
                lista["extras"][codigo] = historico["extras"][codigo]
        conteo = resumir(entradas, lista)
        if not conteo:
            st.info("El conteo anterior no tiene productos.")
            return
        st.caption(f"Stock comparado con {'el listado subido el ' + lista['fecha'] if lista.get('fecha') else 'el catálogo vigente'}. "
                   "Incluye los conteos de todos los usuarios.")
    completo = st.checkbox("El inventario fue completo: lo no escaneado cuenta como faltante")
    base = st.radio("Valorizar el desfase a", ["Precio de venta", "Precio de compra"], horizontal=True)
    compensar = st.checkbox("Restar los sobrantes del desfase")

    detalle, plantilla = [], []
    codigos = list(conteo) + ([k for k in lista["productos"] if k not in conteo] if completo else [])
    desconocidos = [k for k in conteo if k not in lista["productos"]]
    for k in codigos:
        if k not in lista["productos"]:
            continue
        nombre, venta = lista["productos"][k]
        extra = lista.get("extras", {}).get(k, {})
        fila = extra.get("fila", {})
        buenos, vencidos, fecha = conteo.get(k, [0, 0, ""])
        stock = pd.to_numeric(fila.get("STOCK"), errors="coerce")
        stock = 0 if pd.isna(stock) else max(float(stock), 0)
        compra = a_precio(fila.get("PRECIO COMPRA", ""))
        precio = venta if base == "Precio de venta" else compra
        # Lo vencido que se retiró no es faltante.
        faltante = max(stock - buenos - vencidos, 0)
        sobrante = max(buenos + vencidos - stock, 0)
        detalle.append({"Código": k, "Producto": nombre, "Stock sistema": stock, "Contado": buenos,
                        "Vencidos": vencidos, "Faltante": faltante, "Sobrante": sobrante,
                        "Monto faltante": round(faltante * precio, 2), "Monto sobrante": round(sobrante * precio, 2),
                        "Valor vencido": round(vencidos * precio, 2)})
        if not fecha:
            try:
                fecha = datetime.datetime.strptime(fila.get("VENCIMIENTO", ""), "%d-%m-%Y").date().isoformat()
            except ValueError:
                fecha = ""
        impuesto = fila.get("TIPO IMPUESTO", "").lower()
        nueva = dict.fromkeys(PLANTILLA, "")
        nueva.update({
            "NOMBRE PRODUCTO*": nombre, "PRECIO DE VENTA*": venta,
            "CÓDIGO DE BARRAS(1)": "" if k == extra.get("sku", "").upper() else k,
            "PRECIO DE COMPRA": compra,
            "CONTROL STOCK(3)": "no" if fila.get("CONTROL STOCK", "").lower() == "no" else "si",
            "CANTIDAD(4)": int(buenos) if float(buenos).is_integer() else buenos,
            "SKU(5)": extra.get("sku", ""),
            "TIPO IMPUESTO(7)": next((n for t, n in (("exonerado", 20), ("inafecto", 30), ("gravado", 10))
                                      if t in impuesto), ""),
            "TIPO PRODUCTO(8)": 1, "CATEGORIA(9)": extra.get("categoria", ""),
            "FECHA VENCIMIENTO(9)": fecha.replace("-", "/"), "SUBCATEGORÍA(19)": fila.get("SUBCATEGORÍA", "")})
        plantilla.append(nueva)

    tabla = pd.DataFrame(detalle)
    if tabla.empty:
        st.warning("Los códigos contados no están en la lista. Regístralos en «Conteo con lector».")
        return
    faltante, sobrante = tabla["Monto faltante"].sum(), tabla["Monto sobrante"].sum()
    desfase = max(faltante - sobrante, 0) if compensar else faltante
    a, b, c = st.columns(3)
    a.metric("Desfase a descontar", f"S/ {desfase:,.2f}")
    b.metric("Vencidos (no se descuenta)", f"S/ {tabla['Valor vencido'].sum():,.2f}")
    c.metric("Sobrantes", f"S/ {sobrante:,.2f}")
    if desconocidos:
        st.warning(f"{len(desconocidos)} códigos no están en la lista y no se incluyen: "
                   + ", ".join(desconocidos[:10]))
    sin_contar = len([k for k in lista["productos"] if k not in conteo])
    if not completo and sin_contar:
        st.warning(f"{sin_contar} productos no se han escaneado y no entran en este cálculo.")
    st.dataframe(tabla, hide_index=True, use_container_width=True)

    nombres = st.text_area("Trabajadores que asumen el desfase (uno por línea)", key="trabajadores")
    trabajadores = [n.strip() for n in nombres.splitlines() if n.strip()]
    reparto = pd.DataFrame({"Trabajador": trabajadores,
                            "Descuento": round(desfase / len(trabajadores), 2) if trabajadores else []})
    if trabajadores:
        st.dataframe(reparto, hide_index=True, use_container_width=True)
    st.download_button("Descargar reporte de desfase (Excel)", excel_reporte({"Detalle": tabla, "Descuento": reparto.assign(Firma="")},
                                     "Reporte de desfase de inventario", firmas=True),
                       file_name="desfase.xlsx", use_container_width=True)
    st.download_button("Descargar plantilla para el sistema (Excel)",
                       excel({"Campos": pd.DataFrame(plantilla, columns=PLANTILLA)}),
                       file_name="importar_productos.xlsx", type="primary", use_container_width=True)
    if origen == "lector":
        st.divider()
        confirmar = st.checkbox("Ya descargué el reporte y la plantilla", key="confirmar_cierre")
        st.button("Empezar un inventario nuevo", on_click=reiniciar_inventario, disabled=not confirmar)


def validar_lectura_escaner(codigo, cantidad, vencidas, vence, hoy, permitir_cero=False):
    """Devuelve una lectura válida o un mensaje de error, sin tocar el almacenamiento."""
    codigo = str(codigo or "").strip().upper()
    if not codigo:
        return None, "Ingresa o escanea un código de barras."
    cantidad, vencidas = int(cantidad), int(vencidas)
    if cantidad < (0 if permitir_cero else 1) or vencidas < 0 or vencidas > cantidad:
        return None, "Las vencidas no pueden ser más que el total. No se agregó."
    buenas = cantidad - vencidas
    if buenas and vence and vence < hoy:
        return None, "Esa fecha ya pasó. Pon esas unidades como vencidas. No se agregó."
    return [codigo, buenas, False, vence.isoformat() if vence and buenas else "", vencidas], None


# Escáner responsive: reutiliza el motor local de streamlit-qrcode-scanner,
# no necesita otro paquete; no descarga scripts de internet ni envía imágenes.
_CAMARA_HTML = r"""<!doctype html>
<html lang="es">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>Cámara de códigos de barras</title>
<style>
*{box-sizing:border-box}
html,body{margin:0;padding:0;width:100%;max-width:100%;background:transparent;font:15px system-ui,-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;color:#202020}
#app{width:100%;max-width:520px;margin:0 auto;border:1px solid #dededc;background:#fff;border-radius:12px;padding:12px;display:grid;gap:10px}
#reader{position:relative!important;width:100%!important;max-width:100%;min-width:0;overflow:hidden;border:0!important;border-radius:8px;background:#101820;color:white;line-height:0}
#reader video{display:block!important;max-width:100%!important;width:100%!important;height:auto!important;object-fit:contain;position:relative!important;top:0!important;left:0!important}
#reader canvas{max-width:100%}
#reader[hidden],button[hidden],label[hidden]{display:none!important}
#status{margin:0;font-size:13px;line-height:1.4;color:#555;overflow-wrap:anywhere}
#status.error{color:#a91b24}
.actions{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:8px}
button,label.photo{width:100%;min-height:48px;border:1px solid #e2e2e2;background:#fff;border-radius:8px;color:#222;font:600 14px system-ui,sans-serif;display:flex;align-items:center;justify-content:center;gap:6px;padding:10px 6px;cursor:pointer;text-align:center;touch-action:manipulation}
#stop{grid-column:1/-1}
button.primary{background:#d32630;border-color:#d32630;color:#fff}
button:disabled,label.disabled{opacity:.5;cursor:default}
button:focus-visible,label.photo:focus-within{outline:3px solid #27536b;outline-offset:2px}
#file{position:absolute;width:1px;height:1px;opacity:0;pointer-events:none}
@media(max-width:330px){#app{padding:8px}.actions{grid-template-columns:1fr}}
</style>
<script src="html5-qrcode.min.js"></script>
</head>
<body><main id="app">
<div id="reader" hidden></div>
<p id="status" role="status" aria-live="polite">Usa la cámara trasera y coloca el código de barras dentro del recuadro.</p>
<div class="actions" id="actions">
<button id="start" class="primary" type="button">Abrir cámara</button>
<button id="stop" type="button" hidden>Cerrar cámara</button>
<label class="photo" id="photo">Leer una foto<input type="file" id="file" accept="image/*"></label>
</div>
</main>
<script>
(() => {
  const $ = id => document.getElementById(id);
  const root=$("app"), view=$("reader"), start=$("start"), stop=$("stop"), photo=$("photo"), file=$("file"), status=$("status");
  let scanner=null, state="idle", generation=0, lastHeight=0, sent=false, parentDisabled=false;
  let lastAuto="", blocked="", seenBlocked=0, source="camara", autoTimer=null;
  function emit(type,data={}){window.parent.postMessage({isStreamlitMessage:true,type,...data},"*")}
  function size(){
    const height=Math.ceil(root.getBoundingClientRect().height)+2;
    if(height!==lastHeight){lastHeight=height;emit("streamlit:setFrameHeight",{height})}
  }
  if(window.ResizeObserver)new ResizeObserver(size).observe(root);
  window.addEventListener("resize",size);
  function msg(text,error=false){status.textContent=text;status.classList.toggle("error",error);requestAnimationFrame(size)}
  function buttons(mode){
    state=mode; const idle=mode==="idle";
    start.hidden=!idle;stop.hidden=idle;stop.disabled=mode==="stopping"||mode==="starting"||mode==="photo";
    start.disabled=parentDisabled;file.disabled=!idle||parentDisabled;
    photo.classList.toggle("disabled",file.disabled);
    photo.hidden=!idle;
    requestAnimationFrame(size);
  }
  function releaseTracks(){
    for(const video of view.querySelectorAll("video")){
      const stream=video.srcObject;
      if(stream&&stream.getTracks)stream.getTracks().forEach(track=>track.stop());
    }
  }
  async function release(target){
    if(!target)return;
    try{if(target.isScanning)await target.stop()}catch(e){releaseTracks()}
    try{target.clear()}catch(e){}
  }
  async function close(text="Cámara cerrada. Puedes volver a escanear.",error=false){
    clearTimeout(autoTimer);const ticket=++generation, old=scanner;
    scanner=null;buttons("stopping");releaseTracks();
    await release(old);
    if(ticket!==generation)return;
    view.hidden=true;view.replaceChildren();buttons("idle");msg(text,error);
  }
  function readable(err){
    const detail=String(err||"");
    if(/NotAllowed|Permission|denied|dismissed|SecurityError/i.test(detail))return "No se autorizó la cámara. Habilita el permiso del navegador o utiliza una foto.";
    if(/NotFound|DevicesNotFound|Overconstrained/i.test(detail))return "No se encontró una cámara disponible. Prueba con una foto o escribe el código.";
    if(/NotReadable|TrackStart|in use/i.test(detail))return "La cámara está ocupada. Cierra otras aplicaciones y vuelve a intentar.";
    return "No se pudo abrir la cámara. Prueba otra vez, usa una foto o escribe el código.";
  }
  function makeScanner(){
    const f=window.Html5QrcodeSupportedFormats;
    const formats=f?["EAN_13","EAN_8","UPC_A","UPC_E","CODE_128","CODE_39","CODE_93","ITF","QR_CODE","DATA_MATRIX"].map(k=>f[k]).filter(v=>v!==undefined):undefined;
    return new Html5Qrcode("reader",formats?{formatsToSupport:formats,verbose:false}:{verbose:false});
  }
  async function decoded(text,ticket){
    text=String(text||"").trim();
    if(!text||ticket!==generation||sent||parentDisabled)return;
    if(blocked && text===blocked){seenBlocked=Date.now();return}
    blocked="";sent=true;
    try{navigator.vibrate?.(65)}catch(e){}
    // Return each individual scan once, even when the same barcode is scanned again.
    const evento=Date.now().toString(36)+"-"+Math.random().toString(36).slice(2);
    await close("Código leído: "+text);
    emit("streamlit:setComponentValue",{value:{codigo:text,evento,origen:source},dataType:"json"});
  }
  async function openCamera(auto=false){
    if(state!=="idle"||parentDisabled)return;
    if(!window.isSecureContext||!navigator.mediaDevices?.getUserMedia){
      msg("La cámara requiere HTTPS y un navegador compatible. Puedes usar una foto o escribir el código.",true);return;
    }
    source="camara";if(auto!==true)blocked="";
    seenBlocked=Date.now();sent=false;const ticket=++generation;
    view.hidden=false;buttons("starting");msg("Abriendo cámara…");
    let current=null;
    try{
      current=makeScanner();scanner=current;
      const config={fps:10,qrbox:(w,h)=>({width:Math.max(1,Math.floor(w*.86)),height:Math.max(1,Math.min(Math.floor(h*.55),Math.floor(w*.36)))})};
      // No negative offsets or fixed iframe height. Let the camera use its actual aspect ratio.
      await current.start({facingMode:"environment"},config,(text)=>decoded(text,ticket),()=>{if(blocked && Date.now()-seenBlocked>1000)blocked=""});
      if(ticket!==generation){await release(current);return}
      const video=view.querySelector("video");
      if(video){video.setAttribute("playsinline","");video.setAttribute("webkit-playsinline","");video.muted=true;video.addEventListener("loadedmetadata",size,{once:true})}
      buttons("live");msg("Centra el código de barras, mantén el celular firme y acerca o aleja un poco.");
      setTimeout(()=>{if(state!=="live")return;try{const frame=window.frameElement;if(frame&&frame.getBoundingClientRect().bottom>window.parent.innerHeight)frame.scrollIntoView({block:"center",behavior:"smooth"})}catch(e){}},220);
    }catch(err){
      if(ticket!==generation){await release(current);return}
      await close(readable(err),true);
    }
  }
  async function scanPhoto(image){
    if(!image||state!=="idle"||parentDisabled)return;
    file.value="";source="foto";blocked="";sent=false;const ticket=++generation;
    view.hidden=false;buttons("photo");msg("Leyendo código de la foto…");
    try{
      scanner=makeScanner();
      const result=await scanner.scanFile(image,true);
      if(ticket===generation)await decoded(result,ticket);
    }catch(err){if(ticket===generation)await close("No se pudo leer el código de la foto. Intenta con más luz o acércate al código.",true)}
  }
  start.addEventListener("click",openCamera);
  stop.addEventListener("click",()=>close());
  file.addEventListener("change",()=>scanPhoto(file.files[0]));
  window.addEventListener("message",e=>{
    if(e.source!==window.parent||e.data?.type!=="streamlit:render")return;
    parentDisabled=Boolean(e.data.disabled);
    if(parentDisabled&&state!=="idle")close();
    start.disabled=parentDisabled;file.disabled=parentDisabled||state!=="idle";size();
    const args=e.data.args||{};
    if(args.auto_token && args.auto_token!==lastAuto){
      lastAuto=args.auto_token;blocked=String(args.ultimo_codigo||"");
      if(!parentDisabled&&state==="idle"&&!document.hidden){
        msg("Preparando siguiente lectura. Retira el producto anterior.");
        clearTimeout(autoTimer);autoTimer=setTimeout(()=>openCamera(true),650);
      }
    }
  });
  window.addEventListener("pagehide",()=>{clearTimeout(autoTimer);generation++;releaseTracks();release(scanner);scanner=null});
  document.addEventListener("visibilitychange",()=>{if(document.hidden)clearTimeout(autoTimer);if(document.hidden&&state!=="idle")close("Cámara pausada. Toca Abrir cámara para continuar.")});
  emit("streamlit:componentReady",{apiVersion:1});size();
})();
</script>
</body></html>
"""

@st.cache_resource(show_spinner=False)
def _componente_camara():
    from streamlit.components.v1 import declare_component
    spec = importlib.util.find_spec("streamlit_qrcode_scanner")
    if not spec or not spec.origin:
        raise RuntimeError("Falta la dependencia streamlit-qrcode-scanner.")
    motor = os.path.join(os.path.dirname(spec.origin), "frontend", "html5-qrcode.min.js")
    if not os.path.isfile(motor):
        raise RuntimeError("No se encontró el motor local de códigos de barras.")
    carpeta = tempfile.mkdtemp(prefix="premium_camera_")
    with open(os.path.join(carpeta, "index.html"), "w", encoding="utf-8") as archivo:
        archivo.write(_CAMARA_HTML)
    shutil.copyfile(motor, os.path.join(carpeta, "html5-qrcode.min.js"))
    return declare_component("premium_camera_movil", path=carpeta)


def camara_movil(key):
    """Cada foto/lectura entrega un evento único y no guarda cantidades."""
    try:
        with st.container(key="camera_"+key):
            auto = st.session_state.pop("pmcam_reabrir_"+key, None) or {}
            lectura = _componente_camara()(key="pmcam_"+key, default=None,
                                          auto_token=auto.get("token"), ultimo_codigo=auto.get("codigo"))
    except Exception:
        st.info("La cámara no está disponible. Puedes escribir el código o usar un lector físico.")
        return None
    if not isinstance(lectura, dict):
        return None
    evento = lectura.get("evento")
    estado = "pmcam_evento_"+key
    if not evento or evento == st.session_state.get(estado):
        return None
    st.session_state[estado] = evento
    st.session_state["pmcam_origen_"+key] = lectura.get("origen", "foto")
    codigo = limpiar_codigo(lectura.get("codigo", ""))
    # Las pantallas anteriores eliminaban lecturas iguales sucesivas por valor,
    # ahora el evento individual permite volver a escanear el mismo artículo.
    if key == "precio_barcode_scanner":
        st.session_state.pop("precio_ultimo_codigo_scan", None)
    elif key == "premium_barcode_scanner":
        st.session_state.pop("ultimo_codigo_scan", None)
    return codigo if codigo else None


def preparar_siguiente_lectura(key, codigo, continuo):
    origen = st.session_state.pop("pmcam_origen_"+key, None)
    if continuo and origen == "camara":
        st.session_state["pmcam_reabrir_"+key] = {
            "token": str(time.time_ns()), "codigo": str(codigo or "")
        }


# Las pantallas originales de precios y conteo por sesión invocan este
# servicio, conservando sus permisos, historial, modo manual y zonas.
try:
    import streamlit_qrcode_scanner as _scanner_original
    _scanner_original.qrcode_scanner = camara_movil
except ImportError:
    pass


def leer_eventos_lector(ruta):
    """Migra lecturas originales en memoria; no toca archivos hasta guardar."""
    if not os.path.isfile(ruta):
        return []
    with open(ruta, encoding="utf-8") as f:
        data = json.load(f)
    if "eventos" in data:
        return data["eventos"]
    return [{"lectura": r, "modo": "sumar", "fecha": ""} for r in data["hist"]]


def lecturas_vigentes_lector(eventos, lista):
    """Cada reemplazo afecta solo al archivo del contador que lo hizo.
    El historial original y las operaciones se conservan; hist es una
    proyección compatible con Panel, Cierre y exportaciones anteriores.
    """
    vigentes = []
    for evento in eventos:
        r = evento["lectura"]
        clave = codigo_actual(str(r[0]).upper(), lista)
        if evento["modo"] == "reemplazar":
            vigentes = [a for a in vigentes if codigo_actual(str(a[0]).upper(), lista) != clave]
        vigentes.append(r)
    return vigentes


def firma_producto_lector(eventos, codigo, lista):
    k = codigo_actual(str(codigo).upper(), lista)
    return json.dumps([e for e in eventos if codigo_actual(str(e["lectura"][0]).upper(), lista)==k],
                      ensure_ascii=False, sort_keys=True)


def escribir_eventos_lector(ruta, eventos, lista):
    with open(ruta+".tmp", "w", encoding="utf-8") as f:
        json.dump({"hist": lecturas_vigentes_lector(eventos, lista), "eventos": eventos}, f, ensure_ascii=False)
    os.replace(ruta+".tmp", ruta)


def pantalla_escaner():
    """Conteo rápido continuo sin modificar el stock registrado en Negosy."""
    if not permisos.tiene(st.session_state.usuario, "contar"):
        st.error("No tienes permiso para contar productos.")
        return
    titulo_simple("Conteo con lector")
    clave = hashlib.sha1(f"{empresa_id()}|{st.session_state.usuario}".encode()).hexdigest()[:16]
    ruta = os.path.join(BASE_DIR, f"escaner_{clave}.json")
    prefijo = f"esc_{clave}_"
    camkey = "lector_"+clave
    lista = leer_lista()
    historico = leer_lista(incluir_inactivos=True)
    nombres = {k:v[0] for k,v in historico["productos"].items()}
    if os.path.isfile(ruta):
        registrar_conteo(ruta)
    eventos = leer_eventos_lector(ruta)
    hist = lecturas_vigentes_lector(eventos, historico)
    resumen = resumir(hist, historico)
    ciego = sv.conteo_ciego_usuario(st.session_state.usuario)
    continuo = st.toggle("Conteo continuo con cámara", value=True, key="v21_continuo_"+clave,
                         help="Después de guardar una lectura de cámara, vuelve a abrirla automáticamente.")
    if st.session_state.pop(prefijo+"guardado", False):
        st.success("Conteo guardado. Continúa con el siguiente producto.")
    if "aviso_edicion" in st.session_state:
        st.success(st.session_state.pop("aviso_edicion"))

    campos={"codigo":"","cantidad":1,"vencidas":0,"vence":None}
    def limpiar_draft():
        for campo, valor in campos.items():
            st.session_state[prefijo+campo]=valor
        st.session_state.pop("v21_modo_"+clave,None)
        st.session_state.pop("v21_confirma_"+clave,None)
        st.session_state.pop("v21_firma_"+clave,None)
        st.session_state.pop("v21_draft_"+clave,None)

    if st.session_state.pop(prefijo+"limpiar", False):
        limpiar_draft()
    for campo, valor in campos.items():
        st.session_state.setdefault(prefijo+campo,valor)

    def codigo_manual_cambiado():
        st.session_state.pop("pmcam_origen_"+camkey,None)
        st.session_state.pop("pmcam_reabrir_"+camkey,None)
        st.session_state.pop("v21_modo_"+clave,None)
        st.session_state.pop("v21_firma_"+clave,None)
        st.session_state.pop("v21_draft_"+clave,None)
        for campo, valor in campos.items():
            if campo!="codigo":
                st.session_state[prefijo+campo]=valor

    if not str(st.session_state.get(prefijo+"codigo","")).strip():
        codigo_camara=camara_movil(camkey)
        if codigo_camara:
            st.session_state[prefijo+"codigo"]=codigo_camara
            st.rerun()
    codigo=st.text_input("Código de barras",placeholder="Escanea o escribe el código",
                         key=prefijo+"codigo",on_change=codigo_manual_cambiado).strip().upper()
    if codigo:
        k=codigo_actual(codigo,historico)
        activo=k in lista["productos"]
        if k in historico["productos"] and not activo:
            st.warning("Este producto está inactivo en Negosy. No se registrará un conteo nuevo.")
        else:
            st.markdown(f'<div class="premium-lectura"><div><strong>{html.escape(nombres.get(k,"Producto no encontrado"))}</strong><span>{html.escape(k)}</span></div></div>',unsafe_allow_html=True)
            if not activo:
                st.warning("Código no encontrado en el catálogo. Se conservará la lectura para revisión.")
            anterior=resumen.get(k)
            firma=firma_producto_lector(eventos,k,historico)
            draft="v21_draft_"+clave
            if st.session_state.get(draft)!=k:
                st.session_state[draft]=k
                st.session_state["v21_firma_"+clave]=firma
                st.session_state.pop("v21_modo_"+clave,None)
            if anterior is not None:
                if not ciego:
                    st.caption(f"Tu conteo vigente: {anterior[0]:g} buenas y {anterior[1]:g} vencidas.")
                else:
                    st.caption("Este producto ya aparece en tu conteo.")
                modo=st.radio("¿Qué deseas hacer?",["Sumar","Reemplazar"],index=None,key="v21_modo_"+clave,
                              on_change=lambda: st.session_state.update({prefijo+"cantidad":1,prefijo+"vencidas":0,"v21_confirma_"+clave:False}),
                              horizontal=True,help="Sumar añade unidades a tu conteo. Reemplazar corrige tu total, sin borrar el historial ni otros usuarios.")
            else:
                modo="Sumar"
            if modo:
                with st.form("escaneo_v21",clear_on_submit=False):
                    cantidad=st.number_input("Cantidad adicional encontrada" if modo=="Sumar" and anterior is not None else "Cantidad total encontrada",
                                              min_value=0 if modo=="Reemplazar" else 1,step=1,key=prefijo+"cantidad")
                    vencidas=st.number_input("De ellas, ¿cuántas están vencidas?",min_value=0,step=1,key=prefijo+"vencidas")
                    vence=st.date_input("Vencimiento (opcional)",value=None,format="DD/MM/YYYY",
                                        min_value=datetime.date(2020,1,1),max_value=datetime.date(2045,12,31),key=prefijo+"vence")
                    confirm=True
                    if modo=="Reemplazar":
                        confirm=st.checkbox("Confirmo reemplazar mi cantidad anterior (incluido cero).",key="v21_confirma_"+clave)
                    enviado=st.form_submit_button("Guardar y continuar",type="primary",use_container_width=True)
                if enviado:
                    entrada,error=validar_lectura_escaner(k,cantidad,vencidas,vence,hoy(),permitir_cero=modo=="Reemplazar")
                    if not confirm:
                        error="Confirma el reemplazo antes de guardar."
                    if error:
                        st.error(error)
                    else:
                        try:
                            with _cerrojo():
                                actual=leer_eventos_lector(ruta)
                                firma_actual=firma_producto_lector(actual,k,historico)
                                if firma_actual!=st.session_state.get("v21_firma_"+clave):
                                    st.session_state["v21_firma_"+clave]=firma_actual
                                    raise ValueError("El conteo cambió mientras lo revisabas. Verifica el total actualizado y vuelve a guardar.")
                                # Volver a leer catálogo oficial: no reactivar un código retirado durante el conteo.
                                actual_lista=leer_lista()
                                actual_historico=leer_lista(incluir_inactivos=True)
                                if k in actual_historico["productos"] and k not in actual_lista["productos"]:
                                    raise ValueError("El producto fue inactivado. No se guardó el conteo.")
                                actual.append({"lectura":entrada,"modo":modo.lower(),"fecha":ahora().isoformat()})
                                escribir_eventos_lector(ruta,actual,actual_historico)
                            st.session_state[prefijo+"limpiar"]=True
                            st.session_state[prefijo+"guardado"]=True
                            preparar_siguiente_lectura(camkey,k,continuo)
                            registrar_conteo(ruta)
                            st.rerun()
                        except ValueError as exc:
                            st.error(str(exc))
        if st.button("Cancelar / escanear otro",key="v21_cancelar_"+clave,use_container_width=True):
            st.session_state[prefijo+"limpiar"]=True
            st.session_state.pop("pmcam_origen_"+camkey,None)
            st.rerun()

    if not eventos:
        return
    st.divider()
    st.subheader("Últimos registros")
    tarjetas=[]
    for evento in reversed(eventos[-5:]):
        r=evento["lectura"]
        codigo_lectura,unidades,*datos=r
        cod_actual=codigo_actual(codigo_lectura,historico)
        es_vencida,_,retiradas=datos+[False,"",0][len(datos):]
        buenas,malas=(0,unidades) if es_vencida else (unidades,retiradas)
        accion="Reemplazó" if evento["modo"]=="reemplazar" else "Sumó"
        tarjetas.append('<div class="premium-lectura">'
                        f'<div><strong>{html.escape(nombres.get(cod_actual,cod_actual))}</strong><span>{html.escape(cod_actual)} · {accion}</span></div>'
                        f'<div class="premium-unidades"><b>{int(buenas)}</b> buenas'
                        +(f'<span>{int(malas)} vencidas</span>' if malas else '')+'</div></div>')
    st.markdown('<div class="premium-lecturas">'+''.join(tarjetas)+'</div>',unsafe_allow_html=True)
    if st.button("Deshacer último",use_container_width=True,key="v21_deshacer_"+clave):
        with _cerrojo():
            actual=leer_eventos_lector(ruta)
            if actual and actual==eventos:
                actual.pop()
                escribir_eventos_lector(ruta,actual,historico)
                st.session_state.pop("v21_draft_"+clave,None)
            else:
                st.warning("El conteo cambió. Revisa el último registro antes de deshacer.")
                st.stop()
        st.rerun()

    ultimo=codigo_actual(eventos[-1]["lectura"][0],historico)
    if "Importar datos" in permitidas and st.button("Corregir producto en Ajustes",key="editar_producto_ajustes"):
        st.session_state.catalogo_editar=ultimo
        ir("Importar datos")
        st.rerun()

    def fila(cod,total):
        e=historico.get("extras",{}).get(cod,{})
        stock=pd.to_numeric(e.get("fila",{}).get("STOCK"),errors="coerce")
        return (cod,e.get("sku",""),nombres.get(cod,"NO ENCONTRADO"),total,stock,resumen[cod][1],
                total+resumen[cod][1]-stock,"/".join(reversed(resumen[cod][2].split("-"))))
    filas=pd.DataFrame([fila(c,r[0]) for c,r in reversed(list(resumen.items()))],
                       columns=["Código","SKU","Producto","Cantidad","Stock sistema","Vencidos","Diferencia","Vence"])
    if ciego:
        filas=filas.drop(columns=["Stock sistema","Diferencia"])
    with st.expander("Conteo consolidado y descarga"):
        st.dataframe(filas,hide_index=True,use_container_width=True)
        st.download_button("Descargar conteo (Excel)",excel({"Conteo":filas}),file_name="conteo.xlsx",mime=MIME_EXCEL,use_container_width=True)
    if st.checkbox("Quiero borrar este conteo") and st.button("Borrar conteo"):
        with _cerrojo():
            if os.path.isfile(ruta):
                os.replace(ruta,f"{ruta}.{time.time_ns()}.bak")
        st.session_state[prefijo+"limpiar"]=True
        st.rerun()


def ruta_lista():
    return os.path.join(BASE_DIR, "lista_" + hashlib.sha1(str(empresa_id()).encode()).hexdigest()[:16] + ".json")


def leer_historial_lista():
    try:
        with open(ruta_lista(), encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return {"fecha": "", "productos": {}}


def clave_catalogo(p):
    return (limpiar_codigo(p.get("CodigoBarras", "")) or limpiar_codigo(p.get("CodigoProducto", ""))).upper()


# Premium Market opera una sola tienda. Los campos Sucursal antiguos se
# mantienen para compatibilidad histórica; no representan almacenes distintos.
SUCURSAL_UNICA = "Principal"

def filtrar_tienda_unica(df, usuario, columna="Sucursal"):
    # Los roles originales siguen controlando las pantallas y las escrituras.
    # No se excluyen registros de la misma tienda por nombres históricos.
    return df

permisos.filtrar_sucursales = filtrar_tienda_unica

# La tabla física conserva sus filas. Solo la vista de consumo omite códigos
# repetidos, siguiendo el mismo criterio del importador original (última fila).
_cargar_inventario_original = getattr(sv.cargar_inventario, "_pm_original", sv.cargar_inventario)

def estado_activo(estado):
    return str(estado).strip().upper() not in {"INACTIVO", "INACTIVA", "BAJA", "DESCONTINUADO", "0", "NO", "FALSE"}


def catalogo_sin_duplicados(incluir_inactivos=False):
    d = _cargar_inventario_original()
    if d.empty:
        return d
    claves = d.apply(clave_catalogo, axis=1)
    vista=d.loc[claves.eq("") | ~claves.duplicated(keep="last")].copy()
    vista["Sucursal"]=SUCURSAL_UNICA
    if not incluir_inactivos:
        vista = vista[vista["Estado"].map(estado_activo)].copy()
    return vista

catalogo_sin_duplicados._pm_original = _cargar_inventario_original
catalogo_sin_duplicados.clear = _cargar_inventario_original.clear
sv.cargar_inventario = catalogo_sin_duplicados
# Los módulos originales que importaron el servicio por nombre comparten la
# misma vista; no se modifican los archivos de la carpeta inventario.
for _nombre, _mod in list(sys.modules.items()):
    if _nombre.startswith("inventario.pantallas.") and _mod is not None:
        _fn = getattr(_mod, "cargar_inventario", None)
        if _fn is _cargar_inventario_original or getattr(_fn, "_pm_original", None) is _cargar_inventario_original:
            _mod.cargar_inventario = catalogo_sin_duplicados

def inventario_tienda_unica(inv,sucursal=""):
    if inv is None or inv.empty:
        return inv
    d=inv.copy()
    d["Sucursal"]=str(sucursal or SUCURSAL_UNICA)
    return d

def clave_producto_tienda_unica(df):
    return df.apply(clave_catalogo,axis=1).where(
        lambda x:x.ne(""),df["Producto"].astype(str).str.strip().str.upper())

_universo_original=getattr(sv.universo_sesion,"_pm_original",sv.universo_sesion)
def universo_tienda_unica(id_sesion,sucursal=""):
    d=_universo_original(id_sesion,sucursal)
    if d.empty:
        return d
    claves=clave_producto_tienda_unica(d)
    return d.loc[~claves.duplicated(keep="last")].copy()
universo_tienda_unica._pm_original=_universo_original

sv.inventario_de_sucursal=inventario_tienda_unica
sv.clave_producto=clave_producto_tienda_unica
sv.universo_sesion=universo_tienda_unica
for _nom,_modulo_tienda in list(sys.modules.items()):
    if _nom.startswith("inventario.pantallas.") and _modulo_tienda is not None:
        for _servicio in ("inventario_de_sucursal","clave_producto","universo_sesion"):
            if hasattr(_modulo_tienda,_servicio):
                setattr(_modulo_tienda,_servicio,getattr(sv,_servicio))

# Las sesiones anteriores conservan su sucursal de registro. El producto que
# se entrega al flujo de conteo nativo usa la misma referencia histórica.
from inventario.pantallas import conteo as _conteo_mod
_producto_nativo=getattr(_conteo_mod.pantalla_producto,"_pm_original",_conteo_mod.pantalla_producto)
def preferencia_continua_sesion():
    pref="v21_sesion_continuo_preferencia"
    widget="v21_continuo_sesion"
    st.session_state.setdefault(pref,True)
    def cambiar():
        st.session_state[pref]=st.session_state[widget]
    return st.toggle("Conteo continuo con cámara",value=st.session_state[pref],key=widget,on_change=cambiar)


def solicitud_independiente(sid,p):
    d=sv.solicitudes_producto(sid,p)
    if d.empty:
        return False
    r=d.iloc[-1]
    return str(r.get("Estado","")).upper()=="PENDIENTE" and str(r.get("Motivo","")) not in (
        "Diferencia crítica automática","Diferencia crítica después de sumar unidades")


def firma_conteo_sesion(previo):
    if previo is None:
        return None
    return tuple(str(previo.get(c,"")) for c in ("IdRegistro","FechaHora","Usuario","StockFisico","Observacion","Zona"))


def refrescar_conteo_sesion():
    # Servicios del repositorio; invalidar cachés antes de decidir el total.
    for nombre in ("cargar_sesiones","cargar_conteos","cargar_conteos_zona","cargar_zonas","cargar_control_reconteos"):
        cargador=getattr(sv,nombre,None)
        if cargador is not None:
            cargador.clear()


def registrar_fecha_conteo(p, fecha, cantidad, sumar):
    """Guarda en Vencimientos la fecha indicada al contar."""
    lista = leer_lista(True)
    codigo = codigo_vencimiento(p.get("CodigoBarras") or p.get("CodigoProducto"), p.get("CodigoProducto"), lista)
    previo = vigentes_vencimiento(registros_vencimiento(), lista).get((codigo, fecha, "")) or {}
    total = cantidad + (cantidad_vencimiento(previo.get("Cantidad")) or 0 if sumar else 0)
    guardar_vencimiento(codigo, fecha, "", total, "Registrado al contar", previo.get("IdRegistro", ""))


def producto_tienda_unica(producto,sesion):
    """Conteo V2.1 sobre servicios oficiales. Sumar guarda el total nuevo;
    reemplazar conserva la fila anterior como histórico de reconteo."""
    usuario=st.session_state.usuario
    if not permisos.tiene(usuario,"contar"):
        st.error("No tienes permiso para contar.")
        return
    p=dict(producto)
    p["Sucursal"]=str(sesion.get("Sucursal") or SUCURSAL_UNICA)
    sid=str(sesion["IdSesion"])
    codigo=limpiar_codigo(p.get("CodigoBarras","")) or limpiar_codigo(p.get("CodigoProducto",""))
    k=clave_catalogo(p) or str(p.get("Producto",""))
    zona=st.session_state.get("zona_activa","")
    if zona and sv.zona_usuario(sesion,usuario) is None:
        st.error("La zona seleccionada está finalizada o no te corresponde. Ve a Zonas.")
        return
    def previo_actual():
        return sv.ultimo_conteo_zona(sid,zona,p) if zona else sv.ultimo_conteo_producto(sid,p)
    previo=previo_actual()
    ciego=sv.conteo_ciego_usuario(usuario)
    stock=float(p.get("StockSistema",0) or 0)
    costo=float(p.get("CostoUnitario",0) or 0)
    ficha=hashlib.sha1(f"{sid}|{zona}|{k}".encode()).hexdigest()[:16]
    base="v21_sesion_"+ficha+"_"
    draft="v21_sesion_draft"
    if st.session_state.get(draft)!=ficha:
        st.session_state[draft]=ficha
        st.session_state[base+"firma"]=firma_conteo_sesion(previo)
        for c in ("modo","cantidad","motivo","verificado","critico","solicitar","vence"):
            st.session_state.pop(base+c,None)
    forzado=bool(st.session_state.get("reconteo_activo",False))
    if forzado and previo is None:
        # La vista de resultados pudo haberse quedado con una selección antigua.
        st.session_state.reconteo_activo=False
        forzado=False
    titulo_simple("Reconteo físico" if forzado else "Conteo físico")
    st.markdown(f'<div class="premium-lectura"><div><strong>{html.escape(str(p.get("Producto","")))}</strong>'
                f'<span>{html.escape(codigo)} · SKU {html.escape(str(p.get("CodigoProducto","")))}</span></div></div>',unsafe_allow_html=True)
    if zona:
        st.info(f"Zona activa: {zona} · Las cantidades de otras zonas no se modifican.")
    if not ciego:
        cols=st.columns(2)
        cols[0].metric("Stock sistema",f"{stock:g}")
        cols[1].metric("Costo unitario",f"S/ {costo:,.2f}")
    else:
        st.caption("Conteo ciego: el stock y los resultados anteriores permanecen ocultos.")
    continuo=preferencia_continua_sesion()
    pendiente=sv.solicitud_pendiente(sid,p)
    if previo is not None:
        anterior=float(previo.get("StockFisico",0) or 0)
        if not ciego:
            st.caption(f"Último conteo {'de esta zona' if zona else 'de la sesión'}: {anterior:g} unidades · {previo.get('NombreUsuario','')}")
        else:
            st.caption("Este producto ya tiene un conteo.")
        if pendiente:
            st.warning("Existe un reconteo pendiente. El reemplazo verifica nuevamente el total.")
        elif not ciego and sv.es_diferencia_critica(previo.get("StockSistema",0),anterior,previo.get("CostoUnitario",0)):
            if st.button("Solicitar reconteo por diferencia",key=base+"solicitar"):
                sv.solicitar_reconteo(sesion,p,usuario,"Diferencia crítica detectada")
                st.rerun()
        if forzado:
            modo="Reemplazar"
            st.caption("Verificación solicitada: ingresa el total físico correcto.")
        elif solicitud_independiente(sid,p):
            modo="Reemplazar"
            st.caption("Se solicitó una verificación independiente: ingresa el total completo.")
        else:
            def cambiar_modo():
                for c in ("cantidad","motivo","verificado"):
                    st.session_state.pop(base+c,None)
            modo=st.radio("¿Qué deseas hacer?",["Sumar","Reemplazar"],index=None, key=base+"modo",horizontal=True,on_change=cambiar_modo,
                          help="Sumar incorpora unidades adicionales. Reemplazar corrige el total y conserva las filas anteriores.")
    else:
        anterior=0.0
        modo="Registrar"
    def terminar(reabrir=False):
        st.session_state.reconteo_activo=False
        st.session_state.producto_pendiente=None
        st.session_state.codigo_pendiente=""
        st.session_state.ultimo_codigo_scan=""
        st.session_state.modo_inventario="scanner"
        st.session_state.pop(draft,None)
        if reabrir:
            preparar_siguiente_lectura("premium_barcode_scanner",codigo,continuo)
            st.session_state["v21_sesion_guardado"]="Cantidad guardada. Escanea el siguiente producto."
        else:
            st.session_state.pop("pmcam_origen_premium_barcode_scanner",None)
        st.rerun()

    if modo:
        # Cantidad fuera del formulario para mostrar total y diferencia en tiempo real;
        # el botón confirma y guarda mediante los servicios nativos.
        cantidad=st.number_input("Cantidad adicional encontrada" if modo=="Sumar" else "Cantidad física encontrada",
                                 min_value=0.0,value=1.0,step=1.0,key=base+"cantidad")
        nuevo=anterior+float(cantidad) if modo=="Sumar" else float(cantidad)
        if not ciego and previo is not None:
            st.metric("Nuevo total",f"{nuevo:g}")
        critico=not zona and not ciego and sv.es_diferencia_critica(stock,nuevo,costo)
        if critico:
            st.warning("Diferencia significativa. Confirma que verificaste físicamente la cantidad.")
        vence=st.date_input("Vencimiento de estas unidades (opcional)",value=None,format="DD/MM/YYYY",
                            min_value=datetime.date(2020,1,1),max_value=datetime.date(2045,12,31),key=base+"vence")
        # Para reemplazar se exige motivo como en el flujo original; para sumar
        # se conserva la justificación automática con cantidad añadida.
        motivo=st.text_input("Motivo de corrección" if modo=="Reemplazar" else "Observación (opcional)",
                             placeholder="Ej. encontré más unidades" if modo=="Sumar" else "Indica el motivo",key=base+"motivo")
        verificado=True
        if critico or cantidad==0 or modo=="Reemplazar":
            verificado=st.checkbox("Confirmo que he verificado físicamente esta cantidad.",key=base+"verificado")
        with st.expander("Método de conteo",expanded=False):
            metodo=st.selectbox("Método",["Escáner","Búsqueda manual","Código manual"],key=base+"metodo")
        if st.button("Guardar y continuar",type="primary",use_container_width=True,
                     disabled=not verificado or (modo=="Reemplazar" and not motivo.strip()) or (modo=="Sumar" and cantidad<=0)):
            try:
                with _cerrojo(),backend()._cerrojo:
                    refrescar_conteo_sesion()
                    actual=sv.obtener_sesion_abierta()
                    if not actual or str(actual["IdSesion"])!=sid:
                        raise ValueError("La sesión ya no está abierta. No se guardó el conteo.")
                    if zona!=st.session_state.get("zona_activa","") or (zona and sv.zona_usuario(actual,usuario) is None):
                        raise ValueError("La zona ya no está disponible. No se guardó el conteo.")
                    if modo=="Sumar" and solicitud_independiente(sid,p):
                        raise ValueError("Existe una solicitud de reconteo independiente. Debes verificar y reemplazar el total.")
                    confirmado=previo_actual()
                    firma=firma_conteo_sesion(confirmado)
                    if firma!=st.session_state.get(base+"firma"):
                        st.session_state[base+"firma"]=firma
                        raise ValueError("Otro conteo cambió el registro. Revisa el nuevo total y vuelve a confirmar.")
                    # Nunca confiar en el total mostrado si cambió el dato previo.
                    actual_anterior=float(confirmado.get("StockFisico",0) or 0) if confirmado else 0
                    if modo=="Sumar" and confirmado is None:
                        raise ValueError("Ya no hay un conteo previo para sumar.")
                    total=actual_anterior+float(cantidad) if modo=="Sumar" else float(cantidad)
                    obs=motivo.strip()
                    if modo=="Sumar":
                        obs=f"SUMA: +{cantidad:g} unidades · {obs}".strip(" ·")
                    elif modo=="Reemplazar":
                        obs="REEMPLAZO: "+obs
                    if zona:
                        sv.guardar_conteo_zona(actual,usuario,p,total,metodo,obs,confirmado is not None)
                    else:
                        sv.guardar_conteo(actual,usuario,p,total,metodo,obs,confirmado is not None)
                        # Una suma sigue siendo una continuación; si la diferencia
                        # continúa siendo crítica, deja abierta una nueva revisión.
                        if modo=="Sumar" and sv.es_diferencia_critica(stock,total,costo):
                            try:
                                sv.solicitar_reconteo(actual,p,usuario,"Diferencia crítica después de sumar unidades")
                            except Exception:
                                st.session_state["v21_sesion_alerta"]="El conteo fue guardado, pero no se pudo generar la solicitud de reconteo. Revisa la diferencia desde Resultados."
                if vence and cantidad>0:
                    # El conteo ya está guardado: un fallo aquí solo genera un aviso.
                    try:
                        registrar_fecha_conteo(p,vence,float(cantidad),modo=="Sumar")
                    except Exception as exc:
                        st.session_state["v21_sesion_alerta"]=("El conteo se guardó, pero la fecha no. "
                                                               f"Regístrala en Vencimientos. {exc}")
                terminar(reabrir=True)
            except ValueError as exc:
                st.error(str(exc))
            except Exception as exc:
                mostrar_error_google(exc,"guardar conteo; revisa el registro antes de repetir")
    if previo is None:
        with st.expander("No encuentro este producto"):
            motivo_nl=st.text_area("Dónde se buscó / motivo",key=base+"no_localizado")
            if st.button("Registrar como no localizado",key=base+"registrar_nl"):
                try:
                    with _cerrojo(),backend()._cerrojo:
                        refrescar_conteo_sesion()
                        actual=sv.obtener_sesion_abierta()
                        if not actual or str(actual["IdSesion"])!=sid:
                            raise ValueError("La sesión está cerrada.")
                        if zona and sv.zona_usuario(actual,usuario) is None:
                            raise ValueError("La zona ya no está disponible.")
                        sv.registrar_no_localizado(actual,p,motivo_nl)
                    terminar()
                except ValueError as exc:
                    st.error(str(exc))
    if st.button("Cancelar / volver al escáner",use_container_width=True,key=base+"cancelar"):
        terminar()


producto_tienda_unica._pm_original=_producto_nativo
_conteo_mod.pantalla_producto=producto_tienda_unica

# El universo congelado de una sesión abierta no cambia con nuevas cargas.
def catalogo_sesion_abierta():
    sesion = sv.obtener_sesion_abierta()
    if not sesion:
        return catalogo_sin_duplicados()
    return universo_tienda_unica(sesion["IdSesion"], sesion["Sucursal"])

def buscar_codigo_sesion(codigo, df=None):
    return sv.buscar_por_codigo(codigo, catalogo_sesion_abierta() if df is None else df)

def buscar_productos_sesion(texto, df=None):
    return sv.buscar_productos(texto, catalogo_sesion_abierta() if df is None else df)

catalogo_sesion_abierta._pm_original = _cargar_inventario_original
_conteo_mod.cargar_inventario = catalogo_sesion_abierta
_conteo_mod.buscar_por_codigo = buscar_codigo_sesion
_conteo_mod.buscar_productos = buscar_productos_sesion
_scanner_sesion_original=getattr(_conteo_mod.pantalla_scanner,"_pm_original",_conteo_mod.pantalla_scanner)
def scanner_sesion_v21(sesion=None):
    mensaje=st.session_state.pop("v21_sesion_guardado",None)
    if mensaje:
        st.success(mensaje)
    alerta=st.session_state.pop("v21_sesion_alerta",None)
    if alerta:
        st.warning(alerta)
    preferencia_continua_sesion()
    # El lector nativo usa el componente responsive y también admite código manual.
    return _scanner_sesion_original(sesion)
scanner_sesion_v21._pm_original=_scanner_sesion_original
_conteo_mod.pantalla_scanner=scanner_sesion_v21


# En una sesión sin no-localizados, el filtro nativo no puede seleccionar
# por defecto una opción inexistente. Ajuste local a la pantalla original.
from inventario.pantallas import resultados as _resultados_mod
class _StreamlitResultados:
    def __getattr__(self, nombre):
        return getattr(st, nombre)
    def multiselect(self, label, options, *args, **kwargs):
        if label == "Estados" and kwargs.get("default") is not None:
            options = list(options)
            kwargs["default"] = [v for v in kwargs["default"] if v in options]
        return st.multiselect(label, options, *args, **kwargs)

def pantalla_sesion_unica():
    if sv.obtener_sesion_abierta():
        return pantalla_sesion()
    titulo_simple("Sesiones de inventario")
    st.info("No hay una sesión abierta. Crea una para comenzar el conteo físico.")
    with st.form("crear_sesion"):
        nombre=st.text_input("Nombre de la sesión",placeholder="Ej. Inventario general")
        observacion=st.text_input("Observación",placeholder="Opcional")
        if st.form_submit_button("Crear sesión",use_container_width=True):
            if not nombre.strip():
                st.error("Ingresa el nombre de la sesión.")
            elif not permisos.tiene(st.session_state.usuario,"sesiones"):
                st.error("No tienes permiso para abrir sesiones.")
            else:
                try:
                    sv.crear_sesion(nombre,SUCURSAL_UNICA,st.session_state.usuario,observacion)
                    st.rerun()
                except Exception as exc:
                    mostrar_error_google(exc,"creación de sesión")

def pantalla_productos_pendientes():
    """Lista los productos del universo de una sesión que nunca recibieron conteo.

    La presencia del registro de conteo determina que el producto fue revisado;
    StockFisico=0 sigue siendo un conteo válido y no se considera pendiente.
    """
    titulo_simple("Productos pendientes de inventariar")
    try:
        sesiones = sv.cargar_sesiones()
        if sesiones is None or sesiones.empty:
            st.info("Todavía no hay sesiones de inventario para revisar.")
            return

        registros = list(reversed(sesiones.to_dict("records")))
        ids = [str(r.get("IdSesion", "")) for r in registros]
        etiquetas = {
            str(r.get("IdSesion", "")): (
                f"{r.get('NombreSesion', 'Sesión')} · {r.get('FechaInicio', '')} · "
                f"{r.get('Estado', '')}"
            ) for r in registros
        }
        id_sesion = st.selectbox(
            "Sesión de inventario", ids,
            format_func=lambda x: etiquetas.get(str(x), str(x)),
            key="pm_pendientes_sesion"
        )
        lista = leer_lista(incluir_inactivos=True)
        universo = sv.universo_sesion(id_sesion).copy()
        if universo is None or universo.empty:
            st.warning("Esta sesión no tiene un catálogo de productos asociado.")
            return

        conteos = sv.conteos_vigentes(sv.cargar_conteos())
        if conteos is None or conteos.empty:
            contados = set()
        else:
            de_sesion = conteos[conteos["IdSesion"].astype(str) == str(id_sesion)]
            contados = set()
            for r in de_sesion.to_dict("records"):
                codigo = codigo_vencimiento(
                    r.get("CodigoBarras") or r.get("CodigoProducto"),
                    r.get("CodigoProducto"), lista
                )
                if codigo:
                    contados.add(str(codigo).strip().upper())

        pendientes = []
        for r in universo.to_dict("records"):
            codigo = codigo_vencimiento(
                r.get("CodigoBarras") or r.get("CodigoProducto"),
                r.get("CodigoProducto"), lista
            )
            codigo = str(codigo or "").strip().upper()
            if not codigo or codigo in contados:
                continue
            stock = pd.to_numeric(r.get("StockSistema", 0), errors="coerce")
            pendientes.append({
                "Código de barras": str(r.get("CodigoBarras", "")),
                "SKU": str(r.get("CodigoProducto", "")),
                "Producto": str(r.get("Producto", "")),
                "Categoría": str(r.get("Categoria", "")),
                "Stock en sistema": 0 if pd.isna(stock) else float(stock),
            })

        df = pd.DataFrame(pendientes, columns=[
            "Código de barras", "SKU", "Producto", "Categoría", "Stock en sistema"
        ])
        total = len(universo)
        cantidad_pendiente = len(df)
        cantidad_contada = max(total - cantidad_pendiente, 0)
        porcentaje = round(100 * cantidad_contada / total) if total else 0
        c1, c2, c3 = st.columns(3)
        c1.metric("Productos en la sesión", f"{total:,}")
        c2.metric("Ya inventariados", f"{cantidad_contada:,}")
        c3.metric("Faltan inventariar", f"{cantidad_pendiente:,}")
        st.progress(porcentaje / 100, text=f"Avance del inventario: {porcentaje}%")
        st.caption(
            "Se considera inventariado todo producto que tenga un registro de conteo, "
            "incluso si la cantidad física registrada fue 0. La lista corresponde al "
            "catálogo congelado al abrir la sesión."
        )
        # Los productos cuyo stock de sistema es cero se presentan en un bloque
        # independiente. El equipo debe confirmar físicamente cada cero antes
        # de registrarlo como conteo válido en la sesión.
        ceros = df[pd.to_numeric(df["Stock en sistema"], errors="coerce").fillna(0).eq(0)].copy()
        if not ceros.empty:
            st.subheader("Validar productos con stock cero")
            st.caption(
                "Marca únicamente los productos que revisaste físicamente y confirmas que "
                "realmente tienen cero unidades. Al guardar, se registra un conteo físico de 0 "
                "y dejan de aparecer como pendientes. Puedes dejar sin marcar los que aún no verificaste."
            )
            sesion_abierta = sv.obtener_sesion_abierta()
            puede_validar = bool(sesion_abierta and str(sesion_abierta.get("IdSesion", "")) == str(id_sesion))
            if not puede_validar:
                st.info("Para registrar estas verificaciones, esta debe ser la sesión abierta.")
            with st.form("pm_form_validar_ceros", clear_on_submit=False):
                seleccionados = []
                for idx, fila in ceros.reset_index(drop=True).iterrows():
                    codigo_fila = str(fila.get("Código de barras", "") or fila.get("SKU", ""))
                    clave_check = hashlib.sha1(f"{id_sesion}|{codigo_fila}".encode()).hexdigest()[:18]
                    if st.checkbox(
                        f"{fila.get('Producto', 'Producto')} · Código {codigo_fila}",
                        key=f"pm_cero_{clave_check}",
                        disabled=not puede_validar,
                    ):
                        seleccionados.append(codigo_fila)
                confirmar_ceros = st.form_submit_button(
                    "Confirmar ceros seleccionados", type="primary", use_container_width=True,
                    disabled=not puede_validar,
                )
            if confirmar_ceros:
                if not seleccionados:
                    st.warning("Marca al menos un producto que hayas verificado físicamente.")
                else:
                    try:
                        actual = sv.obtener_sesion_abierta()
                        if not actual or str(actual.get("IdSesion", "")) != str(id_sesion):
                            raise ValueError("La sesión cambió o ya fue cerrada. Actualiza la pantalla.")
                        universo_por_codigo = {}
                        for producto in universo.to_dict("records"):
                            cod = codigo_vencimiento(
                                producto.get("CodigoBarras") or producto.get("CodigoProducto"),
                                producto.get("CodigoProducto"), lista
                            )
                            universo_por_codigo[str(cod or "").strip().upper()] = producto
                        guardados = 0
                        usuario_actual = st.session_state.usuario
                        for codigo_fila in seleccionados:
                            producto = universo_por_codigo.get(str(codigo_fila).strip().upper())
                            if not producto:
                                continue
                            producto = dict(producto)
                            producto["Sucursal"] = str(actual.get("Sucursal") or SUCURSAL_UNICA)
                            sv.guardar_conteo(
                                actual, usuario_actual, producto, 0,
                                "Verificación de stock cero",
                                "Verificado físicamente: producto sin unidades (0).", False
                            )
                            guardados += 1
                        if guardados:
                            for codigo_fila in seleccionados:
                                clave_check = hashlib.sha1(f"{id_sesion}|{codigo_fila}".encode()).hexdigest()[:18]
                                st.session_state.pop(f"pm_cero_{clave_check}", None)
                            refrescar_conteo_sesion()
                            st.success(f"Se registraron {guardados} productos con stock físico 0.")
                            st.rerun()
                    except Exception as exc:
                        mostrar_error_google(exc, "confirmación de productos con stock cero")

        if df.empty:
            st.success("¡Inventario completo! Todos los productos de esta sesión tienen un conteo registrado.")
            return

        consulta = st.text_input(
            "Buscar en los pendientes", key="pm_buscar_pendientes",
            placeholder="Nombre, código de barras o SKU"
        )
        if consulta.strip():
            q = limpio(consulta.strip())
            mascara = df.astype(str).apply(
                lambda col: col.map(lambda v: q in limpio(v))
            ).any(axis=1)
            vista = df[mascara].copy()
        else:
            vista = df.copy()
        st.caption(f"Mostrando {len(vista):,} de {cantidad_pendiente:,} productos pendientes.")
        st.dataframe(vista, hide_index=True, use_container_width=True)
        st.download_button(
            "Descargar pendientes (Excel)", excel({"Pendientes": df}),
            file_name="productos_pendientes_inventario.xlsx", mime=MIME_EXCEL,
            use_container_width=True, key="pm_pendientes_xlsx"
        )
    except Exception as exc:
        errores.registrar_error("productos pendientes de inventariar", exc)
        st.error("No se pudo construir la lista de pendientes. Revisa la conexión y vuelve a intentarlo.")


def diagnostico_duplicados():
    d = _cargar_inventario_original()
    if d.empty:
        return pd.DataFrame(), set()
    d = d[d["Estado"].map(estado_activo)].copy()
    if d.empty:
        return pd.DataFrame(), set()
    claves = d.apply(clave_catalogo, axis=1)
    dup = d.loc[claves.ne("") & claves.duplicated(keep=False)].copy()
    if dup.empty:
        return dup, set()
    dup["Código efectivo"] = claves.loc[dup.index]
    dup["Registro utilizado"] = ~dup["Código efectivo"].duplicated(keep="last")
    conflictos = set()
    campos = ["Producto","CodigoProducto","PrecioVenta","CostoUnitario","StockSistema"]
    for k,g in dup.groupby("Código efectivo",sort=False):
        if any(g[c].nunique(dropna=False)>1 for c in campos):
            conflictos.add(k)
    dup["Datos distintos"] = dup["Código efectivo"].isin(conflictos)
    return dup, conflictos

def aviso_codigo_duplicado(codigo):
    _, conflictos = diagnostico_duplicados()
    if codigo in conflictos:
        st.warning("Este código tiene registros con datos distintos. Se muestra la última fila del catálogo; verifica el precio si existen diferencias.")

def productos_duplicados_reales():
    """Un producto repetido = mismo código de barras, SKU y nombre.
    El reporte identifica identidades repetidas, no coincidencias solo por nombre.
    El stock, precio y costo no definen la identidad y no se suman.
    """
    columnas = ["Código de barras", "SKU", "Producto", "Veces registrado", "Duplicados adicionales"]
    raw = _cargar_inventario_original()
    if raw.empty:
        return pd.DataFrame(columns=columnas)
    d = raw[raw["Estado"].map(estado_activo)].copy()
    d["_barras"] = d["CodigoBarras"].map(lambda x: limpiar_codigo(x).upper())
    d["_sku"] = d["CodigoProducto"].map(lambda x: limpiar_codigo(x).upper())
    d["_nombre"] = d["Producto"].map(lambda x: " ".join(limpio(str(x)).split()))
    # Se exige una identidad verificable; si no hay barras, el SKU identifica
    # el artículo. Un nombre igual por sí solo nunca es un duplicado.
    d = d[d["_sku"].ne("") & d["_nombre"].ne("")].copy()
    if d.empty:
        return pd.DataFrame(columns=columnas)
    grupos = ["_barras", "_sku", "_nombre"]
    filas = []
    for _, g in d.groupby(grupos, sort=False, dropna=False):
        if len(g) < 2:
            continue
        r = g.iloc[-1]
        filas.append({
            "Código de barras": str(r["_barras"]),
            "SKU": str(r["_sku"]),
            "Producto": str(r["Producto"]),
            "Veces registrado": int(len(g)),
            "Duplicados adicionales": int(len(g)-1),
        })
    if not filas:
        return pd.DataFrame(columns=columnas)
    return pd.DataFrame(filas, columns=columnas).sort_values(
        ["Producto","SKU","Código de barras"], key=lambda x:x.astype(str).str.casefold(), kind="stable"
    ).reset_index(drop=True)


def revisar_duplicados():
    duplicados = productos_duplicados_reales()
    if duplicados.empty:
        st.caption("No hay productos duplicados con la misma identidad.")
        return
    with st.expander(f"Productos duplicados ({len(duplicados):,})", expanded=False):
        st.caption("Mismo código de barras, SKU y nombre. Cada producto se muestra una sola vez; los registros adicionales indican cuántas copias sobran.")
        st.dataframe(duplicados, hide_index=True, use_container_width=True)
        st.download_button("Descargar duplicados (Excel)",excel({"Duplicados":duplicados}),
                           file_name="duplicados_catalogo.xlsx",mime=MIME_EXCEL,key="pm_dup_xlsx")

def leer_lista(incluir_inactivos=False):
    """Vista del catálogo oficial en el formato que usan las pantallas existentes.
    El JSON retiene historial, alias, referencias de conteos y campos propios de Negosy,
    pero nunca decide el producto, precio, costo ni stock vigente.
    """
    lista = leer_historial_lista()
    extras_anteriores = lista.get("extras", {})
    por_sku = {str(v.get("sku", "")).strip().upper(): v for v in extras_anteriores.values() if v.get("sku")}
    productos, extras = {}, {}
    for r in catalogo_sin_duplicados(incluir_inactivos).to_dict("records"):
        k = clave_catalogo(r)
        if not k:
            continue
        sku = str(r.get("CodigoProducto", "")).strip()
        anterior = extras_anteriores.get(k) or por_sku.get(sku.upper(), {})
        fila = dict(anterior.get("fila", {}))
        fila.update({"CODIGO BARRAS": str(r.get("CodigoBarras", "")), "SKU": sku,
                     "PRODUCTO": str(r["Producto"]), "CATEGORÍA": str(r["Categoria"]),
                     "PRECIO VENTA": str(r["PrecioVenta"]), "PRECIO COMPRA": str(r["CostoUnitario"]),
                     "STOCK": str(r["StockSistema"])})
        productos[k] = [str(r["Producto"]), float(r["PrecioVenta"])]
        extras[k] = {**anterior, "sku": sku, "categoria": str(r["Categoria"]), "fila": fila}
    lista["productos"], lista["extras"] = productos, extras
    return lista


def limpio(texto):
    return "".join(x for x in unicodedata.normalize("NFD", texto.casefold()) if not unicodedata.combining(x))


def a_precio(texto):
    t = re.sub(r"(?i)s/\.?", "", str(texto))
    t = re.sub(r"[^0-9.,]", "", t)
    if "," in t and "." in t:  # el último separador es el decimal
        miles = "." if t.rfind(",") > t.rfind(".") else ","
        t = t.replace(miles, "")
    elif re.fullmatch(r"[1-9]\d{0,2}(,\d{3})+", t):  # 1,250
        t = t.replace(",", "")
    try:
        return float(t.replace(",", "."))
    except ValueError:
        return 0.0


def leer_tabla(archivo):
    if not archivo.name.lower().endswith(".csv"):
        return pd.read_excel(archivo, dtype=str).fillna("")
    crudo = archivo.getvalue()
    try:
        texto = crudo.decode("utf-8-sig")
    except UnicodeDecodeError:
        texto = crudo.decode("latin-1")
    encabezado = texto.split("\n", 1)[0]
    separador = max(";,\t|", key=encabezado.count)
    return pd.read_csv(io.StringIO(texto), sep=separador, dtype=str).fillna("")


def leer_sistema(tabla):
    """Reconoce el «listado de productos» del sistema. Devuelve None si es otro formato."""
    matriz = [list(tabla.columns)] + tabla.values.tolist()
    for i, encabezado in enumerate(matriz[:5]):
        if {"CODIGO BARRAS", "SKU", "PRODUCTO", "PRECIO VENTA"} <= set(map(str, encabezado)):
            break
    else:
        return None
    productos, extras = {}, {}
    for valores in matriz[i + 1:]:
        f = {str(c): str(v).strip() for c, v in zip(encabezado, valores)}
        codigo = (f["CODIGO BARRAS"] or f["SKU"]).upper()
        if codigo and f["PRODUCTO"]:
            productos[codigo] = [f["PRODUCTO"], a_precio(f["PRECIO VENTA"])]
            extras[codigo] = {"sku": f["SKU"], "categoria": f.get("CATEGORÍA", ""), "fila": f}
    return productos, extras


def registrar_precios(lista, productos, extras):
    """Anota los cambios de costo o de venta respecto al listado anterior."""
    def precios(extra):
        fila = extra.get("fila", {})
        return a_precio(fila.get("PRECIO COMPRA", "")), a_precio(fila.get("PRECIO VENTA", ""))

    previos = {e.get("sku") or k: precios(e) for k, e in lista.get("extras", {}).items() if e.get("fila")}
    cambios = lista.setdefault("precios", {})
    for codigo, extra in extras.items():
        clave = extra.get("sku") or codigo
        if clave not in previos:
            continue
        nuevo_precio, antes = precios(extra), previos[clave]
        if all(abs(x - y) < 0.005 for x, y in zip(nuevo_precio, antes)):
            continue
        entrada = cambios.get(clave)
        if entrada and not entrada["hecho"]:
            antes = entrada["antes"]  # compara con lo último que se revisó
        if all(abs(x - y) < 0.005 for x, y in zip(nuevo_precio, antes)):
            cambios.pop(clave, None)
            continue
        cambios[clave] = {"codigo": codigo, "nombre": productos[codigo][0], "antes": list(antes),
                          "ahora": list(nuevo_precio), "fecha": ahora().strftime("%d/%m/%Y"), "hecho": False}


def convertir_catalogo_tolerante(df, mapeo, sucursal, offset):
    rev = df.iloc[::-1].reset_index(drop=True)
    # Mark blank required numeric cells invalid, so the native converter
    # can retain an earlier fully populated repeated row instead.
    rev_validacion=rev.copy()
    for c in ("StockSistema","CostoUnitario","PrecioVenta"):
        columna=mapeo.get(c)
        if columna in rev_validacion.columns:
            mascara=rev_validacion[columna].fillna("").astype(str).str.strip().eq("")
            rev_validacion.loc[mascara,columna]="SIN DATO"
    out, errores, adv = imp.convertir_productos(rev_validacion, mapeo, sucursal, offset=offset)
    if any(e.get("fila",0)==0 for e in errores):
        return out, errores, adv, {}
    descartadas = {int(e["fila"])-offset for e in errores}
    fuentes = [i for i in range(len(rev)) if i not in descartadas]
    # Los índices de salida corresponden a filas válidas, incluso con duplicados.
    if len(fuentes)!=len(out):
        return out.iloc[:0], [{"fila":0,"problema":"No se pudo identificar las filas válidas."}], adv, {}
    originales={}
    mantener=[]
    repetidos=set()
    for i,r in out.iterrows():
        k=clave_catalogo(r)
        if k in originales:
            repetidos.add(k)
            continue
        mantener.append(i)
        originales[k]=rev.iloc[fuentes[i]].to_dict()
    out=out.loc[mantener].iloc[::-1].reset_index(drop=True)
    remapeados=[]
    omitidos=0
    for e in errores:
        pos=int(e["fila"])-offset
        fila=rev.iloc[pos]
        codigo=clave_catalogo({c:fila.get(mapeo.get(c),"") for c in ("CodigoBarras","CodigoProducto")})
        if str(e["problema"]).startswith("Duplicado") or codigo in originales:
            omitidos+=1
        else:
            remapeados.append({**e,"fila":offset+len(rev)-1-pos})
    if omitidos or repetidos:
        adv.append(f"{omitidos+len(repetidos)} filas repetidas omitidas. Se utiliza la última fila válida de cada código.")
    return out, remapeados, adv, originales

def planificar_catalogo(out, mapeo, registros):
    """Identifica cada artículo por barras o SKU, nunca por stock o precio."""
    por_sku = {}
    for k, r in registros.items():
        sku = limpiar_codigo(r.get("CodigoProducto", "")).upper()
        if sku:
            por_sku.setdefault(sku, []).append(k)
    plan = {}
    for r in out.to_dict("records"):
        fuente = clave_catalogo(r)
        k = fuente
        sku = limpiar_codigo(r.get("CodigoProducto", "")).upper()
        # Si la exportación no trae barras, conservar el código conocido del SKU
        # solamente cuando su identidad es inequívoca.
        if k not in registros and not limpiar_codigo(r.get("CodigoBarras", "")) and sku:
            opciones = por_sku.get(sku, [])
            activos = [x for x in opciones if estado_activo(registros[x].get("Estado"))]
            opciones = activos or opciones
            if len(opciones) == 1:
                k = opciones[0]
                r["CodigoBarras"] = registros[k].get("CodigoBarras", "")
            elif len(opciones) > 1:
                raise ValueError(f"El SKU {sku} tiene varios códigos. Incluye la columna de códigos de barras.")
        previo = registros.get(k, {})
        if previo:
            for campo in ("CodigoProducto", "CodigoBarras", "Descripcion", "Categoria", "Marca", "Unidad", "StockMinimo"):
                if not mapeo.get(campo):
                    r[campo] = previo.get(campo, "")
            for campo in ("CodigoBarras", "CodigoProducto"):
                if limpiar_codigo(previo.get(campo, "")).upper() == limpiar_codigo(r.get(campo, "")).upper():
                    r[campo] = previo.get(campo, "")
        r.update(Sucursal=SUCURSAL_UNICA, Estado="ACTIVO")
        k = clave_catalogo(r)
        if k in plan:
            raise ValueError(f"Varias filas del archivo coinciden con el código {k}. Revisa sus identificadores.")
        plan[k] = (r, fuente)
    return plan


def resumen_sincronizacion(plan, registros):
    activos = {k for k, r in registros.items() if estado_activo(r.get("Estado"))}
    nuevos = set(plan)
    return {"nuevos": len(nuevos - registros.keys()),
            "actualizados": len(nuevos & activos),
            "reactivados": len((nuevos & registros.keys()) - activos),
            "inactivados": len(activos - nuevos)}


def identidad_reposicion(registro):
    """Identidad estable: prioriza SKU para soportar cambios de código de barras."""
    sku = limpiar_codigo(registro.get("CodigoProducto", registro.get("SKU", ""))).upper()
    barra = limpiar_codigo(registro.get("CodigoBarras", registro.get("CODIGO BARRAS", ""))).upper()
    return ("SKU:" + sku) if sku else (("BAR:" + barra) if barra else "")


def registrar_reposicion_importacion(lista, registros_anteriores, plan):
    """Registra disminuciones de stock y productos que desaparecen de una carga completa.

    La identidad prioriza SKU para soportar cambios de código de barras. Cada
    importación compara el stock de la última base con el stock nuevo; una
    disminución se convierte en una sugerencia de compra por la diferencia.
    """
    activos_antes = {}
    for r in registros_anteriores.values():
        if not estado_activo(r.get("Estado")):
            continue
        ident = identidad_reposicion(r)
        if ident:
            activos_antes[ident] = r

    actuales = {}
    for r, _fuente in plan.values():
        ident = identidad_reposicion(r)
        if ident:
            actuales[ident] = r

    historial = lista.setdefault("reposicion", [])
    fecha = ahora().strftime("%d/%m/%Y %H:%M")

    # Una subida de stock respecto de la base anterior indica que el producto
    # volvió a abastecerse: se cierran las alertas anteriores de ese producto.
    for ident, nuevo in actuales.items():
        anterior = activos_antes.get(ident)
        if anterior is None:
            continue
        stock_ant = pd.to_numeric(anterior.get("StockSistema", 0), errors="coerce")
        stock_nuevo = pd.to_numeric(nuevo.get("StockSistema", 0), errors="coerce")
        stock_ant = float(stock_ant) if pd.notna(stock_ant) else 0.0
        stock_nuevo = float(stock_nuevo) if pd.notna(stock_nuevo) else 0.0
        if stock_nuevo > stock_ant:
            for evento in historial:
                if evento.get("identidad") == ident and evento.get("pendiente", True):
                    evento["pendiente"] = False
                    evento["fecha_reingreso"] = fecha
                    evento["motivo_cierre"] = "Stock aumentó en la nueva carga"

    # Cada reducción se registra como un movimiento de reposición independiente.
    # Si el producto ya no aparece, el stock actual se considera 0.
    for ident, anterior in activos_antes.items():
        nuevo = actuales.get(ident)
        stock_ant = pd.to_numeric(anterior.get("StockSistema", 0), errors="coerce")
        stock_ant = float(stock_ant) if pd.notna(stock_ant) else 0.0
        stock_nuevo = 0.0
        if nuevo is not None:
            valor = pd.to_numeric(nuevo.get("StockSistema", 0), errors="coerce")
            stock_nuevo = float(valor) if pd.notna(valor) else 0.0
        disminucion = max(0.0, stock_ant - stock_nuevo)
        # Evita convertir cada venta pequeña en una orden de compra.
        # Solo se considera una caída relevante cuando representa al menos
        # 3 unidades y, además, el 30% del stock que había en la base anterior.
        # Así, por ejemplo, 10→5 y 3→0 sí califican; 20→19 no.
        umbral_rotacion = max(3.0, stock_ant * 0.30)
        if disminucion < umbral_rotacion:
            continue

        sku = str(anterior.get("CodigoProducto", "")).strip()
        barra = str(anterior.get("CodigoBarras", "")).strip()
        nombre = str(anterior.get("Producto", "")).strip()
        costo = pd.to_numeric((nuevo or anterior).get("CostoUnitario", 0), errors="coerce")
        precio = pd.to_numeric((nuevo or anterior).get("PrecioVenta", 0), errors="coerce")
        clave = hashlib.sha1(f"{ident}|{fecha}|{time.time_ns()}".encode()).hexdigest()[:14]
        historial.append({
            "id": clave, "identidad": ident, "sku": sku, "codigo": barra,
            "producto": nombre, "categoria": str(anterior.get("Categoria", "")),
            "stock_anterior": stock_ant, "stock_actual": stock_nuevo,
            "cantidad_sugerida": disminucion,
            "costo": float(costo) if pd.notna(costo) else 0,
            "precio": float(precio) if pd.notna(precio) else 0,
            "fecha_salida": fecha, "pendiente": True,
            "cantidad_compra": int(math.ceil(disminucion)), "fecha_reingreso": "",
            "tipo": "Agotado" if stock_nuevo <= 0 else "Stock reducido"
        })


def actualizar_agotados_actuales(lista):
    """Añade a reposición los productos ACTIVOS cuyo stock oficial actual es 0.

    Consulta el catálogo vigente (Google Sheets mediante leer_lista), por lo que
    no depende de que el usuario vuelva a importar una base de Negosy.
    """
    historial = lista.setdefault("reposicion", [])
    pendientes_por_identidad = {
        str(x.get("identidad", "")): x for x in historial
        if x.get("pendiente", True) and x.get("identidad")
    }
    agregados = 0
    modificados = False
    fecha = ahora().strftime("%d/%m/%Y %H:%M")
    for clave, extra in lista.get("extras", {}).items():
        fila = extra.get("fila", {})
        stock = pd.to_numeric(fila.get("STOCK", fila.get("StockSistema", 0)), errors="coerce")
        if pd.isna(stock) or float(stock) > 0:
            continue
        sku = str(extra.get("sku", fila.get("SKU", ""))).strip()
        barra = str(fila.get("CODIGO BARRAS", "")).strip()
        ident = identidad_reposicion({"CodigoProducto": sku, "CodigoBarras": barra})
        if not ident:
            ident = "CAT:" + str(clave).strip().upper()
        existente = pendientes_por_identidad.get(ident)
        if existente:
            # Mantener la alerta abierta y subirla a prioridad inmediata.
            existente["stock_actual"] = 0
            existente["tipo"] = "AGOTADO · PRIORIDAD INMEDIATA"
            existente["prioridad"] = 1
            cantidad_existente = pd.to_numeric(existente.get("cantidad_compra", 1), errors="coerce")
            existente["cantidad_compra"] = max(1, int(cantidad_existente)) if pd.notna(cantidad_existente) else 1
            modificados = True
            continue
        costo = pd.to_numeric(fila.get("PRECIO COMPRA", fila.get("CostoUnitario", 0)), errors="coerce")
        precio = pd.to_numeric(fila.get("PRECIO VENTA", fila.get("PrecioVenta", 0)), errors="coerce")
        minimo = pd.to_numeric(fila.get("STOCK MINIMO", fila.get("StockMinimo", 0)), errors="coerce")
        cantidad = max(1, int(math.ceil(float(minimo)))) if pd.notna(minimo) and float(minimo) > 0 else 1
        nombre = str(fila.get("PRODUCTO", "")).strip() or str(lista.get("productos", {}).get(clave, [""])[0])
        clave_evento = hashlib.sha1(f"agotado|{ident}|{time.time_ns()}".encode()).hexdigest()[:14]
        evento = {
            "id": clave_evento, "identidad": ident, "sku": sku, "codigo": barra,
            "producto": nombre, "categoria": str(fila.get("CATEGORÍA", extra.get("categoria", ""))),
            "stock_anterior": 0, "stock_actual": 0, "cantidad_sugerida": cantidad,
            "costo": float(costo) if pd.notna(costo) else 0,
            "precio": float(precio) if pd.notna(precio) else 0,
            "fecha_salida": fecha, "pendiente": True, "cantidad_compra": cantidad,
            "fecha_reingreso": "", "tipo": "AGOTADO · PRIORIDAD INMEDIATA", "prioridad": 1
        }
        historial.append(evento)
        pendientes_por_identidad[ident] = evento
        agregados += 1
    if agregados or modificados:
        escribir_lista(lista)
    return agregados


def guardar_cantidades_reposicion(edicion):
    lista = leer_historial_lista()
    por_id = {str(x.get("id")): x for x in lista.get("reposicion", [])}
    for _, fila in edicion.iterrows():
        evento = por_id.get(str(fila.get("ID", "")))
        if evento:
            cantidad = pd.to_numeric(fila.get("Cantidad a comprar", 0), errors="coerce")
            evento["cantidad_compra"] = max(0, int(cantidad)) if pd.notna(cantidad) else 0
    escribir_lista(lista)


def pantalla_reposicion():
    titulo_simple("Reposición de productos")
    # El stock agotado se detecta directamente en el inventario oficial actual,
    # sin esperar una nueva importación completa de Negosy.
    lista = leer_lista()
    actualizar_agotados_actuales(lista)
    historial = lista.get("reposicion", [])
    pendientes = [x for x in historial if x.get("pendiente", True)]
    repuestos = [x for x in historial if not x.get("pendiente", True)]

    c1, c2, c3 = st.columns(3)
    c1.metric("Por reponer", f"{len(pendientes):,}")
    c2.metric("Ya regresaron", f"{len(repuestos):,}")
    inversion = sum(float(x.get("cantidad_compra", 0) or 0) * float(x.get("costo", 0) or 0) for x in pendientes)
    c3.metric("Compra planificada", f"S/ {inversion:,.2f}")

    st.info("PRIORIDAD INMEDIATA: los productos activos con stock 0 aparecen aquí automáticamente, aunque todavía no hayas cargado una nueva base de Negosy. Debajo se muestran las reducciones importantes detectadas entre cargas; las ventas pequeñas no generan alertas. Revisa y ajusta las cantidades antes de descargar tu pedido.")
    tab_pend, tab_hist = st.tabs([f"Por reponer ({len(pendientes)})", f"Historial ({len(historial)})"])
    with tab_pend:
        if not pendientes:
            st.success("No hay productos agotados ni reducciones importantes pendientes en el inventario actual.")
        else:
            pendientes = sorted(pendientes, key=lambda x: (0 if float(x.get("stock_actual", 0) or 0) <= 0 else 1,
                                                            -float(x.get("cantidad_sugerida", 0) or 0),
                                                            str(x.get("producto", "")).casefold()))
            df = pd.DataFrame([{
                "ID": x.get("id", ""), "Prioridad": "URGENTE" if float(x.get("stock_actual", 0) or 0) <= 0 else "Preventiva",
                "Producto": x.get("producto", ""),
                "SKU": x.get("sku", ""), "Código de barras": x.get("codigo", ""),
                "Categoría": x.get("categoria", ""),
                "Stock anterior": x.get("stock_anterior", 0),
                "Stock actual": x.get("stock_actual", 0),
                "Disminución": x.get("cantidad_sugerida", x.get("stock_anterior", 0)),
                "Motivo": x.get("tipo", "Agotado"),
                "Costo unitario (S/)": x.get("costo", 0),
                "Cantidad a comprar": x.get("cantidad_compra", x.get("cantidad_sugerida", 0)),
                "Fecha detectado": x.get("fecha_salida", "")
            } for x in pendientes])
            filtro = st.text_input("Buscar producto, SKU o código", key="reposicion_buscar", placeholder="Escribe para filtrar…")
            vista = df.copy()
            if filtro.strip():
                q = limpio(filtro.strip())
                mascara = vista.astype(str).apply(lambda col: col.map(lambda v: q in limpio(v))).any(axis=1)
                vista = vista[mascara]
            edit = st.data_editor(
                vista.drop(columns=["ID"]), hide_index=True, use_container_width=True,
                key="reposicion_editor",
                column_config={
                    "Producto": st.column_config.TextColumn(disabled=True),
                    "SKU": st.column_config.TextColumn(disabled=True),
                    "Código de barras": st.column_config.TextColumn(disabled=True),
                    "Categoría": st.column_config.TextColumn(disabled=True),
                    "Stock anterior": st.column_config.NumberColumn(disabled=True, format="%.2f"),
                    "Stock actual": st.column_config.NumberColumn(disabled=True, format="%.2f"),
                    "Disminución": st.column_config.NumberColumn(disabled=True, format="%.2f"),
                    "Motivo": st.column_config.TextColumn(disabled=True),
                    "Costo unitario (S/)": st.column_config.NumberColumn(disabled=True, format="S/ %.2f"),
                    "Cantidad a comprar": st.column_config.NumberColumn(min_value=0, step=1, format="%d")
                },
                disabled=[c for c in vista.drop(columns=["ID"]).columns if c != "Cantidad a comprar"]
            )
            # El editor mantiene el mismo orden de filas que la vista filtrada.
            ids = vista["ID"].reset_index(drop=True)
            edit_guardar = edit.copy()
            edit_guardar.insert(0, "ID", ids)
            edit_guardar = edit_guardar.rename(columns={"Cantidad a comprar": "Cantidad a comprar"})
            if st.button("Guardar cantidades", type="primary", key="reposicion_guardar_cantidades"):
                guardar_cantidades_reposicion(edit_guardar)
                st.success("Cantidades guardadas.")
                st.rerun()
            exportar = edit_guardar.copy()
            exportar["Inversión estimada (S/)"] = pd.to_numeric(exportar["Cantidad a comprar"], errors="coerce").fillna(0) * pd.to_numeric(exportar["Costo unitario (S/)"], errors="coerce").fillna(0)
            exportar = exportar.drop(columns=["ID"])
            st.download_button("Descargar lista de compra (Excel)", excel({"Reposicion": exportar}),
                               file_name="lista_reposicion_premium_market.xlsx", mime=MIME_EXCEL,
                               key="reposicion_descargar", use_container_width=True)
            st.caption("Los agotados se leen del inventario oficial en tiempo real y se muestran primero. Las alertas preventivas comparan cargas completas; pueden incluir ajustes o mermas y no representan necesariamente ventas exactas. La cantidad de compra es editable.")

    with tab_hist:
        if not historial:
            st.caption("Todavía no hay movimientos de reposición. Se empezarán a registrar desde la siguiente comparación de cargas.")
        else:
            dh = pd.DataFrame([{
                "Estado": "Pendiente" if x.get("pendiente", True) else "Reingresó al catálogo",
                "Producto": x.get("producto", ""), "SKU": x.get("sku", ""),
                "Código de barras": x.get("codigo", ""),
                "Stock anterior": x.get("stock_anterior", 0), "Stock actual": x.get("stock_actual", 0),
                "Cantidad sugerida": x.get("cantidad_sugerida", x.get("stock_anterior", 0)),
                "Motivo": x.get("tipo", "Agotado"),
                "Costo unitario (S/)": x.get("costo", 0), "Fecha detectado": x.get("fecha_salida", ""),
                "Fecha reingreso": x.get("fecha_reingreso", "")
            } for x in reversed(historial)])
            st.dataframe(dh, hide_index=True, use_container_width=True)
            st.download_button("Descargar historial (Excel)", excel({"Historial": dh}),
                               file_name="historial_reposicion.xlsx", mime=MIME_EXCEL,
                               key="reposicion_historial_descargar")


def importar_catalogo(df, mapeo, archivo, offset):
    """Sincroniza una exportación completa sin eliminar filas ni históricos."""
    if not permisos.tiene(st.session_state.usuario, "importar"):
        raise ValueError("No tienes permiso para importar.")
    with _cerrojo(), backend()._cerrojo:
        ws = tabla("inventario")
        if hasattr(ws, "_invalidar"):
            ws._invalidar()
        sv.cargar_inventario.clear()
        anterior = leer_lista(incluir_inactivos=True)
        mapeo = dict(mapeo, Sucursal=None)
        out, errores, advertencias, fuentes = convertir_catalogo_tolerante(df, mapeo, SUCURSAL_UNICA, offset)
        if errores or out.empty:
            raise ValueError("Hay filas inválidas o el archivo está vacío; el catálogo no se modificó.")
        for c in ("StockSistema", "CostoUnitario", "PrecioVenta"):
            if not mapeo.get(c) or any(not str(f.get(mapeo[c], "")).strip() for f in fuentes.values()):
                raise ValueError("Incluye stock, precio de compra y precio de venta en todas las filas (0 si corresponde).")

        grid = ws.get_all_values()
        if not grid or not set(HEADERS_INVENTARIO).issubset(grid[0]):
            raise ValueError("La tabla Inventario no tiene las columnas originales. No se modificó.")
        head = grid[0]
        filas = [dict(zip(head, list(r)+[""]*max(0,len(head)-len(r)))) for r in grid[1:]]
        indices = {}
        for i, r in enumerate(filas):
            k = clave_catalogo(r)
            if k:
                indices.setdefault(k, []).append(i)
        registros = {k: filas[ii[-1]] for k, ii in indices.items()}
        plan = planificar_catalogo(out, mapeo, registros)
        res = resumen_sincronizacion(plan, registros)
        registrar_reposicion_importacion(anterior, registros, plan)
        productos, extras = {}, {}
        for k, (r, fuente) in plan.items():
            f = {str(c): str(v).strip() for c,v in fuentes[fuente].items()}
            old = anterior.get("extras", {}).get(k, {})
            fila = {**old.get("fila", {}), **f,
                    "CODIGO BARRAS": str(r["CodigoBarras"]), "SKU": str(r["CodigoProducto"]),
                    "PRODUCTO": str(r["Producto"]), "CATEGORÍA": str(r["Categoria"]),
                    "PRECIO VENTA": str(r["PrecioVenta"]), "PRECIO COMPRA": str(r["CostoUnitario"]),
                    "STOCK": str(r["StockSistema"])}
            productos[k] = [str(r["Producto"]), float(r["PrecioVenta"])]
            extras[k] = {**old, "sku": str(r["CodigoProducto"]), "categoria": str(r["Categoria"]), "fila": fila,
                         "fecha_vencimiento_importada": fecha_vencimiento_catalogo(f)}
        registrar_precios(anterior, productos, extras)

        # Conservar cada fila histórica; únicamente la última fila de cada
        # código puede estar activa. Nunca sumar stock de cargas sucesivas.
        res["copias_archivadas"] = 0
        for k, ii in indices.items():
            for i in ii:
                r = filas[i]
                if i == ii[-1] and k in plan:
                    r.update(plan[k][0])
                else:
                    if i != ii[-1] and estado_activo(r.get("Estado")):
                        res["copias_archivadas"] += 1
                    r["Estado"] = "INACTIVO"
                r["Sucursal"] = SUCURSAL_UNICA
        nuevos = [[r.get(c, "") for c in head] for k,(r,_) in plan.items() if k not in indices]
        valores = [[r.get(c, "") for c in head] for r in filas]
        # Escribir altas antes de desactivar anteriores; no se vacía la hoja.
        # Una repetición tras un fallo remoto vuelve a identificar las altas.
        try:
            for i in range(0, len(nuevos), 300):
                ws.append_rows(nuevos[i:i+300], value_input_option="RAW")
            if valores:
                ws.update(f"A2:{num_a_col(len(head))}{len(grid)}", valores, value_input_option="RAW")
        finally:
            sv.actualizar_datos()
        anterior.update(fecha=ahora().strftime("%d/%m/%Y"), productos=productos, extras=extras)
        for clave, m in anterior.get("modificados", {}).items():
            if m["hecho"]:
                continue
            d = m["despues"]
            if d["codigo"] in productos and datos_producto(d["codigo"], anterior) == d:
                m["hecho"] = True
        escribir_lista(anterior)
        st.session_state.pop("precio_producto", None)
        sv.registrar_auditoria("IMPORTACION_PRODUCTOS", f"Sincronización catálogo · {archivo} · {res}")
        return res


def cargar_lista(abierto=True):
    st.caption("Carga aquí el listado de productos de tu sistema de ventas. El mismo archivo actualiza precios, costos y stock de todas las pantallas.")
    archivo = st.file_uploader("Archivo de productos (Excel o CSV)", type=["xlsx","csv"], key="catalogo_unico")
    if not archivo:
        return
    try:
        df, h = imp.leer_archivo(archivo.getvalue(), archivo.name)
        fila = st.number_input("Fila de encabezados",min_value=1,value=h+1,step=1,key="catalogo_fila")
        if fila != h+1:
            df,h = imp.leer_archivo(archivo.getvalue(),archivo.name,fila_encabezado=int(fila)-1)
    except Exception as exc:
        st.error(f"No se pudo leer el archivo: {exc}")
        return
    if df.empty:
        st.warning("No se encontraron productos.")
        return
    campos = {k:list(v) for k,v in imp.CAMPOS_PRODUCTO.items() if k!="Sucursal"}
    campos["CostoUnitario"] += ["precio compra", "precio de compra"]
    campos["CodigoBarras"] += ["codigo de barras(1)"]
    sugerido=imp.sugerir_mapeo(df.columns,campos)
    with st.expander("Revisar columnas del archivo", expanded=not all(sugerido.get(c) for c in ("Producto","PrecioVenta","CostoUnitario","StockSistema"))):
        mapeo=imp_ui._selector_mapeo("catalogo",df.columns,campos,sugerido)
    faltan=[c for c in ("Producto","PrecioVenta","CostoUnitario","StockSistema") if not mapeo.get(c)]
    if faltan or not (mapeo.get("CodigoBarras") or mapeo.get("CodigoProducto")):
        st.warning("Selecciona nombre, código, stock, precio de compra y precio de venta.")
        return
    vista, errores, adv, _=convertir_catalogo_tolerante(df,mapeo,"Principal",h+2)
    st.caption(f"{len(vista):,} productos válidos · {len(errores)} filas con problemas")
    if errores:
        imp_ui._tabla_errores(errores)
        st.warning("Corrige las filas con problemas antes de importar.")
        return
    for a in adv[:5]:
        st.caption(a)
    st.dataframe(vista[["CodigoBarras","CodigoProducto","Producto","StockSistema","CostoUnitario","PrecioVenta"]].head(15),hide_index=True,use_container_width=True)
    if vista.empty:
        st.warning("El archivo debe contener al menos un producto válido.")
        return
    try:
        registros = {clave_catalogo(r): r for r in catalogo_sin_duplicados(True).to_dict("records") if clave_catalogo(r)}
        resumen = resumen_sincronizacion(planificar_catalogo(vista, mapeo, registros), registros)
    except ValueError as exc:
        st.error(str(exc))
        return
    cols = st.columns(4)
    for col, etiqueta, clave in zip(cols, ("Nuevos", "A actualizar", "Reactivados", "A inactivar"),
                                    ("nuevos", "actualizados", "reactivados", "inactivados")):
        col.metric(etiqueta, resumen[clave])
    # Vincular confirmación al contenido y mapeo: cambiar el archivo exige revisar de nuevo.
    firma = hashlib.sha256(archivo.getvalue() + repr((h, sorted(mapeo.items()))).encode()).hexdigest()
    completo = st.checkbox("Confirmo que este archivo contiene el catálogo completo de Negosy. Los productos que no aparezcan quedarán inactivos, sin borrar su historial.",
                           key="catalogo_completo_"+firma)
    if st.button("Actualizar catálogo",type="primary",key="catalogo_confirmar",disabled=not completo):
        try:
            res=importar_catalogo(df,mapeo,archivo.name,h+2)
            st.success(f"Catálogo sincronizado: {res['nuevos']} nuevos, {res['actualizados']} actualizados, {res['reactivados']} reactivados y {res['inactivados']} inactivos.")
            if res["copias_archivadas"]:
                st.info(f"Se desactivaron {res['copias_archivadas']} copias repetidas anteriores, sin eliminar sus filas.")
        except ValueError as exc:
            st.error(str(exc))


def pantalla_importar_unica():
    titulo_simple("Importar datos")
    if not permisos.tiene(st.session_state.usuario,"importar"):
        st.error("No tienes permiso para importar.")
        return
    productos, ventas = st.tabs(["Productos", "Ventas"])
    with productos:
        cargar_lista()
        revisar_duplicados()
        historico = catalogo_sin_duplicados(True)
        inactivos = historico[~historico["Estado"].map(estado_activo)].copy()
        if not inactivos.empty:
            with st.expander(f"Productos inactivos ({len(inactivos):,})"):
                st.caption("No forman parte del catálogo vigente. Si vuelven a aparecer en Negosy, se reactivan automáticamente.")
                reporte = inactivos[["CodigoBarras","CodigoProducto","Producto","StockSistema","PrecioVenta"]].rename(
                    columns={"StockSistema":"Último stock registrado","PrecioVenta":"Último precio registrado"})
                st.dataframe(reporte,hide_index=True,use_container_width=True)
                st.download_button("Descargar inactivos (Excel)",excel({"Inactivos":reporte}),
                                   file_name="productos_inactivos.xlsx",mime=MIME_EXCEL,key="pm_inactivos_xlsx")
        st.divider()
        with st.expander("Corregir un producto del catálogo",expanded=bool(st.session_state.get("catalogo_editar"))):
            codigo=st.text_input("Código de barras o SKU",key="catalogo_editar")
            if codigo:
                lista=leer_lista()
                k=codigo_actual(codigo.strip().upper(),lista)
                if k in lista["productos"]:
                    editor_producto(k)
                else:
                    st.info("Producto no encontrado. Agrega productos nuevos mediante el archivo de carga.")
        if st.session_state.get("aviso_edicion"):
            st.success(st.session_state.pop("aviso_edicion"))
    with ventas:
        imp_ui.bloque_importar_ventas()


def cambiar_cantidad(codigo):
    st.session_state.coti[codigo] = int(st.session_state[f"q_{codigo}"])


def quitar(codigo):
    st.session_state.coti.pop(codigo, None)


def pantalla_caja():
    titulo_simple("Cotizaciones")
    lista = leer_lista()
    productos = lista["productos"]
    if "aviso" in st.session_state:
        st.success(st.session_state.pop("aviso"))
    if not productos:
        st.info("Todavía no hay productos. Carga el catálogo en Ajustes → Importar datos.")
        return

    codigo_camara = camara_movil("cotizaciones")
    if codigo_camara:
        st.session_state.consulta = codigo_camara
        st.session_state.pop("elegido", None)
    with st.form("buscar", clear_on_submit=True):
        texto = st.text_input("Escanea o escribe y pulsa Enter").strip()
        if st.form_submit_button("Buscar", type="primary", use_container_width=True) and texto:
            st.session_state.consulta = texto
            st.session_state.pop("elegido", None)

    consulta = st.session_state.get("consulta", "")
    halladas = []
    if codigo_actual(consulta.upper(), lista) in productos:
        halladas = [codigo_actual(consulta.upper(), lista)]
    elif consulta:
        palabras = limpio(consulta).split()
        halladas = [k for k, v in productos.items() if all(p in limpio(v[0] + " " + k) for p in palabras)]
        if not halladas:
            st.warning(f"Sin resultados para «{consulta}».")

    coti = st.session_state.setdefault("coti", {})
    elegido = st.session_state.get("elegido") or (halladas[0] if halladas else None)
    izquierda, derecha = st.columns([3, 2])
    if elegido in productos:
        nombre, precio = productos[elegido]
        with izquierda:
            aviso_codigo_duplicado(elegido)
            st.markdown(f'<div class="etiqueta"><h2>{html.escape(nombre)}</h2>'
                        f'<div class="precio"><small>S/</small>{precio:,.2f}</div>'
                        f'Código: {html.escape(elegido)}</div>', unsafe_allow_html=True)
            if st.button("Sumar a la cotización", use_container_width=True):
                coti[elegido] = coti.get(elegido, 0) + 1
    with derecha:
        if len(halladas) > 1:
            for k in halladas[:6]:
                st.button(f"{productos[k][0]}  |  S/ {productos[k][1]:,.2f}", key=f"p_{k}",
                          on_click=st.session_state.update, kwargs={"elegido": k}, use_container_width=True)
            if len(halladas) > 6:
                st.caption(f"Hay {len(halladas)} resultados. Escribe algo más para afinar.")
        validos = {k: n for k, n in coti.items() if k in productos}
        if validos:
            st.subheader("Cotización")
            _, conflictos = diagnostico_duplicados()
            if conflictos.intersection(validos):
                st.caption("Hay códigos con diferencias en la base. Se utiliza el precio de la última fila; verifica esos importes antes de emitir la cotización.")
            for k, n in validos.items():
                st.write(f"{productos[k][0]}: S/ {n * productos[k][1]:,.2f}")
                col_cant, col_quitar = st.columns([2, 1])
                st.session_state[f"q_{k}"] = n
                col_cant.number_input("Cantidad", min_value=1, step=1, key=f"q_{k}",
                                      on_change=cambiar_cantidad, args=(k,), label_visibility="collapsed")
                col_quitar.button("Quitar", key=f"x_{k}", on_click=quitar, args=(k,), use_container_width=True)
            st.metric("Total", f"S/ {sum(n * productos[k][1] for k, n in validos.items()):,.2f}")
            st.button("Nueva cotización", on_click=coti.clear, use_container_width=True)

    st.caption(f"Precios de la lista cargada el {lista['fecha']}." if lista.get("fecha")
               else "Precios vigentes del catálogo.")


def pantalla_precios_actual():
    p=st.session_state.get("precio_producto")
    if p:
        k=clave_catalogo(p)
        coincidencias=[r for r in sv.cargar_inventario().to_dict("records") if clave_catalogo(r)==k]
        st.session_state.precio_producto=coincidencias[0] if len(coincidencias)==1 else None
    if st.session_state.get("precio_producto"):
        aviso_codigo_duplicado(clave_catalogo(st.session_state.precio_producto))
    with st.container(key="pm_precios"):
        pantalla_precios()


def titulo_simple(titulo="", *args, **kwargs):
    st.markdown(f'<div class="titulo">{html.escape(str(titulo))}</div>', unsafe_allow_html=True)


for _pantalla in (pantalla_inicio, pantalla_precios, pantalla_sesion, pantalla_inventario, pantalla_zonas, pantalla_resultados,
                  pantalla_analisis, pantalla_importar, pantalla_configuracion, pantalla_admin,
                  pantalla_seguridad_y_respaldo):
    _modulo = sys.modules.get(_pantalla.__module__)
    if _modulo is not None and hasattr(_modulo, "header"):
        _modulo.header = titulo_simple


def ahora():
    """Fecha y hora de Perú, sin depender del reloj del servidor."""
    return datetime.datetime.now(ZoneInfo("America/Lima"))


def hoy():
    return ahora().date()


def nombre_usuario():
    u = st.session_state.usuario
    if isinstance(u, str):
        return u
    datos = u if hasattr(u, "get") else getattr(u, "__dict__", {})
    datos = {str(k).lower(): v for k, v in datos.items()}
    for clave in ("nombrecompleto", "nombre", "nombre_completo", "name", "usuario", "username", "email", "correo"):
        if datos.get(clave):
            return str(datos[clave])
    return "equipo"


def excel_reporte(hojas, titulo, firmas=False):
    """Excel con logo, empresa, fecha y usuario. No se usa para importar."""
    from openpyxl.drawing.image import Image
    from openpyxl.styles import Alignment, Font, PatternFill
    salida = io.BytesIO()
    with pd.ExcelWriter(salida, engine="openpyxl") as libro:
        for nombre, tabla in hojas.items():
            tabla.to_excel(libro, sheet_name=nombre, index=False, startrow=5)
            h = libro.sheets[nombre]
            for col in range(1, len(tabla.columns) + 1):
                celda = h.cell(6, col)
                celda.font = Font(bold=True, color="FFFFFF")
                celda.fill = PatternFill("solid", fgColor="A91B24")
                celda.alignment = Alignment(wrap_text=True, vertical="center")
                h.column_dimensions[celda.column_letter].width = 18
            h.column_dimensions["B"].width = 36
            h["B1"], h["B2"] = str(_est.nombre), titulo
            h["B3"] = f"Emitido: {ahora():%d/%m/%Y %H:%M}"
            h["B4"] = f"Usuario: {nombre_usuario()}"
            h["B1"].font = Font(bold=True, size=14)
            ruta = os.path.join(BASE_DIR, _est.logo_ruta) if _est.logo_ruta else ""
            if os.path.isfile(ruta):
                try:
                    logo = Image(ruta)
                    escala = min(120 / logo.width, 70 / logo.height)
                    logo.width, logo.height = logo.width * escala, logo.height * escala
                    h.add_image(logo, "A1")
                except Exception:
                    pass  # un logo en formato no admitido no impide la descarga
            h.page_setup.orientation = "landscape"
            h.sheet_properties.pageSetUpPr.fitToPage = True
            h.page_setup.fitToHeight = 0
            if firmas:
                fila = h.max_row + 4
                for col, rotulo in ((1, "Elaborado por"), (2, "Aprobado por")):
                    h.cell(fila, col, "______________________")
                    h.cell(fila + 1, col, rotulo)
    return salida.getvalue()


def tablero_resumen(lista, contados, vencen):
    """Indicadores y gráficos calculados solo con datos de la lista."""
    productos = lista["productos"]
    unidades, sin_stock, venta, costo, categorias, costos = 0, 0, 0, 0, {}, {}
    for k, (_, precio) in productos.items():
        extra = lista.get("extras", {}).get(k, {})
        fila = extra.get("fila", {})
        stock = pd.to_numeric(fila.get("STOCK"), errors="coerce")
        if pd.isna(stock):
            continue
        stock = max(float(stock), 0)
        unidades += stock
        sin_stock += stock == 0
        venta += stock * precio
        costo += stock * a_precio(fila.get("PRECIO COMPRA", ""))
        cat = extra.get("categoria") or "Sin categoría"
        categorias[cat] = categorias.get(cat, 0) + stock * precio
        costos[cat] = costos.get(cat, 0) + stock * a_precio(fila.get("PRECIO COMPRA", ""))
    kpis = [("Productos", f"{len(productos):,}", ""), ("Unidades en stock", f"{unidades:,.0f}", ""),
            ("Sin stock", f"{sin_stock:,}", " alerta"), ("Vencidos o por vencer", f"{vencen:,}" if vencen is not None else "—", " alerta")]
    avance = round(100 * contados / len(productos)) if productos else 0
    top = sorted(categorias.items(), key=lambda x: x[1], reverse=True)[:10]
    mayor = (top[0][1] if top else 0) or 1
    barras = "".join(f'<div class="barra"><span>{html.escape(str(c))}</span>'
                     f'<div><i style="width:{100 * v / mayor:.0f}%"></i></div><span>S/ {v:,.0f}</span></div>'
                     for c, v in top) or "<p>El listado no tiene datos de stock.</p>"
    techo = max([mayor] + [costos[c] for c, _ in top[:6]])
    grupos = "".join(f'<div><p><i style="height:{100 * v / techo:.0f}%" title="Venta S/ {v:,.0f}"></i>'
                     f'<i style="height:{100 * costos[c] / techo:.0f}%" title="Compra S/ {costos[c]:,.0f}"></i></p>'
                     f'<span>{html.escape(str(c))}</span></div>' for c, v in top[:6])
    st.markdown(
        '<div class="tablero fila-kpi">'
        + "".join(f'<div class="caja kpi{c}"><b>{v}</b>{r}</div>' for r, v, c in kpis)
        + '</div><div class="tablero-2">'
        f'<div class="caja"><strong>Valor del inventario</strong><p>A precio de venta</p><h3>S/ {venta:,.0f}</h3>'
        f'<p>A precio de compra</p><h3>S/ {costo:,.0f}</h3></div>'
        f'<div class="caja"><strong>Avance del conteo</strong>'
        f'<div class="dona" style="background:conic-gradient(#2e7d32 {avance}%, #e6e6e6 0)"><span>{avance}%</span></div>'
        f'<div style="text-align:center">{contados} de {len(productos)} productos</div></div>'
        f'<div class="caja top"><strong>Top 10 categorías por valor</strong>{barras}</div>'
        f'<div class="caja ancha"><strong>Venta (verde) y compra (rojo) por categoría</strong>'
        f'<div class="columnas">{grupos}</div></div></div>',
        unsafe_allow_html=True)


# V2.2 — Control de vencimientos: observaciones por producto, fecha y lote.
# No es un movimiento de stock ni modifica los conteos o el catálogo oficial.
CAB_VENC = ["IdRegistro", "FechaHora", "Usuario", "CodigoBarras", "CodigoProducto",
            "Producto", "Lote", "FechaVencimiento", "Cantidad", "Observacion"]
TABLA_VENC = "ControlVencimientos"
from inventario.nucleo.esquemas import TABLAS as _tablas_pm
_tablas_pm["control_vencimientos"] = (TABLA_VENC, CAB_VENC)


def fecha_vencimiento(valor):
    if valor is None or pd.isna(valor):
        return None
    if isinstance(valor, datetime.datetime):
        return valor.date()
    if isinstance(valor, datetime.date):
        return valor
    t = str(valor).strip()
    for formato in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%Y/%m/%d"):
        try:
            return datetime.datetime.strptime(t.split(" ")[0].split("T")[0], formato).date()
        except ValueError:
            pass
    return None


def fecha_vencimiento_catalogo(fila):
    for clave, valor in fila.items():
        k = re.sub(r"[^a-z]", "", limpio(str(clave)))
        if k in ("vencimiento", "fechavencimiento", "fechadevencimiento", "fechacaducidad", "caducidad"):
            fecha = fecha_vencimiento(valor)
            if fecha:
                return fecha.isoformat()
    return ""


def cantidad_vencimiento(v):
    try:
        n = float(v)
        return n if math.isfinite(n) and n >= 0 else None
    except (TypeError, ValueError):
        return None


def codigo_vencimiento(codigo, sku, lista):
    codigo = limpiar_codigo(str(codigo or "")).upper()
    k = codigo_actual(codigo, lista)
    if k in lista["productos"]:
        return k
    sku = str(sku or "").strip().upper()
    candidatos = [k for k,e in lista["extras"].items() if sku and str(e.get("sku","")).strip().upper() == sku]
    return candidatos[0] if len(candidatos) == 1 else (codigo or sku)


def registros_vencimiento():
    b = backend()
    if not b.existe(TABLA_VENC):
        return []
    ws = b.tabla(TABLA_VENC, crear=False)
    if ws.row_values(1) != CAB_VENC:
        raise ValueError("El control de vencimientos tiene encabezados inesperados.")
    grid = ws.get_all_values()
    return [dict(zip(CAB_VENC, list(r)+[""]*max(0,len(CAB_VENC)-len(r)))) for r in grid[1:]]


def clave_vencimiento(r, lista):
    k = codigo_vencimiento(r.get("CodigoBarras"), r.get("CodigoProducto"), lista)
    d = fecha_vencimiento(r.get("FechaVencimiento"))
    return k, d, str(r.get("Lote", "")).strip().casefold()


def vigentes_vencimiento(registros, lista):
    actuales = {}
    for r in registros:
        clave = clave_vencimiento(r, lista)
        if clave[0] and clave[1] and cantidad_vencimiento(r.get("Cantidad")) is not None:
            actuales[clave] = r
    return actuales


def estado_vencimiento(dias):
    if dias < 0: return "Vencido"
    if dias == 0: return "Vence hoy"
    if dias <= 7: return "1 a 7 días"
    if dias <= 15: return "8 a 15 días"
    if dias <= 30: return "16 a 30 días"
    return "Más de 30 días"


def alertas_vencimiento(lista, activos, registros, entradas, lotes, fecha_hoy):
    """Prioridad por producto/fecha: verificación manual > lotes > lector > referencia.
    Un lote manual cerrado no vuelve a aparecer por una lectura histórica.
    """
    manual = vigentes_vencimiento(registros, lista)
    filas = {}
    fuentes_lotes = set()
    fechas_manual = {(k,d) for k,d,_ in manual}
    fechas_fisicas = set(fechas_manual)
    retiradas = set()
    def agregar(k, d, lote, cantidad, fuente, nombre="", sku=""):
        if not k or not d:
            return
        extra = lista["extras"].get(k, {})
        stock = cantidad_vencimiento(extra.get("fila",{}).get("STOCK"))
        costo = cantidad_vencimiento(extra.get("fila",{}).get("PRECIO COMPRA"))
        dias = (d - fecha_hoy).days
        filas[(k,d,lote.casefold())] = {
            "Código": k, "SKU": extra.get("sku", sku),
            "Producto": lista["productos"].get(k, [nombre or k])[0],
            "Lote": lote, "Vencimiento": d.isoformat(), "Días restantes": dias,
            "Estado": estado_vencimiento(dias), "Cantidad verificada": cantidad,
            "Stock sistema": stock, "Valor a costo (S/)": round(cantidad*costo, 2) if cantidad is not None and costo is not None else None,
            "Origen": fuente, "Catálogo": "Activo" if k in activos else "Inactivo/no disponible"}
    # Conservar todos los lotes distintos, sin sumar copias de la misma clave.
    for r in lotes:
        k = codigo_vencimiento("", r.get("CodigoProducto"), lista)
        d = fecha_vencimiento(r.get("FechaVencimiento"))
        lote = str(r.get("Lote","")).strip()
        q = cantidad_vencimiento(r.get("Cantidad"))
        if not k or not d or q is None:
            continue
        fechas_fisicas.add((k,d))
        fuentes_lotes.add((k,d))
        if (k,d,"") in manual or (k,d,lote.casefold()) in manual:
            continue
        if q > 0:
            agregar(k,d,lote,q,"Lotes",sku=str(r.get("CodigoProducto","")))
        else:
            filas.pop((k,d,lote.casefold()),None)
    lecturas = {}
    for r in entradas:
        if len(r) < 2:
            continue
        k = codigo_vencimiento(r[0],"",lista)
        q = cantidad_vencimiento(r[1])
        vencido = r[2] if len(r)>2 else False
        d = fecha_vencimiento(r[3]) if len(r)>3 else None
        if vencido or (q == 0 and len(r)>4 and cantidad_vencimiento(r[4])):
            retiradas.add(k)
        if k and d and q and not vencido:
            fechas_fisicas.add((k,d))
            lecturas[k,d] = lecturas.get((k,d),0) + q
    for (k,d),q in lecturas.items():
        if (k,d) not in fechas_manual and (k,d) not in fuentes_lotes:
            agregar(k,d,"",q,"Conteo con lector")
    for (k,d,lote),r in manual.items():
        q = cantidad_vencimiento(r["Cantidad"])
        if q > 0:
            agregar(k,d,str(r.get("Lote","")).strip(),q,"Control manual",r.get("Producto",""),r.get("CodigoProducto",""))
    # La fecha de una planilla no demuestra cuántas unidades caducan ese día.
    for k in activos:
        extra = lista["extras"].get(k,{})
        fecha = extra.get("fecha_vencimiento_importada", fecha_vencimiento_catalogo(extra.get("fila",{})))
        d = fecha_vencimiento(fecha)
        if d and (k,d) not in fechas_fisicas and k not in retiradas and cantidad_vencimiento(extra.get("fila",{}).get("STOCK")) != 0:
            agregar(k,d,"",None,"Catálogo (referencia)")
    columnas = ["Código","SKU","Producto","Lote","Vencimiento","Días restantes","Estado","Cantidad verificada","Stock sistema","Valor a costo (S/)","Origen","Catálogo"]
    return pd.DataFrame(sorted(filas.values(),key=lambda r:(r["Días restantes"],r["Producto"],r["Lote"])),columns=columnas)


def cargar_alertas_vencimiento(lista=None, registros=None):
    lista = lista if lista is not None else leer_lista(True)
    activos = set(leer_lista()["productos"])
    registros = registros if registros is not None else registros_vencimiento()
    entradas = []
    for ruta in archivos_conteo(lista):
        with open(ruta,encoding="utf-8") as f:
            entradas.extend(json.load(f).get("hist", []))
    nombre_lotes, _ = _tablas_pm["lotes"]
    lotes = datos().df("lotes").to_dict("records") if backend().existe(nombre_lotes) else []
    return alertas_vencimiento(lista,activos,registros,entradas,lotes,hoy())


def guardar_vencimiento(codigo, fecha, lote, cantidad, observacion, esperado=""):
    u = st.session_state.usuario
    if not permisos.tiene(u,"contar"):
        raise ValueError("No tienes permiso para registrar vencimientos.")
    q = cantidad_vencimiento(cantidad)
    if fecha is None or q is None:
        raise ValueError("Indica una fecha válida y una cantidad verificada.")
    lote = str(lote).strip()
    observacion = str(observacion).strip()
    with _cerrojo(), backend()._cerrojo:
        lista = leer_lista(True)
        activos = leer_lista()["productos"]
        if backend().existe(TABLA_VENC):
            hoja = backend().tabla(TABLA_VENC,crear=False)
            if hasattr(hoja,"_invalidar"):
                hoja._invalidar()
        actuales = vigentes_vencimiento(registros_vencimiento(),lista)
        anterior = actuales.get((codigo,fecha,lote.casefold()))
        if str((anterior or {}).get("IdRegistro","")) != str(esperado):
            raise ValueError("Este lote/fecha ya existe o cambió. Selecciónalo de nuevo antes de guardar.")
        if q > 0 and any(k == codigo and d == fecha and bool(l) != bool(lote)
                         and cantidad_vencimiento(r.get("Cantidad")) > 0
                         for (k,d,l),r in actuales.items()):
            raise ValueError("Ya existe una verificación de esta fecha con otro nivel de detalle (con lote o sin lote). Cierra primero el registro anterior para no duplicar cantidades.")
        if codigo not in activos and not anterior:
            raise ValueError("El producto ya no está activo en el catálogo.")
        if q == 0 and (not anterior or not observacion or not permisos.es_supervision(u)):
            raise ValueError("Para cerrar un registro se necesita un supervisor y el motivo del retiro.")
        extra = lista["extras"].get(codigo,{})
        r = [os.urandom(16).hex(), ahora().isoformat(timespec="seconds"), str(u.get("Usuario",nombre_usuario())),
             codigo, extra.get("sku",(anterior or {}).get("CodigoProducto","")),
             lista["productos"].get(codigo,[(anterior or {}).get("Producto",codigo)])[0],
             lote, fecha.isoformat(), q, observacion]
        ws = backend().tabla(TABLA_VENC,CAB_VENC)
        if ws.row_values(1) != CAB_VENC:
            raise ValueError("No se guardó: encabezados inesperados.")
        ws.append_row(r,value_input_option="RAW")


def vista_vencimientos(df):
    if permisos.es_supervision(st.session_state.usuario):
        return df
    return df.drop(columns=["Valor a costo (S/)","Stock sistema"],errors="ignore")


def excel_vencimientos(hojas):
    # Observaciones y códigos son texto, nunca fórmulas de Excel.
    from openpyxl import load_workbook
    libro = load_workbook(io.BytesIO(excel(hojas)))
    for hoja in libro:
        for fila in hoja.iter_rows(min_row=2):
            for celda in fila:
                if celda.data_type == "f":
                    celda.data_type = "s"
    f = io.BytesIO()
    libro.save(f)
    return f.getvalue()


def pantalla_vencimientos():
    titulo_simple("Vencimientos")
    registros = registros_vencimiento()
    lista = leer_lista(True)
    activos = leer_lista()["productos"]
    df = cargar_alertas_vencimiento(lista,registros)
    st.caption("Controla las fechas por producto y lote, sin alterar el stock de tu sistema.")
    if st.session_state.pop("v22_guardado",False):
        st.success("Verificación guardada. El historial se conserva.")
    tramos = [("Vencidos",df["Días restantes"]<0),("Hoy a 7 días",df["Días restantes"].between(0,7)),
              ("8 a 15 días",df["Días restantes"].between(8,15)),("16 a 30 días",df["Días restantes"].between(16,30))]
    with st.container(key="pm_venc_tramos"):
        for col,(titulo,filtro) in zip(st.columns(4),tramos):
            col.metric(titulo,df.loc[filtro,"Código"].nunique(),help="Productos únicos dentro de este plazo")
    pendientes = df[df["Días restantes"]<=30]
    if not pendientes.empty:
        st.warning(f"{pendientes['Código'].nunique()} productos con fecha vencida o próxima (30 días). Revisa y verifica físicamente.")
    else:
        st.info("No hay fechas registradas con alerta de 30 días. Esto no confirma que todo el inventario esté vigente.")
    alertas, registrar, historial = st.tabs(["Alertas","Registrar fecha","Historial"])
    with alertas:
        plazo = st.selectbox("Mostrar",["Vencidos y próximos (30 días)","Solo vencidos","Hoy a 7 días","8 a 15 días","16 a 30 días","Todas las fechas"],key="v22_plazo")
        filtros = [df["Días restantes"]<=30,df["Días restantes"]<0,df["Días restantes"].between(0,7),
                   df["Días restantes"].between(8,15),df["Días restantes"].between(16,30),df["Días restantes"].notna()]
        vista = df[filtros[["Vencidos y próximos (30 días)","Solo vencidos","Hoy a 7 días","8 a 15 días","16 a 30 días","Todas las fechas"].index(plazo)]]
        buscar = st.text_input("Filtrar producto, SKU o código",key="v22_filtro")
        if buscar.strip():
            vista = vista[vista.apply(lambda r: limpio(buscar.strip()) in limpio(" ".join(str(r[k]) for k in ("Producto","SKU","Código"))),axis=1)] if not vista.empty else vista
        st.caption("Cantidad vacía = fecha de referencia sin unidades verificadas. Las cantidades del lector corresponden al último conteo vigente. Si verificas manualmente una fecha, registra todos sus lotes: la verificación sustituye la lectura sin lote de esa fecha.")
        if permisos.es_supervision(st.session_state.usuario):
            valor = vista["Valor a costo (S/)"].sum(min_count=1)
            st.metric("Valor referencial a costo",f"S/ {valor:,.2f}" if pd.notna(valor) else "Sin cantidad valorizable")
        visible = vista_vencimientos(vista)
        st.dataframe(visible,hide_index=True,use_container_width=True)
        st.download_button("Descargar alertas (Excel)",excel_vencimientos({"Alertas":visible}),file_name="alertas_vencimientos.xlsx",mime=MIME_EXCEL,key="v22_xlsx")
    with registrar:
        if not permisos.tiene(st.session_state.usuario,"contar"):
            st.info("Tu acceso es de consulta.")
        else:
            actuales = vigentes_vencimiento(registros,lista)
            escaneado = camara_movil("vencimientos")
            if escaneado:
                st.session_state["v22_buscar"] = escaneado
            buscar = st.text_input("Escanea o busca por nombre, SKU o código",key="v22_buscar")
            if buscar.strip():
                universo = {**activos, **{k:lista["productos"].get(k,[r.get("Producto",k)]) for (k,_,_),r in actuales.items()}}
                exacto = codigo_vencimiento(buscar,"",lista)
                opciones = [exacto] if exacto in universo else [k for k,p in universo.items() if all(t in limpio(f"{k} {p[0]} {lista['extras'].get(k,{}).get('sku','')}") for t in limpio(buscar).split())][:100]
                if not opciones:
                    st.info("No encontramos ese producto.")
                else:
                    k = st.selectbox("Producto",opciones,format_func=lambda k:f"{universo[k][0]} · {k}",key="v22_producto")
                    existentes = [(key,r) for key,r in actuales.items() if key[0]==k]
                    opciones_reg = ([None] if k in activos else []) + [key for key,_ in existentes]
                    eleccion = st.selectbox("Registro",opciones_reg,format_func=lambda x: "Nuevo lote / fecha" if x is None else f"{x[1]:%d/%m/%Y} · {actuales[x].get('Lote') or 'Sin lote'} · {actuales[x]['Cantidad']} unidades",key="v22_reg_"+k)
                    anterior = actuales.get(eleccion,{})
                    id_anterior = str(anterior.get("IdRegistro",""))
                    with st.form("v22_form_"+k+"_"+id_anterior):
                        fecha = st.date_input("Fecha de vencimiento",value=eleccion[1] if eleccion else None,min_value=datetime.date(1900,1,1),max_value=datetime.date(2100,12,31),disabled=eleccion is not None)
                        lote = st.text_input("Lote (opcional)",value=str(anterior.get("Lote","")),disabled=eleccion is not None)
                        q = st.number_input("Cantidad física de este lote / fecha",value=None,min_value=0.0,step=1.0)
                        nota = st.text_area("Observación / motivo de retiro")
                        st.caption("Guarda la cantidad total verificada, no una suma. Para cerrar un registro, un supervisor debe guardar 0 e indicar el motivo. No se descuenta stock automáticamente.")
                        enviar = st.form_submit_button("Guardar verificación",use_container_width=True)
                    if enviar:
                        try:
                            guardar_vencimiento(k,fecha,lote,q,nota,id_anterior)
                        except ValueError as exc:
                            st.error(str(exc))
                        else:
                            st.session_state["v22_guardado"] = True
                            st.rerun()
    with historial:
        h = pd.DataFrame(registros,columns=CAB_VENC).iloc[::-1].drop(columns=["IdRegistro"])
        h["Cantidad"] = pd.to_numeric(h["Cantidad"],errors="coerce")
        st.caption("Todas las verificaciones guardadas, incluso los registros cerrados con cantidad cero.")
        st.dataframe(h,hide_index=True,use_container_width=True)
        st.download_button("Descargar historial (Excel)",excel_vencimientos({"Historial":h}),file_name="historial_vencimientos.xlsx",mime=MIME_EXCEL,key="v22_hist_xlsx")



def pantalla_panel():
    """Tablero principal; el panel original queda disponible debajo."""
    titulo_simple(f"Bienvenido, {nombre_usuario()}")
    lista = leer_lista()
    productos = lista["productos"]
    entradas = []
    for ruta in archivos_conteo(lista):
        with open(ruta, encoding="utf-8") as f:
            entradas += json.load(f)["hist"]
    conteo = resumir(entradas, lista)
    try:
        alertas = cargar_alertas_vencimiento()
        vencen = alertas[alertas["Días restantes"] <= 30]
        total_vencen = vencen["Código"].nunique()
    except Exception as exc:
        st.warning("No se pudieron consultar las alertas de vencimiento. Revisa la pantalla Vencimientos.")
        errores.registrar_error("alertas de vencimientos",exc)
        vencen = pd.DataFrame()
        total_vencen = None
    contados = sum(k in productos for k in conteo)
    if not productos:
        st.warning("No hay un listado de productos cargado, por eso el tablero está en cero. "
                   "Súbelo en «Ajustes → Importar datos».")
    abierta = sv.obtener_sesion_abierta()
    if abierta:
        contados = sv.metricas_cobertura(abierta["IdSesion"], abierta["Sucursal"])["contados"]
    tablero_resumen(lista, contados, total_vencen)
    st.subheader("Pendientes")
    tarjetas = [("Vencidos y próximos (30 días)", total_vencen if total_vencen is not None else "—", "Vencimientos", "Ver vencimientos"),
                ("Sin pasar a facturación", sum(not m["hecho"] for m in lista.get("modificados", {}).values()),
                 "Modificados", "Ver modificados")]
    if "Cambios" in permitidas:
        tarjetas.insert(0, ("Cambios de precio pendientes",
                            sum(not m["hecho"] and m["codigo"] in productos for m in lista.get("precios", {}).values()),
                            "Cambios", "Revisar precios"))
    for i, (columna, (rotulo, valor, ruta, accion)) in enumerate(zip(st.columns(len(tarjetas)), tarjetas)):
        columna.metric(rotulo, valor)
        if ruta in permitidas:
            columna.button(accion, key=f"panel_{i}", on_click=ir, args=(ruta,), use_container_width=True)
    if not vencen.empty:
        with st.expander("Detalle de vencimientos"):
            st.dataframe(vista_vencimientos(vencen),hide_index=True,use_container_width=True)
    if st.toggle("Ver el panel anterior"):
        pantalla_inicio()


def cabecera():
    """Logo y nombre de la empresa, tomados de la configuración original."""
    ruta = os.path.join(BASE_DIR, _est.logo_ruta) if _est.logo_ruta else ""
    logo = ""
    if os.path.isfile(ruta):
        tipo = mimetypes.guess_type(ruta)[0] or "image/png"
        with open(ruta, "rb") as f:
            logo = f'<img src="data:{tipo};base64,{base64.b64encode(f.read()).decode()}" alt="Logo">'
    st.markdown(f'<div class="marca">{logo}<div><strong>{html.escape(_est.nombre)}</strong>'
                f'<span>{html.escape(_est.app_titulo)}</span></div></div>', unsafe_allow_html=True)


def ir(ruta):
    st.session_state.pagina = ruta
    st.session_state.gs_q = ""
    if ruta == "Precios":
        st.session_state.pop("precio_producto", None)
        st.session_state.pop("precio_ultimo_codigo_scan", None)


GRUPOS = {
    "Tienda": ("Precios", "Caja", "Etiquetas", "Cambios"),
    "Compras": ("Reposición",),
    "Inventario": ("Sesión", "Inventario", "Pendientes", "Vencimientos", "Zonas", "Modificados"),
    "Reportes": ("Inicio", "Resultados", "Análisis"),
}
ICONOS = {
    "Inicio": "dashboard", "Precios": "sell", "Caja": "request_quote", "Etiquetas": "label",
    "Cambios": "trending_up", "Escáner": "barcode_scanner", "Sesión": "add_box", "Inventario": "inventory_2",
    "Vencimientos": "event", "Pendientes": "playlist_remove", "Zonas": "grid_view", "Modificados": "edit_note", "Resultados": "fact_check", "Análisis": "bar_chart",
    "Importar datos": "upload_file", "Reposición": "shopping_cart", "Configuración": "settings", "Administración": "group",
    "Seguridad y respaldos": "shield", "Cierre": "task_alt",
}


# Usuario (en minúsculas) -> nombre del archivo de su foto en la carpeta assets.
FOTOS = {
    "humberto": "75895270",
}


def avatar(usuario):
    """Foto del usuario; si no existe, su inicial."""
    archivo = FOTOS.get(usuario.strip().lower())
    carpeta = os.path.join(BASE_DIR, "assets")
    if archivo and os.path.isdir(carpeta):
        for nombre in os.listdir(carpeta):
            base, ext = os.path.splitext(nombre)
            if base == archivo and ext.lower() in (".jpg", ".jpeg", ".png"):
                tipo = "image/png" if ext.lower() == ".png" else "image/jpeg"
                with open(os.path.join(carpeta, nombre), "rb") as f:
                    datos = base64.b64encode(f.read()).decode("ascii")
                return f'<img class="avatar" src="data:{tipo};base64,{datos}" alt="Foto">'
    return f'<div class="avatar">{html.escape(usuario[:1].upper())}</div>'


def datos_usuario():
    usuario = nombre_usuario()
    sucursal = st.session_state.get("sucursal")
    detalle = sucursal if isinstance(sucursal, str) else "Usuario conectado"
    st.markdown(f'<div class="usuario">{avatar(str(getattr(st.session_state.usuario, "get", lambda *_: usuario)("Usuario", usuario)))}<strong>{html.escape(str(usuario))}</strong>'
                f'<span>{html.escape(detalle)}</span></div>', unsafe_allow_html=True)


def ir_desde_menu(ruta):
    ir(ruta)
    st.session_state["_cerrar_menu"] = time.time()


def cerrar_menu_en_celular():
    """En pantallas angostas, cierra el menú después de elegir una opción."""
    marca = st.session_state.pop("_cerrar_menu", None)
    if not marca:
        return
    st.html(f"""<script>/* {marca} */
    if (window.innerWidth < 768) {{
        const b = document.querySelector('[data-testid="stSidebarCollapseButton"] button');
        if (b) b.click();
    }}
    </script>""", unsafe_allow_javascript=True)


def boton(ruta, donde, clave):
    donde.button(PAGINAS[ruta][0], key=f"{clave}_{ruta}", use_container_width=True,
                 icon=f":material/{ICONOS.get(ruta, 'chevron_right')}:",
                 type="primary" if st.session_state.pagina == ruta else "secondary",
                 on_click=ir_desde_menu if clave == "menu" else ir, args=(ruta,))


# ---------- Descargas en Excel ----------
MIME_EXCEL = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
_streamlit_original = st


def campo_numerico_excel(nombre):
    n = "".join(c for c in unicodedata.normalize("NFD", str(nombre).casefold()) if not unicodedata.combining(c))
    n = re.sub(r"[^a-z0-9%]", "", n)
    # Los códigos, SKU, identificadores, fechas y nombres se mantienen como texto.
    return (n.startswith(("stock","cantidad","precio","costo","valor","unidades","productos",
                          "exactitud","impacto","desfase","cobertura","conteos","horas","%"))
            or n in {"diferencia","ajuste","faltantes","sobrantes","ok","vencidos",
                     "cerosverificados","nolocalizados","pendientes","descuento",
                     "productospendientes","total","n"})


def convertir_csv_excel(contenido):
    """Preserva códigos con ceros iniciales y convierte cantidades/importes en números."""
    df = pd.read_csv(io.BytesIO(contenido), dtype=str, keep_default_na=False, encoding="utf-8-sig")
    for c in df.columns:
        if campo_numerico_excel(c):
            texto = df[c].astype(str).str.strip()
            numeros = pd.to_numeric(texto, errors="coerce")
            if numeros[texto.ne("")].notna().all():
                df[c] = numeros
    salida = io.BytesIO()
    with pd.ExcelWriter(salida, engine="openpyxl") as libro:
        df.to_excel(libro, sheet_name="Datos", index=False)
        # No convertir textos que empiezan con "=" en fórmulas.
        h=libro.sheets["Datos"]
        for fila in h.iter_rows(min_row=2):
            for celda in fila:
                if celda.data_type == "f":
                    celda.data_type = "s"
    return salida.getvalue()


@_streamlit_original.cache_data(show_spinner=False, max_entries=40)
def dar_formato_excel(contenido, archivo):
    """Tablas Excel reales (Ctrl+T), filtros, encabezados y anchuras.
    No cambia los nombres de hoja, encabezados, datos ni ubicación de las firmas.
    """
    from openpyxl import load_workbook
    from openpyxl.worksheet.table import Table, TableStyleInfo
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    libro=load_workbook(io.BytesIO(contenido))
    base=os.path.basename(str(archivo)).lower()
    fila_cabecera=2 if base=="productos_modificados.xlsx" else 6 if base in ("reporte_modificados.xlsx","desfase.xlsx") else 1
    nombres_ocupados={n for h in libro.worksheets for n in h.tables}
    contador=1
    for h in libro.worksheets:
        if h.max_row<fila_cabecera:
            continue
        encabezados=[h.cell(fila_cabecera,c).value for c in range(1,h.max_column+1)]
        while encabezados and encabezados[-1] is None:
            encabezados.pop()
        if not encabezados or any(not isinstance(v,str) or not v.strip() for v in encabezados):
            continue
        if len({v.casefold() for v in encabezados})!=len(encabezados):
            continue
        ancho=len(encabezados)
        final=h.max_row
        # El informe de desfase tiene firmas después de una separación:
        # quedan fuera de la tabla y se conservan exactamente.
        if fila_cabecera==6:
            final=fila_cabecera
            for r in range(fila_cabecera+1,h.max_row+1):
                if not any(h.cell(r,c).value is not None for c in range(1,ancho+1)):
                    break
                final=r
        rango=f"A{fila_cabecera}:{get_column_letter(ancho)}{final}"
        if final>fila_cabecera and not h.tables:
            while f"TablaPremium{contador}" in nombres_ocupados:
                contador+=1
            nombre=f"TablaPremium{contador}"
            nombres_ocupados.add(nombre)
            t=Table(displayName=nombre,ref=rango)
            t.tableStyleInfo=TableStyleInfo(name="TableStyleMedium3",showFirstColumn=False,
                                           showLastColumn=False,showRowStripes=True,showColumnStripes=False)
            h.add_table(t)
        elif final==fila_cabecera and not h.tables:
            # Una hoja sin registros conserva encabezados y filtros sin inventar una fila.
            h.auto_filter.ref=rango
        h.freeze_panes=f"A{fila_cabecera+1}"
        h.sheet_view.showGridLines=False
        h.row_dimensions[fila_cabecera].height=28
        for c, encabezado in enumerate(encabezados,1):
            celda=h.cell(fila_cabecera,c)
            celda.font=Font(bold=True,color="FFFFFF")
            celda.fill=PatternFill("solid",fgColor="A91B24")
            celda.alignment=Alignment(vertical="center",wrap_text=True)
            muestra=[len(str(h.cell(r,c).value or "")) for r in range(fila_cabecera+1,min(final,fila_cabecera+150)+1)]
            medida=max([len(encabezado),12]+muestra)+3
            letra=get_column_letter(c)
            h.column_dimensions[letra].width=min(55,max(13,medida))
            normal=limpio(encabezado).replace(" ","")
            if "codigo" in normal or normal=="sku" or normal.startswith("id"):
                # El tipo de celda se conserva; cuando ya es texto, se protege
                # su visualización sin notación científica.
                for r in range(fila_cabecera+1,final+1):
                    v=h.cell(r,c)
                    if isinstance(v.value,str):
                        v.number_format="@"
    resultado=io.BytesIO()
    libro.save(resultado)
    return resultado.getvalue()


class DescargasExcel:
    """Adaptador limitado a las descargas de esta app y sus pantallas originales."""
    def __getattr__(self,nombre):
        return getattr(_streamlit_original,nombre)

    def text_area(self,label,*args,**kwargs):
        if str(label).startswith(("Sucursales (","Sucursales o locales")):
            return SUCURSAL_UNICA
        return _streamlit_original.text_area(label,*args,**kwargs)

    def selectbox(self,label,*args,**kwargs):
        if str(label)=="Filtrar por sucursal":
            return "Todas"
        return _streamlit_original.selectbox(label,*args,**kwargs)

    def download_button(self,label,data,file_name=None,mime=None,*args,**kwargs):
        nombre=str(file_name or "")
        es_csv=nombre.lower().endswith(".csv") or str(mime).split(";")[0]=="text/csv"
        if es_csv:
            # Las pantallas antiguas ofrecen CSV y Excel para el mismo listado.
            # Se conserva un único botón cuando ya existe uno de Excel.
            if nombre=="inventario_completo.csv" or nombre.startswith(("faltantes_","sobrantes_")):
                return False
        es_excel=nombre.lower().endswith(".xlsx") or mime==MIME_EXCEL
        if es_csv or es_excel:
            try:
                if hasattr(data,"getvalue"):
                    contenido=data.getvalue()
                elif isinstance(data,str):
                    contenido=data.encode("utf-8-sig")
                else:
                    contenido=bytes(data)
                if es_csv:
                    contenido=convertir_csv_excel(contenido)
                    nombre=os.path.splitext(nombre or "datos.csv")[0]+".xlsx"
                    if nombre.startswith("inventario_") and nombre!="inventario_completo.xlsx":
                        nombre=nombre.replace("inventario_","detalle_",1)
                    label=re.sub(r"(?i)\bCSV\b","Excel",label)
                data=dar_formato_excel(contenido,nombre)
                file_name=nombre
                mime=MIME_EXCEL
            except Exception:
                # Nunca entregar CSV disfrazado de Excel. Si una descarga XLSX
                # ya era válida, conserva el original aun si el formato falla.
                if es_csv:
                    _streamlit_original.warning("No se pudo preparar esta descarga en Excel.")
                    return False
                _streamlit_original.warning("El archivo Excel se descargará sin el formato de tabla.")
        return _streamlit_original.download_button(label,data,file_name,mime,*args,**kwargs)


# No se altera Streamlit globalmente ni se toca el código del paquete inventario.
st=DescargasExcel()
for _nombre_modulo,_modulo_descargas in list(sys.modules.items()):
    if _nombre_modulo.startswith("inventario.pantallas.") and _modulo_descargas is not None:
        if getattr(_modulo_descargas,"st",None) is not None:
            _modulo_descargas.st=st
_resultados_mod.st = _StreamlitResultados()


for _k, _v in {"autenticado": False, "usuario": None, "pagina": "Precios", "gs_q": ""}.items():
    st.session_state.setdefault(_k, _v)

# --- conexión y configuración ---
try:
    backend()
    c = cfg()
except Exception as exc:
    header("No se pudo conectar", "Revisa la configuración de datos")
    codigo = errores.registrar_error("conexión inicial", exc)
    st.error(f"No se pudo abrir el almacenamiento de datos. Código de error: ERR-{codigo}.")
    st.info("Revisa que el archivo de datos exista y esté compartido con la cuenta de servicio, "
            "o la dirección de la base de datos en la configuración.")
    if st.button("Reintentar"):
        refrescar_conexion()
        st.rerun()
    st.stop()

inyectar_estilos()
ui_pwa_inyectar()

# --- primera vez ---
try:
    if necesita_asistente():
        asistente_inicial()
except Exception as exc:
    mostrar_error_google(exc, "la configuración inicial")
    st.stop()

# --- acceso ---
if not st.session_state.autenticado:
    st.session_state.pop("_app_lista", None)
    # Cada inicio de sesión empieza en Precios.
    st.session_state.pagina = "Precios"
    st.session_state["_pm_abrir_precios"] = True
    for _k in ("_inicio", "coti", "consulta", "elegido"):
        st.session_state.pop(_k, None)
    # No dejar borradores del escáner al cerrar sesión; los conteos confirmados
    # permanecen intactos en su almacenamiento original.
    for _k in list(st.session_state.keys()):
        if isinstance(_k, str) and (_k.startswith(("pmcam_evento_", "pmcam_origen_", "pmcam_reabrir_", "v21_", "v22_")) or re.fullmatch(r"esc_[0-9a-f]{16}_(codigo|cantidad|vencidas|vence|limpiar|guardado)", _k)):
            st.session_state.pop(_k, None)
    try:
        pantalla_login_premium()
    except Exception as exc:
        mostrar_error_google(exc, "el inicio de sesión")
    st.stop()

# --- control de sesión: duración máxima e inactividad ---
_ahora = time.time()
st.session_state.setdefault("login_timestamp", _ahora)
st.session_state.setdefault("ultima_actividad", _ahora)
_desde = _ahora - st.session_state.login_timestamp
_inactivo = _ahora - st.session_state.ultima_actividad
if _desde > c.sesion_max_horas * 3600 or _inactivo > c.inactividad_min * 60:
    _motivo = (f"duración máxima ({c.sesion_max_horas} horas)" if _desde > c.sesion_max_horas * 3600
               else f"inactividad ({c.inactividad_min} minutos)")
    from inventario.servicios import registrar_auditoria
    registrar_auditoria("LOGOUT_AUTOMATICO", f"Sesión cerrada por {_motivo}")
    _cerrar_sesion(_motivo)
    st.rerun()
st.session_state.ultima_actividad = _ahora

# --- permisos y página actual ---
try:
    permitidas = [r for r in PAGINAS if r in permisos.paginas_para(st.session_state.usuario, c)]
except Exception as exc:
    mostrar_error_google(exc, "los permisos de acceso")
    st.stop()

PAGINAS["Importar datos"] = ("Importar datos", pantalla_importar_unica)
PAGINAS["Reposición"] = ("Reposición de productos", pantalla_reposicion)
PAGINAS["Precios"] = ("Consulta de precios", pantalla_precios_actual)
PAGINAS["Sesión"] = ("Sesiones", pantalla_sesion_unica)
if "Sesión" in permitidas:
    PAGINAS["Pendientes"] = ("Pendientes por inventariar", pantalla_productos_pendientes)
    permitidas.append("Pendientes")
if "Importar datos" in permitidas:
    permitidas.append("Reposición")

# V2.2: consulta para los roles de inventario, actualización según permisos.
if permisos.tiene(st.session_state.usuario, "movimientos_ver"):
    PAGINAS["Vencimientos"] = ("Vencimientos", pantalla_vencimientos)
    permitidas.append("Vencimientos")

# El escáner usa el mismo permiso que el conteo.
if "Sesión" in permitidas:
    # El conteo anterior queda solo en Ajustes del administrador, para cerrar lo ya contado.
    if {"Importar datos", "Configuración"} & set(permitidas):
        PAGINAS["Escáner"] = ("Conteo anterior (lector)", pantalla_escaner)
        permitidas.append("Escáner")
    PAGINAS["Modificados"] = ("Modificados", pantalla_modificados)
    permitidas.append("Modificados")

if permisos.tiene(st.session_state.usuario, "contar"):
    PAGINAS["Codigos de barras"] = ("Códigos de barras", pantalla_codigos_barras)
    permitidas.append("Codigos de barras")

# El cotizador usa el mismo permiso que Precios.
if "Precios" in permitidas:
    PAGINAS["Caja"] = ("Cotizaciones", pantalla_caja)
    permitidas.append("Caja")
    PAGINAS["Etiquetas"] = ("Etiquetas", pantalla_etiquetas)
    permitidas.append("Etiquetas")

# Los costos solo los ve quien administra.
if {"Importar datos", "Configuración"} & set(permitidas):
    PAGINAS["Cambios"] = ("Cambios de precio", pantalla_cambios)
    permitidas.append("Cambios")
    PAGINAS["Cierre"] = ("Cierre de inventario", pantalla_cierre)
    permitidas.append("Cierre")

def pantalla_contar():
    """Único punto de conteo para todo el equipo."""
    if not sv.obtener_sesion_abierta() and not permisos.tiene(st.session_state.usuario, "sesiones"):
        titulo_simple("Contar")
        st.info("No hay una sesión abierta. Pide a un administrador o supervisor que abra una.")
        return
    pantalla_actualizar_codigo_barras()
    pantalla_inventario()


if "Inventario" in permitidas:
    PAGINAS["Inventario"] = ("Contar", pantalla_contar)

if "Inicio" in permitidas:
    PAGINAS["Inicio"] = ("Panel", pantalla_panel)

if st.session_state.pop("_pm_abrir_precios", False) and "Precios" in permitidas:
    st.session_state.pagina = "Precios"
    st.session_state.pop("precio_producto", None)
    st.session_state.precio_modo = "scanner"

if permitidas and st.session_state.pagina not in permitidas:
    st.session_state.pagina = permitidas[0]

st.markdown(CSS, unsafe_allow_html=True)
st.markdown(CSS_MOVIL_FINAL, unsafe_allow_html=True)

# --- menú lateral (en celular se abre con la flecha de arriba) ---
with st.sidebar:
    cabecera()
    datos_usuario()
    principales = []
    for grupo, rutas in GRUPOS.items():
        visibles = [r for r in rutas if r in permitidas]
        if visibles:
            st.markdown(f'<div class="grupo">{grupo}</div>', unsafe_allow_html=True)
            for ruta in visibles:
                boton(ruta, st, "menu")
            principales += visibles
    ajustes = [r for r in permitidas if r not in principales]
    if ajustes:
        with st.expander("Ajustes", expanded=st.session_state.pagina in ajustes):
            for ruta in ajustes:
                boton(ruta, st, "menu")
    st.divider()
    if st.button("Cerrar sesión", key="salir", icon=":material/logout:", use_container_width=True):
        _cerrar_sesion("cierre voluntario")
        st.rerun()

if not permitidas:
    st.warning("Tu usuario no tiene acceso a estas secciones. Pide el permiso al administrador.")
    st.stop()

cerrar_menu_en_celular()

# --- accesos fijos, solo en celular ---
movil = [r for r in ("Precios", "Inventario", "Vencimientos") if r in permitidas]
if movil:
    with st.container(key="premium_movil_nav"):
        columnas = st.columns(len(movil))
        for columna, ruta in zip(columnas, movil):
            columna.button({"Precios":"Precio","Inventario":"Contar","Vencimientos":"Vence"}[ruta],
                           key=f"movil_{ruta}", use_container_width=True,
                           type="primary" if st.session_state.pagina == ruta else "secondary",
                           on_click=ir, args=(ruta,))

# --- pantalla actual ---
try:
    PAGINAS[st.session_state.pagina][1]()
except Exception as exc:
    mostrar_error_google(exc, "la carga de la pantalla")

if _cargando is not None:
    _cargando.empty()
    st.session_state["_app_lista"] = True
