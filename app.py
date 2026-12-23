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

from inventario.navegacion import _cerrar_sesion
from inventario.nucleo import errores, permisos
from inventario.pantallas.acceso import asistente_inicial, necesita_asistente, pantalla_login
from inventario.pantallas.admin import pantalla_admin
from inventario.pantallas.configuracion import pantalla_configuracion
from inventario.pantallas.conteo import pantalla_inventario, pantalla_sesion, pantalla_zonas
from inventario.pantallas.importar import pantalla_importar
from inventario.pantallas.inicio import pantalla_inicio
from inventario.pantallas.precios import pantalla_precios
from inventario.pantallas.unificado import pantalla_etiquetas, pantalla_cambios, pantalla_cierre, pantalla_recuperar
from inventario.pantallas.resultados import pantalla_analisis, pantalla_resultados
from inventario.pantallas.seguridad import pantalla_seguridad_y_respaldo
from inventario.ui.componentes import header, ui_pwa_inyectar
from inventario.ui.estilos import inyectar_estilos
from inventario.utilidades import mostrar_error_google

# ruta interna -> (nombre visible, pantalla). El orden es el orden del menú.
PRINCIPALES = {
    "Inicio": ("Panel", pantalla_inicio),
    "Precios": ("Precios y cotizaciones", pantalla_precios),
    "Sesión": ("Conteo por sesión", pantalla_sesion),
    "Inventario": ("Contar", pantalla_inventario),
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
.stApp .etiqueta .precio { color: #166534; font-variant-numeric: tabular-nums; }
.stApp .product-card { border-left: 5px solid #2e7d32 !important; background: #fff !important; }
.stApp .st-key-premium_movil_nav button { min-height: 52px !important; font-weight: 700 !important; }
.kpi, .kpi.alerta { border: 1px solid #e8e8e8; border-top: 4px solid #2e7d32; background: #fff; }
.kpi.alerta { border-top-color: #d32630; }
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
    ruta = os.path.join(BASE_DIR, _est.logo_ruta) if _est.logo_ruta else ""
    nombre = html.escape(str(_est.nombre))
    logo = ""
    if os.path.isfile(ruta):
        try:
            tipo = mimetypes.guess_type(ruta)[0] or "image/png"
            with open(ruta, "rb") as f:
                datos = base64.b64encode(f.read()).decode("ascii")
            logo = f'<img src="data:{tipo};base64,{datos}" alt="{nombre}">'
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
    for clave in ("nombre", "nombre_completo", "name", "usuario", "username", "email", "correo"):
        if datos.get(clave):
            return str(datos[clave])
    return "equipo"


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


GRUPOS = {
    "Tienda": ("Precios", "Etiquetas", "Cambios", "Modificados"),
    "Inventario": ("Inventario", "Sesión", "Zonas", "Cierre"),
    "Reportes": ("Inicio", "Resultados", "Análisis"),
}
ICONOS = {
    "Inicio": "dashboard", "Precios": "sell", "Caja": "request_quote", "Etiquetas": "label",
    "Cambios": "trending_up", "Escáner": "barcode_scanner", "Sesión": "add_box", "Inventario": "inventory_2",
    "Zonas": "grid_view", "Modificados": "edit_note", "Resultados": "fact_check", "Análisis": "bar_chart",
    "Importar datos": "upload_file", "Configuración": "settings", "Administración": "group",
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
    st.markdown(f'<div class="usuario">{avatar(usuario)}<strong>{html.escape(str(usuario))}</strong>'
                f'<span>{html.escape(detalle)}</span></div>', unsafe_allow_html=True)


def boton(ruta, donde, clave):
    donde.button(PAGINAS[ruta][0], key=f"{clave}_{ruta}", use_container_width=True,
                 icon=f":material/{ICONOS.get(ruta, 'chevron_right')}:",
                 type="primary" if st.session_state.pagina == ruta else "secondary",
                 on_click=ir, args=(ruta,))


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
    # Cada inicio de sesión empieza en Precios.
    st.session_state.pagina = "Precios"
    for _k in ("_inicio", "coti", "consulta", "elegido", "precio_contexto", "precio_cotizacion", "precio_consulta", "precio_seleccion", "inventario_sesion_activa", "producto_pendiente", "codigo_pendiente", "zona_activa"):
        st.session_state.pop(_k, None)
    # No dejar borradores del escáner al cerrar sesión; los conteos confirmados
    # permanecen intactos en su almacenamiento original.
    for _k in list(st.session_state.keys()):
        if isinstance(_k, str) and re.fullmatch(r"esc_[0-9a-f]{16}_(codigo|cantidad|vencidas|vence|limpiar|guardado)", _k):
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

# Una ruta de conteo y una de consulta; las rutas antiguas redirigen.
if "Precios" in permitidas:
    PAGINAS["Etiquetas"] = ("Etiquetas", lambda: pantalla_etiquetas(pdf_etiquetas))
    permitidas.append("Etiquetas")

if permisos.tiene(st.session_state.usuario,"importar") or permisos.tiene(st.session_state.usuario,"configurar"):
    PAGINAS["Cambios"] = ("Cambios de precio", pantalla_cambios)
    PAGINAS["Modificados"] = ("Modificados", lambda: pantalla_cambios(True))
    permitidas.extend(["Cambios","Modificados"])
if "Resultados" in permitidas:
    PAGINAS["Cierre"] = ("Cierre de inventario", pantalla_cierre)
    permitidas.append("Cierre")
if permisos.rol_de(st.session_state.usuario) == "ADMIN":
    PAGINAS["Recuperar"] = ("Recuperar datos anteriores", pantalla_recuperar)
    permitidas.append("Recuperar")

st.session_state.pagina = {"Caja":"Precios","Escáner":"Inventario"}.get(st.session_state.pagina,st.session_state.pagina)

if permitidas and st.session_state.pagina not in permitidas:
    st.session_state.pagina = permitidas[0]

st.markdown(CSS, unsafe_allow_html=True)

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

# --- accesos fijos, solo en celular ---
movil = [r for r in ("Precios", "Inventario") if r in permitidas]
if movil:
    with st.container(key="premium_movil_nav"):
        columnas = st.columns(len(movil))
        for columna, ruta in zip(columnas, movil):
            columna.button("Precio" if ruta=="Precios" else "Contar", key=f"movil_{ruta}", use_container_width=True,
                           icon=f":material/{ICONOS[ruta]}:", type="primary" if st.session_state.pagina==ruta else "secondary", on_click=ir,args=(ruta,))

# --- pantalla actual ---
try:
    PAGINAS[st.session_state.pagina][1]()
except Exception as exc:
    mostrar_error_google(exc, "la carga de la pantalla")
