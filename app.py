"""Punto de entrada: precios, inventario y análisis.  Ejecutar con:  streamlit run app.py"""
import os
import time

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
from inventario.pantallas.precios import pantalla_precios
from inventario.pantallas.resultados import pantalla_analisis, pantalla_resultados
from inventario.pantallas.seguridad import pantalla_seguridad_y_respaldo
from inventario.ui.componentes import footer, header, ui_pwa_inyectar
from inventario.ui.estilos import inyectar_estilos
from inventario.utilidades import mostrar_error_google

# ruta interna -> (nombre visible, pantalla). El orden es el orden del menú.
PRINCIPALES = {
    "Precios": ("Precios", pantalla_precios),
    "Sesión": ("Contar", pantalla_sesion),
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
[data-testid="stMainBlockContainer"] { padding-top: 3.5rem; max-width: 1200px; }
[data-testid="stMain"] .stButton > button { min-height: 48px; border-radius: 10px; }
[data-testid="stMain"] input { font-size: 17px; }
</style>
"""


def ir(ruta):
    st.session_state.pagina = ruta
    st.session_state.gs_q = ""


def boton(ruta, donde, clave):
    donde.button(PAGINAS[ruta][0], key=f"{clave}_{ruta}", use_container_width=True,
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
    try:
        pantalla_login()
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

if permitidas and st.session_state.pagina not in permitidas:
    st.session_state.pagina = permitidas[0]

st.markdown(CSS, unsafe_allow_html=True)

# --- menú lateral ---
with st.sidebar:
    st.subheader(_est.nombre)
    for ruta in PRINCIPALES:
        if ruta in permitidas:
            boton(ruta, st, "menu")
    ajustes = [r for r in AJUSTES if r in permitidas]
    if ajustes:
        with st.expander("Ajustes", expanded=st.session_state.pagina in ajustes):
            for ruta in ajustes:
                boton(ruta, st, "menu")
    st.divider()
    if st.button("Cerrar sesión", use_container_width=True):
        _cerrar_sesion("cierre voluntario")
        st.rerun()

if not permitidas:
    st.warning("Tu usuario no tiene acceso a estas secciones. Pide el permiso al administrador.")
    st.stop()

# --- accesos rápidos para la caja ---
rapidos = [r for r in ("Precios", "Sesión") if r in permitidas]
if rapidos:
    with st.container():
        for columna, ruta in zip(st.columns(len(rapidos)), rapidos):
            boton(ruta, columna, "rapido")

# --- pantalla actual ---
try:
    PAGINAS[st.session_state.pagina][1]()
except Exception as exc:
    mostrar_error_google(exc, "la carga de la pantalla")
footer()
