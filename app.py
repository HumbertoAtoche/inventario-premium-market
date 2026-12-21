"""Premium Stock V2.0 | Punto de entrada de Streamlit.

Ejecutar: streamlit run app.py
Reemplaza únicamente app.py. Requiere los módulos, activos, configuración
y dependencias del proyecto original. No modifica el almacenamiento.
"""
import html
import logging
import os
import time

import streamlit as st

from inventario.contexto import _estatica, BASE_DIR, backend, cfg, empresa_id, refrescar_conexion

_LOG = logging.getLogger(__name__)
VERSION_UI = "2.0"

# Antes de cualquier elemento de Streamlit: configuración estática multiempresa.
_est = _estatica(empresa_id())
_icono = next(
    (
        os.path.join(BASE_DIR, ruta)
        for ruta in (_est.favicon_ruta, _est.logo_ruta)
        if ruta and os.path.isfile(os.path.join(BASE_DIR, ruta))
    ),
    "📦",
)
try:
    st.set_page_config(
        page_title=f"{_est.app_titulo} | {_est.nombre}",
        page_icon=_icono,
        layout="wide",
        initial_sidebar_state="expanded",
    )
except Exception:
    # Conserva compatibilidad si un componente configuró la página antes.
    _LOG.debug("La configuración de página ya puede estar inicializada.")

from inventario.navegacion import _cerrar_sesion, render_busqueda_inv, sidebar
from inventario.nucleo import errores, permisos
from inventario.pantallas.acceso import asistente_inicial, necesita_asistente, pantalla_login
from inventario.pantallas.admin import pantalla_admin
from inventario.pantallas.compras_ia import pantalla_stock_intelligence
from inventario.pantallas.configuracion import pantalla_configuracion
from inventario.pantallas.conteo import pantalla_inventario, pantalla_sesion, pantalla_zonas
from inventario.pantallas.importar import pantalla_importar
from inventario.pantallas.inicio import pantalla_inicio
from inventario.pantallas.movimientos import pantalla_movimientos
from inventario.pantallas.ordenes import pantalla_ordenes
from inventario.pantallas.precios import pantalla_precios
from inventario.pantallas.resultados import pantalla_analisis, pantalla_resultados
from inventario.pantallas.seguridad import pantalla_seguridad_y_respaldo
from inventario.pantallas.vencimientos import pantalla_vencimientos
from inventario.ui.componentes import footer, header, ui_pwa_inyectar
from inventario.ui.estilos import inyectar_estilos
from inventario.utilidades import mostrar_error_google

PAGINAS_FUNCIONES = {
    "Inicio": pantalla_inicio, "Precios": pantalla_precios, "Sesión": pantalla_sesion, "Zonas": pantalla_zonas, "Inventario": pantalla_inventario,
    "Movimientos": pantalla_movimientos, "Vencimientos": pantalla_vencimientos, "Órdenes de Compra": pantalla_ordenes,
    "Resultados": pantalla_resultados, "Análisis": pantalla_analisis, "Compras Inteligentes": pantalla_stock_intelligence,
    "Importar datos": pantalla_importar, "Seguridad y respaldos": pantalla_seguridad_y_respaldo, "Configuración": pantalla_configuracion,
    "Administración": pantalla_admin,
}

# Los nombres de las rutas son los del sistema anterior.
GRUPOS = (
    ("Operaciones", ("Inicio", "Inventario", "Sesión", "Zonas", "Movimientos", "Precios", "Vencimientos")),
    ("Abastecimiento", ("Órdenes de Compra", "Compras Inteligentes")),
    ("Gestión y análisis", ("Resultados", "Análisis")),
    ("Administración", ("Importar datos", "Seguridad y respaldos", "Configuración", "Administración")),
)
ETIQUETAS = {
    "Inicio": "Centro de gestión",
    "Sesión": "Conteo físico",
    "Zonas": "Zonas de inventario",
    "Precios": "Control de precios",
    "Órdenes de Compra": "Órdenes de compra",
    "Compras Inteligentes": "Compras inteligentes",
}
DESCRIPCIONES = {
    "Inicio": "Consulta el estado de tu operación y accede a tus herramientas.",
    "Inventario": "Consulta y controla la mercadería registrada.",
    "Sesión": "Registra los conteos físicos y da seguimiento a cada sesión.",
    "Zonas": "Organiza el inventario por ubicaciones.",
    "Movimientos": "Consulta los movimientos de mercadería.",
    "Precios": "Gestiona y consulta los precios.",
    "Vencimientos": "Identifica los productos que requieren atención.",
    "Órdenes de Compra": "Gestiona tus órdenes de abastecimiento.",
    "Compras Inteligentes": "Consulta las recomendaciones de abastecimiento disponibles.",
    "Resultados": "Revisa los resultados de inventario registrados.",
    "Análisis": "Consulta los indicadores disponibles.",
    "Importar datos": "Carga información con las herramientas existentes.",
    "Seguridad y respaldos": "Gestiona las opciones de seguridad y recuperación.",
    "Configuración": "Administra los parámetros de la empresa.",
    "Administración": "Gestiona los accesos y opciones administrativas.",
}

# Capa visual adicional: no sustituye la hoja de estilos ni altera los widgets
# internos, los datos ni los componentes PWA del proyecto.
CSS_V2 = """
<style>
:root {
    --ps-accent: #24745d;
    --ps-accent-dark: #123e35;
    --ps-soft: #e8f4ef;
}
[data-testid="stMainBlockContainer"], .main .block-container {
    max-width: 1536px;
    padding-top: 2.35rem;
    padding-bottom: 2rem;
}
[data-testid="stSidebar"] [data-testid="stSidebarContent"] {
    border-right: 1px solid rgba(119,135,130,.17);
}
[data-testid="stSidebar"] .stButton > button {
    min-height: 2.55rem;
    border-radius: 10px;
}
[data-testid="stMain"] .stButton > button,
[data-testid="stMain"] .stDownloadButton > button {
    min-height: 2.65rem;
    border-radius: 10px;
    white-space: normal;
    transition: border-color .15s ease, box-shadow .15s ease;
}
[data-testid="stMain"] .stButton > button:hover,
[data-testid="stMain"] .stDownloadButton > button:hover {
    border-color: var(--ps-accent);
}
[data-testid="stMain"] .stButton > button:focus-visible,
[data-testid="stMain"] .stDownloadButton > button:focus-visible {
    outline: 2px solid var(--ps-accent);
    outline-offset: 2px;
}
[data-testid="stMain"] [data-testid="stMetric"] {
    border: 1px solid rgba(119,135,130,.24);
    border-radius: 15px;
    padding: .9rem 1rem;
}
[data-testid="stMain"] [data-testid="stMetricValue"] {
    font-variant-numeric: tabular-nums;
    letter-spacing: -.025em;
}
[data-testid="stMain"] [data-testid="stExpander"] details {
    border-radius: 12px;
}
.ps-shell {
    position: relative;
    overflow: hidden;
    isolation: isolate;
    padding: clamp(1.05rem, 2.5vw, 1.75rem);
    background: linear-gradient(120deg, #113e34 0%, #1b5446 70%, #26745e 100%);
    color: #fff;
    border-radius: 18px;
    border: 1px solid rgba(255,255,255,.10);
    margin: 0 0 .35rem;
}
.ps-shell::after {
    content: "";
    position: absolute;
    z-index: -1;
    width: 15rem;
    height: 15rem;
    border: 1px solid rgba(255,255,255,.17);
    border-radius: 50%;
    right: -3rem;
    top: -8rem;
    box-shadow: 0 0 0 2.1rem rgba(255,255,255,.045),
                0 0 0 4.2rem rgba(255,255,255,.035);
    pointer-events: none;
}
.ps-shell .ps-meta {
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: .6rem;
    flex-wrap: wrap;
    color: #d1e7dd;
    font-size: .79rem;
    font-weight: 650;
    letter-spacing: .035em;
}
.ps-shell .ps-title {
    margin: .6rem 0 .28rem;
    font-size: clamp(1.4rem, 3vw, 2.15rem);
    font-weight: 720;
    line-height: 1.15;
    letter-spacing: -.035em;
    color: #fff;
    overflow-wrap: anywhere;
}
.ps-shell .ps-description {
    margin: 0;
    color: #e2f2eb;
    font-size: .9rem;
    line-height: 1.5;
    max-width: 48rem;
}
.ps-nav-title {
    margin: .1rem 0 .35rem;
    font-size: .86rem;
    font-weight: 700;
    letter-spacing: -.01em;
}
.ps-brand {
    margin: .4rem 0 .7rem;
    padding: .8rem 1rem;
    border-left: 3px solid var(--ps-accent);
    border-radius: 0 10px 10px 0;
    color: inherit;
    background: rgba(36,116,93,.065);
    line-height: 1.45;
    overflow-wrap: anywhere;
}
.ps-brand strong { display: block; font-size: 1.08rem; }
.ps-brand span { font-size: .84rem; opacity: .85; }
@media (max-width: 760px) {
    [data-testid="stMainBlockContainer"], .main .block-container {
        padding: 1.5rem .85rem 1.5rem;
    }
    .ps-shell { border-radius: 13px; padding: 1rem; }
    .ps-shell .ps-description { font-size: .85rem; }
    [data-testid="stMain"] .stButton > button,
    [data-testid="stMain"] .stDownloadButton > button {
        min-height: 44px;
    }
}
@media (prefers-reduced-motion: reduce) {
    [data-testid="stMain"] .stButton > button,
    [data-testid="stMain"] .stDownloadButton > button { transition: none; }
}
</style>
"""


def _texto(valor):
    """Escapa texto dinámico antes de insertarlo en HTML."""
    return html.escape(str(valor if valor is not None else ""), quote=True)


def _marca():
    # Usa la empresa y el título configurados, no una marca fija.
    return f"{_texto(_est.app_titulo)} · {_texto(_est.nombre)}"


def _portada(pagina, busqueda=False):
    grupo = next((n for n, rutas in GRUPOS if pagina in rutas), "Gestión")
    titulo = "Búsqueda global" if busqueda else ETIQUETAS.get(pagina, pagina)
    detalle = (
        "Consulta las coincidencias disponibles para tu perfil."
        if busqueda else DESCRIPCIONES.get(pagina, "")
    )
    st.markdown(
        f"""<section class="ps-shell" aria-label="{_texto(titulo)}">
        <div class="ps-meta"><span>{_marca()}</span><span>{_texto(grupo)}</span></div>
        <div class="ps-title">{_texto(titulo)}</div>
        <p class="ps-description">{_texto(detalle)}</p>
        </section>""",
        unsafe_allow_html=True,
    )


def _acceso_agrupado(destino):
    # Callback de Streamlit: se ejecuta antes de recrear los widgets.
    # La autorización se vuelve a comprobar tras sidebar() en cada ejecución.
    st.session_state["pagina"] = destino
    st.session_state["gs_q"] = ""
    st.session_state["_ps_destino_pendiente"] = destino


def _navegacion_agrupada(pagina, autorizadas):
    """Atajos por proceso; el menú lateral original se mantiene operativo."""
    visibles = [(g, [p for p in rutas if p in autorizadas])
                for g, rutas in GRUPOS]
    visibles = [(g, rutas) for g, rutas in visibles if rutas]
    if not visibles:
        return

    with st.expander("Navegación por procesos", expanded=(pagina == "Inicio")):
        st.caption("Selecciona una sección habilitada para tu perfil.")
        columnas = st.columns(len(visibles))
        for columna, (grupo, rutas) in zip(columnas, visibles):
            with columna:
                st.markdown(f'<div class="ps-nav-title">{_texto(grupo)}</div>',
                            unsafe_allow_html=True)
                for ruta in rutas:
                    etiqueta = ETIQUETAS.get(ruta, ruta)
                    st.button(
                        etiqueta,
                        key=f"_ps_nav_v2_{ruta}",
                        disabled=(ruta == pagina),
                        use_container_width=True,
                        on_click=_acceso_agrupado,
                        args=(ruta,),
                    )


def _cerrar_por_tiempo(motivo):
    # Un fallo de auditoría no debe impedir el cierre de una sesión vencida.
    try:
        from inventario.servicios import registrar_auditoria
        registrar_auditoria("LOGOUT_AUTOMATICO", f"Sesión cerrada por {motivo}")
    except Exception:
        _LOG.warning("No se pudo registrar el cierre automático.")
    try:
        _cerrar_sesion(motivo)
    except Exception:
        # Fallback de seguridad: no conservar una sesión autenticada.
        _LOG.warning("Falló el cierre habitual; se limpiará el estado de sesión.")
        st.session_state.clear()
        st.session_state["autenticado"] = False
        st.session_state["usuario"] = None
    st.rerun()


def _error_amigable(exc, contexto):
    try:
        mostrar_error_google(exc, contexto)
    except Exception:
        _LOG.warning("No se pudo mostrar el detalle del error en %s.", contexto)
        st.error("No se pudo completar esta operación. Intenta nuevamente.")


for _k, _v in {"autenticado": False, "usuario": None, "pagina": "Inicio", "gs_q": ""}.items():
    st.session_state.setdefault(_k, _v)

# --- conexión y configuración ---
try:
    backend()
    c = cfg()
except Exception as exc:
    st.markdown(CSS_V2, unsafe_allow_html=True)
    try:
        header("No se pudo conectar", "Revisa la configuración de datos")
    except Exception:
        st.title("No se pudo conectar")
    try:
        codigo = errores.registrar_error("conexión inicial", exc)
        st.error(f"No se pudo abrir el almacenamiento de datos. Código de error: ERR-{codigo}.")
    except Exception:
        st.error("No se pudo abrir el almacenamiento de datos.")
    st.info("Revisa la configuración de la base de datos y los permisos del archivo de datos.")
    if st.button("Reintentar", key="_ps_retry_connection"):
        try:
            refrescar_conexion()
        except Exception as retry_exc:
            _error_amigable(retry_exc, "la reconexión")
        else:
            st.rerun()
    st.stop()

# Se respetan los estilos y el PWA originales. La capa V2 va después.
inyectar_estilos()
st.markdown(CSS_V2, unsafe_allow_html=True)
ui_pwa_inyectar()

# --- primera vez ---
try:
    if necesita_asistente():
        asistente_inicial()
except Exception as exc:
    _error_amigable(exc, "la configuración inicial")
    st.stop()

# --- acceso ---
if not st.session_state.autenticado:
    # Las marcas de tiempo no deben heredarse de una sesión anterior.
    for _k in ("login_timestamp", "ultima_actividad", "_ps_destino_pendiente"):
        st.session_state.pop(_k, None)
    st.markdown(
        f'<div class="ps-brand"><strong>{_marca()}</strong>'
        f'<span>Gestión de inventarios · V{VERSION_UI}</span></div>',
        unsafe_allow_html=True,
    )
    try:
        pantalla_login()
    except Exception as exc:
        _error_amigable(exc, "el inicio de sesión")
    st.stop()

# --- control de sesión: duración máxima e inactividad ---
# Se conserva la lógica original: actividad = ejecución del script autenticado.
# No equivale a detectar interacción física del usuario ni a un reloj de fondo.
_ahora = time.time()
st.session_state.setdefault("login_timestamp", _ahora)
st.session_state.setdefault("ultima_actividad", _ahora)
_desde = _ahora - st.session_state.login_timestamp
_inactivo = _ahora - st.session_state.ultima_actividad
if _desde > c.sesion_max_horas * 3600 or _inactivo > c.inactividad_min * 60:
    _motivo = (
        f"duración máxima ({c.sesion_max_horas} horas)"
        if _desde > c.sesion_max_horas * 3600
        else f"inactividad ({c.inactividad_min} minutos)"
    )
    _cerrar_por_tiempo(_motivo)
st.session_state.ultima_actividad = _ahora

# No se reemplaza sidebar(): puede contener selectores multiempresa,
# búsqueda, permisos, acciones de sesión y lógica que vive fuera de app.py.
try:
    sidebar()
except Exception as exc:
    _error_amigable(exc, "el menú de navegación")
    st.stop()

if not st.session_state.get("autenticado", False):
    st.stop()

# La misma fuente de permisos que utilizaba el app.py previo.
try:
    _autorizadas = set(permisos.paginas_para(st.session_state.usuario, c))
except Exception as exc:
    _error_amigable(exc, "los permisos de acceso")
    st.stop()

# Si el menú mantuvo su selección anterior, el atajo explícito prevalece
# solo en esta ejecución, y solo cuando la ruta sigue autorizada.
_destino = st.session_state.pop("_ps_destino_pendiente", None)
if _destino in _autorizadas and _destino in PAGINAS_FUNCIONES:
    st.session_state["pagina"] = _destino

# --- transición entre secciones y búsqueda global ---
_gq = str(st.session_state.get("gs_q", "")).strip()
pagina = str(st.session_state.get("pagina", "Inicio"))
_pid = pagina + ("|buscar" if len(_gq) >= 2 else "")
if st.session_state.get("_pg_prev") != _pid:
    st.session_state["_pg_prev"] = _pid
    st.session_state["_pg_n"] = st.session_state.get("_pg_n", 0) + 1
st.markdown(
    f'<div class="tp-pg-{"a" if st.session_state["_pg_n"] % 2 == 0 else "b"}"></div>',
    unsafe_allow_html=True,
)

if len(_gq) >= 2:
    _portada(pagina, busqueda=True)
    try:
        render_busqueda_inv(_gq, st.session_state.get("_menu_opciones", []))
    except Exception as exc:
        _error_amigable(exc, "la búsqueda")
    footer()
    st.stop()

# --- pantalla actual ---
# No se inventan consultas, métricas ni datos demostrativos:
# pantalla_inicio() sigue siendo la fuente del centro de gestión real.
try:
    if pagina not in _autorizadas:
        st.error("No tienes acceso a esta sección.")
        _navegacion_agrupada(pagina, _autorizadas)
    elif pagina not in PAGINAS_FUNCIONES:
        st.warning("Esta sección no está disponible en esta versión.")
        _navegacion_agrupada(pagina, _autorizadas)
    else:
        _portada(pagina)
        _navegacion_agrupada(pagina, _autorizadas)
        PAGINAS_FUNCIONES[pagina]()
except Exception as exc:
    _error_amigable(exc, "la carga de la pantalla")

footer()
