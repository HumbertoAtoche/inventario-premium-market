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
from inventario.pantallas.resultados import pantalla_analisis, pantalla_resultados
from inventario.pantallas.seguridad import pantalla_seguridad_y_respaldo
from inventario.ui.componentes import header, ui_pwa_inyectar
from inventario.ui.estilos import inyectar_estilos
from inventario.utilidades import mostrar_error_google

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


PLANTILLA = [
    "NOMBRE PRODUCTO*", "PRECIO DE VENTA*", "CÓDIGO DE BARRAS(1)", "PRECIO DE COMPRA", "ALMACEN(2)",
    "CONTROL STOCK(3)", "CANTIDAD(4)", "SKU(5)", "UNIDAD MEDIDA(6)", "TIPO IMPUESTO(7)", "TIPO PRODUCTO(8)",
    "CATEGORIA(9)", "FECHA VENCIMIENTO(9)", "GANANCIA DESEADA(10)", "COD. DIGEMID(11)",
    "PRECIO EMPAQUE DIGEMID(12)", "UNIDAD MEDIDA-2(13)", "CANTIDAD-2(14)", "PRECIO DE VENTA-2(15)",
    "UNIDAD MEDIDA-3(16)", "CANTIDAD-3(17)", "PRECIO DE VENTA-3(18)", "SUBCATEGORÍA(19)", "CÓDIGO SUNAT(20)",
    "REFERENCIA(21)"]


def excel(hojas):
    salida = io.BytesIO()
    with pd.ExcelWriter(salida, engine="openpyxl") as libro:
        for nombre, tabla in hojas.items():
            tabla.to_excel(libro, sheet_name=nombre, index=False)
    return salida.getvalue()


# Integración sobre las tablas originales. Los archivos JSON antiguos son solo
# históricos; no se migran automáticamente ni se escriben desde estas pantallas.
from inventario import servicios as sv
from inventario.contexto import tabla
from inventario.pantallas import importar as pantalla_importar_mod
from inventario.nucleo import importadores as imp
from inventario.utilidades import limpiar_codigo, sonido_confirmacion

def limpio(texto):
    return "".join(x for x in unicodedata.normalize("NFD", str(texto).casefold()) if not unicodedata.combining(x))

def clave(p):
    return (str(p.get("Sucursal", "")).strip().casefold(),
            limpiar_codigo(p.get("CodigoBarras", "")) or limpiar_codigo(p.get("CodigoProducto", "")) or str(p.get("Producto", "")).strip())

def catalogo():
    return sv.cargar_inventario()

def sucursal_catalogo(prefijo):
    d = catalogo()
    if d.empty:
        st.info("No hay productos disponibles. La única carga está en Ajustes → Importar datos.")
        return d
    suc = sorted(d.Sucursal.unique().tolist())
    elegida = st.selectbox("Sucursal", suc, key=prefijo+"_suc") if len(suc)>1 else suc[0]
    if len(suc)==1:
        st.caption("Sucursal: "+elegida)
    return sv.inventario_de_sucursal(d, elegida).reset_index(drop=True)

def buscar(d, texto):
    if not texto.strip() or d.empty:
        return d.iloc[:0]
    q = limpio(texto).strip()
    exactos = d[d.CodigoBarras.map(limpio).eq(q) | d.CodigoProducto.map(limpio).eq(q)]
    if not exactos.empty:
        return exactos
    contenido = d[["Producto","CodigoBarras","CodigoProducto","Marca","Descripcion","Categoria"]].fillna("").astype(str).agg(" ".join, axis=1).map(limpio)
    return d[contenido.map(lambda x: all(t in x for t in q.split()))]

def lector(prefijo):
    with st.expander("Usar cámara"):
        if st.checkbox("Activar cámara", key=prefijo+"_cam"):
            try:
                from streamlit_qrcode_scanner import qrcode_scanner
                r = qrcode_scanner(key=prefijo+"_scanner")
                if r and r != st.session_state.get(prefijo+"_ultimo_scan"):
                    st.session_state[prefijo+"_ultimo_scan"] = r
                    st.session_state[prefijo+"_q"] = str(r)
            except Exception:
                st.warning("La cámara no está disponible; utiliza el lector físico o escribe el código.")
    return st.text_input("Buscar o escanear código", key=prefijo+"_q", placeholder="Nombre, SKU o código de barras")

def seleccionar(d, texto, prefijo):
    m = buscar(d, texto)
    if m.empty:
        if texto.strip():
            st.warning("No se encontró el producto en esta sucursal.")
        return None
    if len(m)>1:
        st.caption(f"{len(m)} coincidencias; selecciona el producto exacto.")
        m = m.head(100)
        i = st.selectbox("Producto", m.index.tolist(), format_func=lambda i: f"{m.loc[i,'Producto']} · {m.loc[i,'CodigoBarras'] or m.loc[i,'CodigoProducto']}", key=prefijo+"_sel")
        p = m.loc[i].to_dict()
    else:
        p = m.iloc[0].to_dict()
    if sum(clave(r)==clave(p) for r in d.to_dict("records")) != 1:
        st.error("Código duplicado en la sucursal. Corrige el catálogo en Ajustes.")
        return None
    return p

def pantalla_precios_unificada():
    titulo_simple("Precios y cotizaciones")
    d = sucursal_catalogo("pm_precio")
    if d.empty: return
    if st.button("Actualizar catálogo", key="pm_ref_precio"):
        sv.cargar_inventario.clear()
        st.rerun()
    p = seleccionar(d, lector("pm_precio"), "pm_precio")
    scope = (empresa_id(), str(st.session_state.usuario.get("Usuario")), str(d.iloc[0].Sucursal))
    carritos = st.session_state.setdefault("pm_carritos", {})
    carrito = carritos.setdefault(scope, {})
    actuales = {}
    for r in d.to_dict("records"):
        k = clave(r)
        actuales[k] = r if k not in actuales else None
    if p:
        st.markdown(f'<div class="etiqueta"><h2>{html.escape(p["Producto"])}</h2><div class="precio"><small>S/</small>{p["PrecioVenta"]:,.2f}</div>{html.escape(str(p["Unidad"] or ""))} · {html.escape(str(p["Descripcion"] or ""))}</div>', unsafe_allow_html=True)
        st.caption(f'Código: {p["CodigoBarras"] or p["CodigoProducto"]}')
        if st.button("Sumar a la cotización", key="pm_add_quote"):
            k = clave(p)
            carrito[k] = carrito.get(k, 0)+1
            token = hashlib.sha1(repr((scope,k)).encode()).hexdigest()[:16]
            st.session_state["pm_cant"+token] = carrito[k]
    if carrito:
        st.subheader("Cotización")
        filas = []
        for k, n in list(carrito.items()):
            r = actuales.get(k)
            token = hashlib.sha1(repr((scope,k)).encode()).hexdigest()[:16]
            if r is None:
                st.warning(f"El código {k[1]} ya no está disponible o es ambiguo.")
                if st.button("Quitar código "+k[1], key="pm_del"+token):
                    del carrito[k]; st.rerun()
                continue
            a,b = st.columns([3,1])
            n = a.number_input(r["Producto"], min_value=1, value=int(n), step=1, key="pm_cant"+token)
            carrito[k] = n
            if b.button("Quitar", key="pm_del"+token):
                del carrito[k]; st.session_state.pop("pm_cant"+token,None); st.rerun()
            filas.append({"Código":k[1],"Producto":r["Producto"],"Cantidad":n,"Precio unitario":float(r["PrecioVenta"]),"Total":round(n*r["PrecioVenta"],2),"Sucursal":r["Sucursal"]})
        df = pd.DataFrame(filas)
        if not df.empty:
            st.dataframe(df,hide_index=True,use_container_width=True)
            st.metric("Total",f"S/ {df.Total.sum():,.2f}")
            if len(filas)==len(carrito):
                st.download_button("Descargar cotización (Excel)",excel({"Cotización":df}),file_name="cotizacion.xlsx")
        if st.button("Nueva cotización",key="pm_nueva_coti"):
            carrito.clear()
            for k in list(st.session_state):
                if str(k).startswith("pm_cant"): st.session_state.pop(k,None)
            st.rerun()
        st.caption("Los importes se recalculan con el catálogo oficial; el Excel conserva los precios de la cotización emitida.")

def pantalla_etiquetas():
    titulo_simple("Etiquetas")
    d = sucursal_catalogo("pm_etq")
    if d.empty: return
    q = st.text_input("Buscar productos",key="pm_etq_busca")
    m = buscar(d,q) if q else d
    if m.empty: return
    registros = {}
    for r in m.to_dict("records"):
        k = clave(r)
        if k not in registros: registros[k]=r
    elegidos = st.multiselect("Productos para imprimir",list(registros),format_func=lambda k:f"{registros[k]['Producto']} · S/ {registros[k]['PrecioVenta']:,.2f}",key="pm_etq_sel")
    n = st.number_input("Copias por producto",min_value=1,max_value=100,value=1)
    barras = st.checkbox("Incluir código de barras",value=True)
    etiquetas=[]
    for i in elegidos:
        r = registros[i]
        cod = str(r["CodigoBarras"] or r["CodigoProducto"])
        if not cod or sum(clave(x)==clave(r) for x in d.to_dict("records"))!=1:
            st.error("Código inexistente o duplicado: "+str(r["Producto"])); return
        etiquetas.extend([(str(r["Producto"]),float(r["PrecioVenta"]),cod,barras)]*n)
    if etiquetas:
        r=etiquetas[0]
        st.markdown(vista_etiqueta(*r[:3]),unsafe_allow_html=True)
        st.download_button("Descargar etiquetas PDF (5 × 2 cm)",pdf_etiquetas(etiquetas),file_name="etiquetas.pdf",mime="application/pdf")

def refrescar_conteo():
    for fn in (sv.cargar_sesiones,sv.cargar_conteos,sv.cargar_conteos_zona,sv.cargar_zonas,sv.cargar_control_reconteos,sv.cargar_no_localizados):
        fn.clear()
    for k in ("sesiones","conteos","conteos_zona","zonas","reconteos","no_localizados"):
        t=tabla(k)
        if hasattr(t,"_invalidar"): t._invalidar()

def universo(s):
    return sv.inventario_de_sucursal(sv.universo_sesion(s["IdSesion"],s["Sucursal"]),s["Sucursal"]).reset_index(drop=True)

def previo_conteo(s,p,zona):
    return sv.ultimo_conteo_zona(s["IdSesion"],zona,p) if zona else sv.ultimo_conteo_producto(s["IdSesion"],p)

def version(r):
    return None if r is None else tuple(str(r.get(k,"")) for k in ("FechaHora","Usuario","StockFisico","Observacion","IdRegistro"))

def vencimiento(r):
    if not r: return (0.0, "")
    m=re.search(r"\[PM_VENC:([0-9.]+)\|([0-9-]*)\]",str(r.get("Observacion","")))
    return (float(m[1]),m[2]) if m else (None,"")

def guardar_oficial(s,p,zona,esperado,accion,cantidad,vencidas,fecha,motivo,metodo):
    u=st.session_state.usuario
    if not permisos.tiene(u,"contar"): raise ValueError("Sin permiso para contar.")
    if not math.isfinite(cantidad) or not math.isfinite(vencidas) or not 0<=vencidas<=cantidad:
        raise ValueError("Cantidades inválidas: vencidos no puede superar el total.")
    with backend()._cerrojo:
        refrescar_conteo()
        actual=sv.obtener_sesion_abierta()
        if not actual or actual["IdSesion"]!=s["IdSesion"]: raise ValueError("La sesión ya no está activa; vuelve a seleccionarla.")
        d=universo(actual); matches=[r for r in d.to_dict("records") if clave(r)==clave(p)]
        if len(matches)!=1: raise ValueError("Producto fuera del universo o duplicado.")
        p=matches[0]
        if zona!=st.session_state.get("zona_activa","") or (zona and not sv.zona_usuario(actual,u)):
            raise ValueError("Zona no asignada o finalizada.")
        anterior=previo_conteo(actual,p,zona)
        if version(anterior)!=esperado: raise ValueError("Otro conteo cambió la cantidad. Vuelve a consultar antes de guardar.")
        if anterior and accion not in ("Sumar","Reemplazar"): raise ValueError("Selecciona sumar o reemplazar.")
        if anterior and not motivo.strip(): raise ValueError("Indica el motivo de la corrección.")
        if anterior and accion=="Sumar":
            if sv.solicitud_pendiente(actual["IdSesion"],p): raise ValueError("Hay un reconteo pendiente: verifica el total y usa Reemplazar.")
            v,f=vencimiento(anterior)
            if v is None: raise ValueError("El conteo anterior no clasifica vencidos. Verifica el total y usa Reemplazar.")
            cantidad+=float(anterior["StockFisico"]); vencidas+=v
            fecha=min([x for x in (fecha,f) if x],default="")
        obs=f"[PM_VENC:{vencidas:g}|{fecha}] "+(f"{accion}: " if anterior else "")+motivo.strip()
        if zona:
            sv.guardar_conteo_zona(actual,u,p,cantidad,metodo,obs,anterior is not None)
        else:
            sv.guardar_conteo(actual,u,p,cantidad,metodo,obs,anterior is not None)
        sv.cargar_resumenes.clear()
    return cantidad

def limpiar_conteo():
    for k in ("producto_pendiente","codigo_pendiente","reconteo_activo","pm_cont_q","pm_cont_ultimo_scan","pm_cont_cam","pm_form_context","pm_version_ctx","pm_version","pm_cantidad","pm_vencidas","pm_fecha","pm_motivo","pm_accion","pm_confirm","pm_metodo","pm_nl"):
        st.session_state.pop(k,None)

def pantalla_conteo_unificado():
    titulo_simple("Conteo con lector / manual")
    s=sv.obtener_sesion_abierta()
    if not s:
        st.info("Abre una sesión oficial antes de contar.")
        if permisos.tiene(st.session_state.usuario,"sesiones"):
            st.button("Ir a Sesión",on_click=ir,args=("Sesión",))
        return
    u=st.session_state.usuario
    if st.session_state.get("pm_zona_sesion") != s["IdSesion"]:
        st.session_state["zona_activa"] = ""
        st.session_state["pm_zona_sesion"] = s["IdSesion"]
    zona=st.session_state.get("zona_activa","")
    d=universo(s)
    m=sv.metricas_cobertura(s["IdSesion"],s["Sucursal"])
    st.caption(f'{s["NombreSesion"]} · {s["Sucursal"]} · {zona or "General"} · {m["contados"]}/{m["total"]} productos')
    st.caption("Se usa la fotografía del catálogo al abrir esta sesión; las cargas posteriores aplican a nuevas sesiones.")
    st.progress(min(1,m["cobertura"]/100))
    st.button("Gestionar zonas",on_click=ir,args=("Zonas",))
    if zona and not sv.zona_usuario(s,u):
        st.error("Zona finalizada o no asignada. Selecciona una zona válida."); return
    if st.session_state.pop("pm_guardado",False): st.success("Conteo guardado en la sesión oficial.")
    pendiente=st.session_state.get("producto_pendiente")
    if pendiente:
        candidatos=[r for r in d.to_dict("records") if clave(r)==clave(pendiente)]
        p=candidatos[0] if len(candidatos)==1 else None
        if not p:
            st.warning("El producto solicitado no pertenece al universo de la sesión.")
            st.button("Volver",on_click=limpiar_conteo); return
    else:
        p=seleccionar(d,lector("pm_cont"),"pm_cont")
    ciego=sv.conteo_ciego_usuario(u)
    if p:
        previo=previo_conteo(s,p,zona)
        ctx=(s["IdSesion"],zona,clave(p))
        if st.session_state.get("pm_form_context")!=ctx:
            for k in ("pm_cantidad","pm_vencidas","pm_fecha","pm_motivo","pm_accion","pm_confirm","pm_metodo","pm_nl"): st.session_state.pop(k,None)
            st.session_state.pm_form_context=ctx
        st.subheader(p["Producto"])
        st.caption(f'{p["CodigoBarras"] or p["CodigoProducto"]} · {p["Unidad"]}')
        if not ciego: st.caption(f'Stock de referencia: {p["StockSistema"]:g}')
        solicitada=sv.solicitud_pendiente(s["IdSesion"],p)
        if previo:
            st.warning("Producto ya contado. El historial se conservará.")
            if not ciego: st.write(f'Último conteo: {float(previo["StockFisico"]):g}')
            puede_sumar=not solicitada and vencimiento(previo)[0] is not None and not ciego
            opciones=["Sumar","Reemplazar"] if puede_sumar else ["Reemplazar"]
            if not puede_sumar: st.caption("Se requiere verificar el total (reconteo pendiente, conteo ciego o vencidos no clasificados).")
            accion=st.radio("¿Cómo registrar?",opciones,key="pm_accion",index=len(opciones)-1,horizontal=True)
        else: accion="Nuevo"
        # El token de versión se conserva desde la apertura del formulario.
        if st.session_state.get("pm_version_ctx")!=ctx:
            st.session_state.pm_version_ctx=ctx
            st.session_state.pm_version=version(previo)
        with st.form("pm_conteo_form"):
            cantidad=st.number_input("Cantidad física (incluye vencidos)",min_value=0.0,step=1.0,value=0.0,key="pm_cantidad")
            vencidas=st.number_input("Unidades vencidas incluidas",min_value=0.0,step=1.0,value=0.0,key="pm_vencidas")
            fecha=st.date_input("Próximo vencimiento (opcional)",value=None,key="pm_fecha")
            metodo=st.selectbox("Método",["Escáner","Búsqueda manual","Código manual"],key="pm_metodo")
            motivo=st.text_input("Motivo de corrección" if previo else "Observación (opcional)",key="pm_motivo")
            confirmado=st.checkbox("Confirmo que verifiqué físicamente la cantidad (incluido cero)",key="pm_confirm")
            guardar=st.form_submit_button("Guardar conteo",type="primary")
        if guardar:
            try:
                if not confirmado: raise ValueError("Confirma la verificación física.")
                if fecha and fecha<hoy(): raise ValueError("La fecha de próximo vencimiento no puede ser anterior a hoy.")
                guardar_oficial(s,p,zona,st.session_state.pm_version,accion,cantidad,vencidas,fecha.isoformat() if fecha else "",motivo,metodo)
                st.session_state.pm_guardado=True
                st.session_state.pop("pm_version_ctx",None)
                limpiar_conteo(); st.rerun()
            except ValueError as ex: st.error(str(ex))
        if st.button("Cancelar / volver a buscar",key="pm_cancelar",on_click=limpiar_conteo):
            st.session_state.pop("pm_version_ctx",None); st.rerun()
        if not previo and not zona:
            with st.expander("Producto no localizado"):
                motivo_nl=st.text_input("Dónde se buscó / motivo",key="pm_nl")
                if st.button("Registrar no localizado",key="pm_nl_go"):
                    with backend()._cerrojo:
                        refrescar_conteo()
                        a=sv.obtener_sesion_abierta()
                        if not a or a["IdSesion"]!=s["IdSesion"] or previo_conteo(a,p,""):
                            st.error("La sesión o el conteo cambió."); return
                        try:
                            sv.registrar_no_localizado(a,p,motivo_nl)
                        except ValueError as exc:
                            st.error(str(exc)); return
                    limpiar_conteo(); st.rerun()
    if not ciego:
        con=sv.cargar_conteos()
        ult=sv.conteos_vigentes(con[con.IdSesion.astype(str)==str(s["IdSesion"])])
        if not ult.empty:
            st.subheader("Últimos 5 productos contados")
            st.dataframe(ult.tail(5)[["Producto","StockFisico","Usuario","FechaHora"]].iloc[::-1],hide_index=True,use_container_width=True)

def detalle_cierre(s):
    d=sv.cargar_conteos()
    d=sv.conteos_vigentes(d[d.IdSesion.astype(str)==str(s["IdSesion"])])
    u={clave(r):r for r in universo(s).to_dict("records")}
    z=sv.cargar_conteos_zona()
    z=z[z.IdSesion.astype(str)==str(s["IdSesion"])]
    filas=[]
    for r in d.to_dict("records"):
        p=u.get(clave(r),{})
        v,f=vencimiento(r)
        if r["MetodoConteo"]=="Por zonas":
            ult={}
            for zz in z.to_dict("records"):
                if clave(zz)==clave(r): ult[zz["Zona"]]=vencimiento(zz)
            vs=list(ult.values())
            v=sum(x[0] for x in vs) if vs and all(x[0] is not None for x in vs) else None
            f=min([x[1] for x in vs if x[1]],default="")
        filas.append({"Código":clave(r)[1],"Producto":r["Producto"],"Stock sistema":r["StockSistema"],"Físico":r["StockFisico"],"Vencidos":v,"No vencidos":r["StockFisico"]-v if v is not None else None,"Próximo vencimiento":f,"Faltante":max(-r["Diferencia"],0),"Sobrante":max(r["Diferencia"],0),"Costo unitario":r["CostoUnitario"],"Precio venta":p.get("PrecioVenta"),"SKU":r["CodigoProducto"],"Barras":r["CodigoBarras"],"Sucursal":r["Sucursal"],"Categoría":r["Categoria"],"Unidad":p.get("Unidad","")})
    return pd.DataFrame(filas)

def pantalla_cierre():
    titulo_simple("Cierre de inventario")
    sesiones=sv.cargar_sesiones()
    if sesiones.empty: st.info("No existen sesiones oficiales."); return
    opciones={f'{r.NombreSesion} · {r.IdSesion}':r.IdSesion for r in sesiones.itertuples()}
    seleccion=st.selectbox("Sesión",list(opciones),index=len(opciones)-1,key="pm_cierre_sesion")
    ident=opciones[seleccion]
    s=sesiones[sesiones.IdSesion==ident].iloc[-1].to_dict()
    resumen=sv.calcular_resumen(ident)
    a,b,c=st.columns(3)
    a.metric("Contados",resumen["ProductosContados"]); b.metric("Pendientes",resumen["ProductosPendientes"]); c.metric("Cobertura",f'{resumen["CoberturaInventario"]:.1f}%')
    st.caption("Solo los productos verificados generan diferencias. Los pendientes no son faltantes.")
    df=detalle_cierre(s)
    if not df.empty:
        base=st.radio("Valorizar a",["Costo unitario","Precio venta"],horizontal=True)
        df["Monto faltante"]=df.Faltante*df[base]
        df["Monto sobrante"]=df.Sobrante*df[base]
        df["Valor vencido"]=df.Vencidos*df[base]
        a,b,c=st.columns(3)
        a.metric("Faltantes",f'S/ {df["Monto faltante"].sum():,.2f}')
        b.metric("Sobrantes",f'S/ {df["Monto sobrante"].sum():,.2f}')
        c.metric("Vencidos clasificados",f'S/ {df["Valor vencido"].sum():,.2f}')
        if df.Vencidos.isna().any(): st.warning("Algunos conteos históricos no clasifican vencidos; se muestran sin dato, no como cero.")
        st.dataframe(df,hide_index=True,use_container_width=True)
        hojas={"Detalle":df,"Resumen":pd.DataFrame([resumen])}
        with st.expander("Simulación de desfase y reparto"):
            compensar=st.checkbox("Compensar faltantes con sobrantes",key="pm_compensar")
            desfase=max(0,float(df["Monto faltante"].sum())-(float(df["Monto sobrante"].sum()) if compensar else 0))
            st.metric("Desfase simulado",f"S/ {desfase:,.2f}")
            st.caption("Simulación referencial: no genera descuentos de nómina ni movimientos de stock.")
            nombres=st.text_area("Trabajadores (uno por línea)",key="pm_reparto")
            trabajadores=[n.strip() for n in nombres.splitlines() if n.strip()]
            if trabajadores:
                centimos=round(desfase*100)
                entero,resto=divmod(centimos,len(trabajadores))
                reparto=pd.DataFrame({"Trabajador":trabajadores,"Importe simulado":[(entero+(i<resto))/100 for i in range(len(trabajadores))]})
                st.dataframe(reparto,hide_index=True,use_container_width=True)
                hojas["Simulación"]=reparto
        st.download_button("Descargar reporte de cierre",excel_reporte(hojas,"Cierre oficial de inventario"),file_name="cierre.xlsx")
        st.caption("La plantilla externa se prepara solo con productos verificados y clasificados. Revisa impuestos y campos que tu sistema de ventas exige antes de importar.")
        filas=[]
        for r in df.dropna(subset=["No vencidos","Precio venta"]).to_dict("records"):
            f=dict.fromkeys(PLANTILLA,"")
            f.update({"NOMBRE PRODUCTO*":r["Producto"],"PRECIO DE VENTA*":r["Precio venta"],"CÓDIGO DE BARRAS(1)":r["Barras"],"PRECIO DE COMPRA":r["Costo unitario"],"ALMACEN(2)":r["Sucursal"],"CANTIDAD(4)":r["No vencidos"],"SKU(5)":r["SKU"],"UNIDAD MEDIDA(6)":r["Unidad"],"CATEGORIA(9)":r["Categoría"],"FECHA VENCIMIENTO(9)":r["Próximo vencimiento"].replace("-","/")})
            filas.append(f)
        if filas:
            st.download_button("Descargar plantilla externa (Excel)",excel({"Campos":pd.DataFrame(filas,columns=PLANTILLA)}),file_name="importar_productos.xlsx")
    if s["Estado"]=="ABIERTA":
        st.button("Ir a Sesión para confirmar cierre",on_click=ir,args=("Sesión",))

def pantalla_panel():
    if sv.conteo_ciego_usuario(st.session_state.usuario):
        titulo_simple("Panel de inventario")
        s=sv.obtener_sesion_abierta()
        if s:
            m=sv.metricas_cobertura(s["IdSesion"],s["Sucursal"])
            st.metric("Productos verificados",m["contados"])
            st.metric("Pendientes",m["pendientes"])
            st.progress(min(1,m["cobertura"]/100))
        else: st.info("No hay sesión activa.")
        return
    pantalla_inicio()
    s=sv.obtener_sesion_abierta()
    if s and permisos.tiene(st.session_state.usuario,"resultados"):
        d=detalle_cierre(s)
        if not d.empty:
            fechas=pd.to_datetime(d["Próximo vencimiento"],errors="coerce")
            limite=pd.Timestamp(hoy()+datetime.timedelta(days=30))
            proximos=d[fechas.notna() & fechas.le(limite)]
            a,b=st.columns(2)
            a.metric("Productos por vencer (30 días)",len(proximos))
            b.metric("Unidades vencidas clasificadas",f'{d.Vencidos.sum():g}')
            if not proximos.empty:
                with st.expander("Vencimientos registrados en esta sesión"):
                    st.dataframe(proximos[["Producto","Próximo vencimiento","Vencidos"]],hide_index=True,use_container_width=True)

def ruta_lista():
    return os.path.join(BASE_DIR,"lista_"+hashlib.sha1(str(empresa_id()).encode()).hexdigest()[:16]+".json")

def pantalla_historial():
    titulo_simple("Historial anterior")
    if permisos.rol_de(st.session_state.usuario)!="ADMIN":
        st.warning("Solo administradores pueden descargar históricos locales."); return
    st.caption("Archivos antiguos de cotizaciones, cambios, modificados y lector. Solo lectura; no se suman a las sesiones sin conciliación.")
    ruta=ruta_lista()
    if not os.path.isfile(ruta): st.info("No hay catálogo histórico local en este servidor."); return
    with open(ruta,"rb") as f: contenido=f.read()
    st.download_button("Descargar catálogo e historial anterior",contenido,file_name=os.path.basename(ruta),mime="application/json")
    datos=json.loads(contenido)
    for n in datos.get("conteos",[]):
        if not re.fullmatch(r"escaner_[a-f0-9]{16}\.json",str(n)): continue
        import glob
        for r in sorted(glob.glob(os.path.join(BASE_DIR,n)) + glob.glob(os.path.join(BASE_DIR,n+".*.bak"))):
            if os.path.isfile(r):
                with open(r,"rb") as f: st.download_button("Descargar "+os.path.basename(r),f.read(),file_name=os.path.basename(r),key="pm_hist_"+os.path.basename(r))

# Se conserva el importador nativo y se impide el reemplazo total para mantener
# el catálogo y el alcance por sucursal. Una actualización registra cambios de precio.
_original_escribir = getattr(imp.escribir_productos,"_pm_original",imp.escribir_productos)
def escribir_catalogo_oficial(datos,df,modo="agregar_nuevos"):
    u=st.session_state.usuario
    if not permisos.tiene(u,"importar"): raise ValueError("Sin permiso para importar.")
    if modo=="reemplazar": raise ValueError("Usa Actualizar para conservar los productos e históricos.")
    if len(permisos.filtrar_sucursales(df,u))!=len(df): raise ValueError("El archivo contiene sucursales no autorizadas.")
    with backend()._cerrojo:
        sv.cargar_inventario.clear()
        antes={clave(r):r for r in catalogo().to_dict("records")}
        df=df.copy()
        # Las columnas opcionales no mapeadas no deben borrar información existente.
        for i,r in df.iterrows():
            previo=antes.get(clave(r))
            if previo:
                for campo in ("CodigoProducto","CodigoBarras","Descripcion","Categoria","Marca","Unidad","Estado","StockMinimo"):
                    if st.session_state.get("imp_p_map_"+campo)=="(no usar)":
                        df.at[i,campo]=previo[campo]
        res=_original_escribir(datos,df,modo)
        sv.cargar_inventario.clear()
        despues={clave(r):r for r in catalogo().to_dict("records")}
        cambios=[]
        for k,r in despues.items():
            if k in antes and antes[k]["PrecioVenta"]!=r["PrecioVenta"]:
                cambios.append([ahora().strftime("%Y-%m-%d %H:%M:%S"),u["Usuario"],u["NombreCompleto"],"CAMBIO_PRECIO_OFICIAL",json.dumps({"Sucursal":r["Sucursal"],"Código":k[1],"Producto":r["Producto"],"Antes":float(antes[k]["PrecioVenta"]),"Después":float(r["PrecioVenta"])},ensure_ascii=False),""])
        if cambios:
            try:
                tabla("auditoria").append_rows(cambios,value_input_option="RAW")
                sv.cargar_auditoria.clear()
            except Exception:
                st.warning("Catálogo actualizado; no se pudo guardar la bitácora de cambios de precio.")
        return res
escribir_catalogo_oficial._pm_original=_original_escribir
imp.escribir_productos=escribir_catalogo_oficial
for alias in ("precio compra","precio de compra"):
    if alias not in imp.CAMPOS_PRODUCTO["CostoUnitario"]: imp.CAMPOS_PRODUCTO["CostoUnitario"].append(alias)

# Reutiliza la validación nativa, pero exige los tres datos económicos para
# evitar que una lista parcial ponga existencias o precios en cero.
_original_convertir = getattr(imp.convertir_productos, "_pm_original", imp.convertir_productos)
def convertir_catalogo(df,mapeo,sucursal_defecto="Principal",offset=2):
    requeridos = ("StockSistema","CostoUnitario","PrecioVenta")
    faltan = [c for c in requeridos if not mapeo.get(c)]
    if faltan:
        from inventario.nucleo.esquemas import HEADERS_INVENTARIO
        return pd.DataFrame(columns=HEADERS_INVENTARIO), [{"fila":0,"problema":"Mapea stock, costo y precio de venta: "+", ".join(faltan)}], []
    completos = pd.Series(True,index=df.index)
    for c in requeridos:
        completos &= df[mapeo[c]].fillna("").astype(str).str.strip().ne("")
    if not completos.all():
        from inventario.nucleo.esquemas import HEADERS_INVENTARIO
        return pd.DataFrame(columns=HEADERS_INVENTARIO), [{"fila":int(i)+offset,"problema":"Stock, costo y precio requieren valor explícito (0 si corresponde)."} for i in df.index[~completos]], []
    return _original_convertir(df,mapeo,sucursal_defecto,offset)
convertir_catalogo._pm_original = _original_convertir
imp.convertir_productos = convertir_catalogo

def pantalla_importar_unificada():
    titulo_simple("Importar datos")
    st.caption("Única entrada del catálogo: precios, cotizaciones, etiquetas y nuevas sesiones se alimentan aquí. Incluye stock, costo y precio en cada actualización.")
    a,b=st.tabs(["Productos","Ventas"])
    with a: pantalla_importar_mod.bloque_importar_productos(permitir_reemplazar=False)
    with b: pantalla_importar_mod.bloque_importar_ventas()

def pantalla_cambios():
    titulo_simple("Cambios de precio")
    d=sv.cargar_auditoria()
    filas=[]
    for r in d[d.Accion=="CAMBIO_PRECIO_OFICIAL"].to_dict("records"):
        try: filas.append({"Fecha":r["FechaHora"],"Usuario":r["Usuario"],**json.loads(r["Detalle"])})
        except (ValueError,TypeError): pass
    if filas:
        df=permisos.filtrar_sucursales(pd.DataFrame(filas),st.session_state.usuario)
        st.dataframe(df,hide_index=True,use_container_width=True)
        st.download_button("Descargar cambios",excel({"Cambios":df}),file_name="cambios.xlsx")
    else: st.info("Los cambios de precio nuevos aparecerán aquí.")

# Corrección puntual de la pestaña original: Streamlit rechaza opciones
# predeterminadas que no existen en una sesión concreta.
from inventario.pantallas import resultados as resultados_mod
from inventario.ui.componentes import kpi
from inventario.utilidades import exportar_excel

def _tab_pendientes_compatible():
    sesiones = sv.cargar_sesiones()
    if sesiones.empty:
        st.info("Todavía no existen sesiones.")
        return
    ids = sesiones["IdSesion"].astype(str).iloc[::-1].tolist()
    seleccion = st.selectbox("Sesión a revisar (abierta o histórica)", ids, key="pend_sesion")
    ses = sesiones[sesiones["IdSesion"].astype(str) == seleccion].iloc[0]
    d = sv.estado_cobertura(seleccion, ses["Sucursal"])
    m = sv.metricas_cobertura(seleccion, ses["Sucursal"])
    st.progress(m["cobertura"]/100 if m["total"] else 0, text=f"Cobertura: {m['cobertura']:.1f}%")
    c1,c2,c3,c4 = st.columns(4)
    with c1: kpi("Esperados", str(m["total"]))
    with c2: kpi("Verificados", str(m["contados"]))
    with c3: kpi("Pendientes", str(m["pendientes"]))
    with c4: kpi("Exactitud", f"{m['exactitud']:.1f}%")
    if not d.empty:
        st.caption(f"Ceros verificados: {m['ceros']} · No localizados: {m['no_localizados']} (continúan pendientes)")
        filtro_estado = st.multiselect("Estados", sorted(d["EstadoVerificacion"].unique()), default=[x for x in ("PENDIENTE", "NO LOCALIZADO") if x in set(d["EstadoVerificacion"])])
        texto = st.text_input("Buscar nombre, código, marca o categoría", key="buscar_pendientes")
        cats = sorted([str(x) for x in d["Categoria"].dropna().unique() if str(x).strip()])
        categorias = st.multiselect("Categorías", cats, key="cats_pendientes")
        solo_cero = st.checkbox("Solo productos con stock sistema cero", value=False)
        vista = d[d["EstadoVerificacion"].isin(filtro_estado)] if filtro_estado else d.iloc[0:0]
        if categorias: vista = vista[vista["Categoria"].isin(categorias)]
        if solo_cero: vista = vista[vista["StockSistema"] == 0]
        if texto.strip():
            mask = pd.Series(False, index=vista.index)
            for col in ["Producto", "CodigoProducto", "CodigoBarras", "Marca", "Categoria"]:
                mask |= vista[col].astype(str).str.contains(re.escape(texto.strip()), case=False, na=False)
            vista = vista[mask]
        columnas = ["Producto", "CodigoProducto", "CodigoBarras", "Categoria", "Marca", "Sucursal", "StockSistema", "EstadoVerificacion"]
        st.caption(f"Mostrando {len(vista):,} productos · No se ocultan los de stock cero")
        st.dataframe(vista[columnas], use_container_width=True, hide_index=True)
        st.download_button("📊 Descargar lista filtrada (Excel)", data=exportar_excel({"Cobertura":vista[columnas]}), file_name=f"cobertura_{seleccion}.xlsx", mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", use_container_width=True)
        pendientes = d[d["EstadoVerificacion"].isin(["PENDIENTE", "NO LOCALIZADO"])]
        st.download_button("📊 Descargar TODOS los pendientes (Excel)", data=exportar_excel({"Pendientes":pendientes[columnas]}), file_name=f"pendientes_completos_{seleccion}.xlsx", mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", use_container_width=True)
    if sv.cargar_universo()["IdSesion"].astype(str).eq(seleccion).sum() == 0:
        st.warning("Sesión anterior a esta actualización: cobertura estimada con el catálogo actual; no existe fotografía histórica.")


resultados_mod._tab_pendientes = _tab_pendientes_compatible

# El servicio original registra conteos con USER_ENTERED. En Sheets eso puede
# convertir códigos con ceros iniciales; RAW conserva exactamente el código.
_hoja_original = getattr(sv.obtener_hoja, "_pm_original", sv.obtener_hoja)
class _ConteoRaw:
    def __init__(self, hoja): self.hoja = hoja
    def __getattr__(self, nombre): return getattr(self.hoja, nombre)
    def append_row(self, fila, value_input_option=None, **kwargs):
        return self.hoja.append_row(fila, value_input_option="RAW", **kwargs)

def _hoja_conteo_raw(k):
    h = _hoja_original(k)
    return _ConteoRaw(h) if k == "conteos" else h
_hoja_conteo_raw._pm_original = _hoja_original
sv.obtener_hoja = _hoja_conteo_raw

from inventario.pantallas import conteo as conteo_mod
_crear_original=getattr(conteo_mod.crear_sesion,"_pm_original",conteo_mod.crear_sesion)
def crear_sesion_autorizada(nombre,sucursal,usuario,observacion=""):
    suc=permisos.sucursales_usuario(usuario)
    if not permisos.tiene(usuario,"sesiones") or (suc is not None and sucursal.strip().casefold() not in {x.casefold() for x in suc}):
        raise ValueError("Sucursal no autorizada.")
    if sv.inventario_de_sucursal(sv.cargar_inventario(),sucursal).empty:
        raise ValueError("La sucursal no tiene productos en el catálogo oficial.")
    return _crear_original(nombre,sucursal,usuario,observacion)
crear_sesion_autorizada._pm_original=_crear_original
conteo_mod.crear_sesion=crear_sesion_autorizada

def sesion_original():
    with backend()._cerrojo:
        pantalla_sesion()

def zonas_original():
    with backend()._cerrojo:
        s = sv.obtener_sesion_abierta()
        if s and st.session_state.get("pm_zona_sesion") != s["IdSesion"]:
            st.session_state["zona_activa"] = ""
            st.session_state["pm_zona_sesion"] = s["IdSesion"]
        pantalla_zonas()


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
    "Tienda": ("Precios", "Etiquetas", "Cambios"),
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
    for _k in ("_inicio", "coti", "consulta", "elegido", "zona_activa", "producto_pendiente", "codigo_pendiente", "reconteo_activo") + tuple(k for k in st.session_state if str(k).startswith("pm_")):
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

if not st.session_state.get("pm_inicio_preparado"):
    st.session_state.pm_inicio_preparado = True
    if permisos.tiene(st.session_state.usuario, "precios"):
        st.session_state.pagina = "Precios"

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

# Las rutas originales mantienen sus permisos y apuntan a la fuente oficial.
PAGINAS["Inicio"] = ("Panel", pantalla_panel)
PAGINAS["Precios"] = ("Precios y cotizaciones", pantalla_precios_unificada)
PAGINAS["Inventario"] = ("Contar (lector / manual)", pantalla_conteo_unificado)
PAGINAS["Sesión"] = ("Sesiones de inventario", sesion_original)
PAGINAS["Zonas"] = ("Zonas", zonas_original)
PAGINAS["Importar datos"] = ("Importar datos", pantalla_importar_unificada)
if "Precios" in permitidas:
    PAGINAS["Etiquetas"] = ("Etiquetas", pantalla_etiquetas)
    permitidas.append("Etiquetas")
if "Importar datos" in permitidas:
    PAGINAS["Cambios"] = ("Cambios de precio", pantalla_cambios)
    permitidas.append("Cambios")
if "Sesión" in permitidas and "Resultados" in permitidas:
    PAGINAS["Cierre"] = ("Cierre de inventario", pantalla_cierre)
    permitidas.append("Cierre")
if permisos.rol_de(st.session_state.usuario) == "ADMIN":
    PAGINAS["Historial"] = ("Historial anterior", pantalla_historial)
    permitidas.append("Historial")
if st.session_state.pagina in ("Caja","Escáner","Modificados"):
    st.session_state.pagina = {"Caja":"Precios","Escáner":"Inventario","Modificados":"Historial"}[st.session_state.pagina]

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
            boton(ruta, columna, "movil")

# --- pantalla actual ---
try:
    PAGINAS[st.session_state.pagina][1]()
except Exception as exc:
    mostrar_error_google(exc, "la carga de la pantalla")
