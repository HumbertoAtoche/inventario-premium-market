"""Punto de entrada: precios, inventario y análisis.  Ejecutar con:  streamlit run app.py"""
import hashlib
import json
import os
import time

import pandas as pd
import streamlit as st

from inventario.contexto import _estatica, BASE_DIR, backend, cfg, empresa_id, refrescar_conexion

# La configuración de página debe ser lo primero; usa solo la configuración estática.
_est = _estatica(empresa_id())
_icono = next((os.path.join(BASE_DIR, r) for r in (_est.favicon_ruta, _est.logo_ruta)
               if r and os.path.isfile(os.path.join(BASE_DIR, r))), "📦")
try:
    st.set_page_config(page_title=f"{_est.app_titulo} | {_est.nombre}", page_icon=_icono,
                       layout="wide", initial_sidebar_state="collapsed")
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
from inventario.ui.componentes import header, ui_pwa_inyectar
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
[data-testid="stMainBlockContainer"] { padding-top: 3.5rem; max-width: 1040px; }
[data-testid="stMain"] .stButton > button { min-height: 48px; border-radius: 10px; }
[data-testid="stMain"] input { font-size: 20px; min-height: 52px; }
[data-testid="stMain"] [data-testid="stPopover"] button { min-height: 48px; border-radius: 10px; }
</style>
"""


def pantalla_escaner():
    """Conteo con lector. Se guarda en un archivo aparte; no toca el inventario de la app."""
    clave = hashlib.sha1(f"{empresa_id()}|{st.session_state.usuario}".encode()).hexdigest()[:16]
    ruta = os.path.join(BASE_DIR, f"escaner_{clave}.json")
    datos = {"nombres": {}, "hist": []}
    if os.path.isfile(ruta):
        with open(ruta, encoding="utf-8") as f:
            datos = json.load(f)

    def guardar():
        with open(ruta + ".tmp", "w", encoding="utf-8") as f:
            json.dump(datos, f, ensure_ascii=False)
        os.replace(ruta + ".tmp", ruta)

    with st.expander("Lista de productos (Excel o CSV)", expanded=not datos["nombres"]):
        archivo = st.file_uploader("Archivo con códigos y nombres", type=["xlsx", "csv"])
        if archivo:
            leer = pd.read_csv if archivo.name.lower().endswith(".csv") else pd.read_excel
            tabla = leer(archivo, dtype=str).fillna("")
            col_codigo = st.selectbox("Columna del código", tabla.columns)
            col_nombre = st.selectbox("Columna del nombre", tabla.columns, index=min(1, len(tabla.columns) - 1))
            if st.button("Usar esta lista"):
                datos["nombres"] = {str(a).strip(): str(b) for a, b in zip(tabla[col_codigo], tabla[col_nombre])}
                guardar()
                st.rerun()

    with st.form("escaneo", clear_on_submit=True):
        codigo = st.text_input("Código (escanea aquí)").strip()
        cantidad = st.number_input("Cantidad", min_value=1, value=1, step=1)
        enviado = st.form_submit_button("Agregar", type="primary", use_container_width=True)
    if enviado and codigo:
        datos["hist"].append([codigo, int(cantidad)])
        guardar()

    totales = {}
    for cod, cant in datos["hist"]:
        totales[cod] = totales.get(cod, 0) + cant
    if not totales:
        return

    ultimo, cant = datos["hist"][-1]
    nombre = datos["nombres"].get(ultimo)
    mensaje = f"{nombre or ultimo}: +{cant} (total {totales[ultimo]})"
    if datos["nombres"] and nombre is None:
        st.error(f"Código no encontrado en la lista. {mensaje}")
    else:
        st.success(mensaje)
    if st.button("Deshacer último"):
        datos["hist"].pop()
        guardar()
        st.rerun()

    filas = pd.DataFrame(
        [(cod, datos["nombres"].get(cod, "NO ENCONTRADO" if datos["nombres"] else ""), total)
         for cod, total in reversed(list(totales.items()))],
        columns=["Código", "Producto", "Cantidad"])
    st.dataframe(filas, hide_index=True, use_container_width=True)
    st.download_button("Descargar conteo (CSV)", filas.to_csv(index=False).encode("utf-8-sig"),
                       file_name="conteo.csv", mime="text/csv", use_container_width=True)
    if st.checkbox("Quiero borrar este conteo") and st.button("Borrar conteo"):
        datos["hist"] = []
        guardar()
        st.rerun()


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

# El escáner usa el mismo permiso que el conteo.
if "Sesión" in permitidas:
    PAGINAS["Escáner"] = ("Escanear", pantalla_escaner)
    permitidas.append("Escáner")

if permitidas and st.session_state.pagina not in permitidas:
    st.session_state.pagina = permitidas[0]

st.markdown(CSS, unsafe_allow_html=True)

# --- barra superior única ---
rapidos = [r for r in ("Precios", "Escáner", "Sesión") if r in permitidas]
resto = [r for r in permitidas if r not in rapidos]
columnas = st.columns([2] * len(rapidos) + [1])
for columna, ruta in zip(columnas, rapidos):
    boton(ruta, columna, "barra")

with columnas[-1]:
    menu = getattr(st, "popover", st.expander)
    with menu("Más opciones", use_container_width=True) if hasattr(st, "popover") else menu("Más opciones"):
        st.caption(_est.nombre)
        for ruta in resto:
            boton(ruta, st, "menu")
        if st.button("Cerrar sesión", key="salir", use_container_width=True):
            _cerrar_sesion("cierre voluntario")
            st.rerun()

if not permitidas:
    st.warning("Tu usuario no tiene acceso a estas secciones. Pide el permiso al administrador.")
    st.stop()

# --- pantalla actual ---
try:
    PAGINAS[st.session_state.pagina][1]()
except Exception as exc:
    mostrar_error_google(exc, "la carga de la pantalla")
