"""Premium Market | Inventario Express.

Ejecutar: streamlit run app.py

Este punto de entrada simplifica la navegación a Precio y Contar. Conserva
la autenticación, el backend, los permisos, el PWA y las pantallas originales.
No crea tablas, modifica columnas ni sustituye el motor de almacenamiento.
Los buscadores, registros, correcciones y controles internos de las pantallas
siguen siendo los que implementa la carpeta inventario del proyecto.
"""
import logging
import os
import time

import streamlit as st

from inventario.contexto import _estatica, BASE_DIR, backend, cfg, empresa_id, refrescar_conexion

_LOG = logging.getLogger(__name__)

# Configuración estática de la empresa, antes de emitir contenido Streamlit.
_est = _estatica(empresa_id())
_icono = next(
    (os.path.join(BASE_DIR, ruta)
     for ruta in (_est.favicon_ruta, _est.logo_ruta)
     if ruta and os.path.isfile(os.path.join(BASE_DIR, ruta))),
    "📦",
)
try:
    st.set_page_config(
        page_title=f"{_est.app_titulo} | {_est.nombre}",
        page_icon=_icono,
        layout="wide",
        initial_sidebar_state="collapsed",
    )
except Exception:
    _LOG.debug("No se pudo actualizar la configuración de página.")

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

# Rutas existentes, sin cambiar su contrato ni el esquema de datos.
# Las demás pantallas solo se muestran al activar las herramientas originales
# en el menú lateral; nunca se muestran automáticamente en modo Express.
RUTAS_CONTEO = ("Inventario", "Sesión", "Zonas", "Resultados")
_ESTADO_MODO = "_express_modo"
_ESTADO_CONTEO = "_express_ultima_pagina_conteo"
_ESTADO_HERRAMIENTAS = "_express_herramientas_originales"
_ESTADO_HERRAMIENTAS_ANT = "_express_herramientas_anteriores"
_ESTADO_EMPRESA = "_express_empresa"

# Estilos acotados al acceso y a la navegación Express. No ocultamos campos,
# botones de guardado ni controles de autorización mediante CSS.
CSS_EXPRESS = """
<style>
[data-testid="stMainBlockContainer"], .main .block-container {
    padding-top: 1.6rem;
    padding-bottom: 1.25rem;
    max-width: 1280px;
}
/* Compatibilidad: los botones son nativos y funcionan sin estas reglas. */
[data-testid="stMain"] [data-testid="stButton"] button,
.main .stButton > button,
[data-testid="stMain"] [data-testid="stFormSubmitButton"] button {
    min-height: 44px;
    border-radius: 10px;
    white-space: normal;
}
[data-testid="stMain"] [data-testid="stButton"] button[kind="primary"],
.main .stButton > button[kind="primary"] {
    background: #c92335;
    border-color: #c92335;
    color: #fff;
}
/* Amplía solamente la fila de selección de modo cuando el navegador soporta :has. */
[data-testid="stVerticalBlock"]:has(> [data-testid="stElementContainer"] [data-testid="express-mode-anchor"]) [data-testid="stButton"] button,
[data-testid="stVerticalBlock"]:has(> [data-testid="element-container"] [data-testid="express-mode-anchor"]) [data-testid="stButton"] button {
    min-height: 54px;
    font-weight: 650;
}
[data-testid="stMain"] button:focus-visible,
[data-testid="stMain"] input:focus-visible {
    outline: 2px solid #c92335;
    outline-offset: 2px;
}
@media (max-width: 760px) {
    [data-testid="stMainBlockContainer"], .main .block-container {
        padding: 1rem .8rem 1.25rem;
    }
    [data-testid="stMain"] [data-testid="stTextInput"] input,
    [data-testid="stMain"] [data-testid="stNumberInput"] input {
        font-size: 16px;
        min-height: 44px;
    }
}
@media (prefers-reduced-motion: reduce) {
    [data-testid="stMain"] button { transition: none; }
}
</style>
"""
CSS_LOGIN = """
<style>
[data-testid="stMainBlockContainer"], .main .block-container {
    padding-top: 1rem;
    padding-bottom: 1rem;
}
[data-testid="stMain"] [data-testid="stFormSubmitButton"] button {
    background: #c92335 !important;
    border-color: #c92335 !important;
    color: #fff !important;
    min-height: 44px;
    border-radius: 10px;
}
[data-testid="stMain"] [data-testid="stFormSubmitButton"] button:hover {
    background: #a91d2d !important;
    border-color: #a91d2d !important;
}
</style>
"""


def _mostrar_error(exc, contexto):
    try:
        mostrar_error_google(exc, contexto)
    except Exception:
        _LOG.warning("No se pudo mostrar el detalle del error en %s.", contexto)
        st.error("No se pudo completar la operación. Intenta nuevamente.")


def _conexion():
    """Utiliza la conexión y configuración originales, sin escrituras propias."""
    try:
        backend()
        return cfg()
    except Exception as exc:
        try:
            header("No se pudo conectar", "Revisa la configuración de datos")
        except Exception:
            st.title("No se pudo conectar")
        try:
            codigo = errores.registrar_error("conexión inicial", exc)
            st.error(f"No se pudo abrir el almacenamiento de datos. Código de error: ERR-{codigo}.")
        except Exception:
            st.error("No se pudo abrir el almacenamiento de datos.")
        st.info("Revisa la conexión, la configuración y los permisos de acceso a tus datos.")
        if st.button("Reintentar", key="_express_retry"):
            try:
                refrescar_conexion()
            except Exception as retry_exc:
                _mostrar_error(retry_exc, "la reconexión")
            else:
                st.rerun()
        st.stop()


def _limpiar_express():
    """No borra claves de widgets de módulos ni registros de inventario."""
    for clave in list(st.session_state.keys()):
        if isinstance(clave, str) and clave.startswith("_express_"):
            st.session_state.pop(clave, None)


def _cerrar(motivo, automatico=False):
    # Un fallo en auditoría no puede impedir el cierre de una sesión vencida.
    if automatico:
        try:
            from inventario.servicios import registrar_auditoria
            registrar_auditoria("LOGOUT_AUTOMATICO", f"Sesión cerrada por {motivo}")
        except Exception:
            _LOG.warning("No se pudo registrar el cierre automático.")
    try:
        _cerrar_sesion(motivo)
    except Exception:
        _LOG.warning("Falló el cierre habitual. Se invalidará la sesión local.")
        st.session_state.clear()
        st.session_state["autenticado"] = False
        st.session_state["usuario"] = None
    st.rerun()


def _comprobar_sesion(c):
    # Mismos valores y comparación temporal del app anterior. No se amplía
    # automáticamente el límite de inactividad ni la duración máxima.
    ahora = time.time()
    st.session_state.setdefault("login_timestamp", ahora)
    st.session_state.setdefault("ultima_actividad", ahora)
    desde = ahora - st.session_state.login_timestamp
    inactivo = ahora - st.session_state.ultima_actividad
    if desde > c.sesion_max_horas * 3600:
        _cerrar(f"duración máxima ({c.sesion_max_horas} horas)", automatico=True)
    elif inactivo > c.inactividad_min * 60:
        _cerrar(f"inactividad ({c.inactividad_min} minutos)", automatico=True)
    # Streamlit vuelve a ejecutar el script al interactuar con widgets;
    # escribir en un campo aún no enviado no garantiza una ejecución.
    st.session_state.ultima_actividad = ahora


def _autorizadas(c):
    """Misma fuente de autorización que el sistema original; falla cerrado."""
    try:
        return set(permisos.paginas_para(st.session_state.usuario, c)) & set(PAGINAS_FUNCIONES)
    except Exception as exc:
        _mostrar_error(exc, "los permisos de acceso")
        st.stop()


def _elegir_conteo(autorizadas):
    # Si hay una sesión/subpantalla activa, conservarla cuando el usuario cambie
    # de modo. No se crean ni se cierran sesiones comerciales desde app.py.
    if "Inventario" not in autorizadas:
        return None
    anterior = st.session_state.get(_ESTADO_CONTEO)
    if anterior in RUTAS_CONTEO and anterior in autorizadas:
        return anterior
    return "Inventario"


def _cambiar_modo(modo, ruta):
    # Callbacks antes del rerun; la autorización se verifica de nuevo antes
    # de llamar a cualquier pantalla. No se limpian las claves de conteo.
    st.session_state[_ESTADO_MODO] = modo
    st.session_state["pagina"] = ruta
    st.session_state["gs_q"] = ""
    if modo == "Contar":
        st.session_state[_ESTADO_CONTEO] = ruta


def _cambiar_subpantalla(ruta):
    _cambiar_modo("Contar", ruta)


def _inicializar_modo(autorizadas):
    # Un cambio de empresa no debe arrastrar a la nueva empresa la navegación
    # de la anterior. La gestión de datos/usuarios sigue en el backend original.
    actual = str(empresa_id())
    if st.session_state.get(_ESTADO_EMPRESA) != actual:
        st.session_state[_ESTADO_EMPRESA] = actual
        st.session_state.pop(_ESTADO_CONTEO, None)
        st.session_state.pop(_ESTADO_MODO, None)
    if _ESTADO_MODO not in st.session_state:
        destino = "Precios" if "Precios" in autorizadas else _elegir_conteo(autorizadas)
        if destino is not None:
            _cambiar_modo("Precio" if destino == "Precios" else "Contar", destino)


def _alternador(autorizadas):
    modo = st.session_state.get(_ESTADO_MODO, "Precio")
    conteo = _elegir_conteo(autorizadas)
    # Los únicos dos botones principales. Son widgets Streamlit reales,
    # no enlaces HTML, y cambian de pantalla sin una escritura adicional.
    with st.container():
        st.markdown('<span data-testid="express-mode-anchor" aria-hidden="true"></span>', unsafe_allow_html=True)
        a, b = st.columns(2, gap="small")
        with a:
            st.button("Precio", key="_express_btn_precio", type="primary" if modo == "Precio" else "secondary",
                      use_container_width=True, disabled="Precios" not in autorizadas,
                      on_click=_cambiar_modo, args=("Precio", "Precios"))
        with b:
            st.button("Contar", key="_express_btn_contar", type="primary" if modo == "Contar" else "secondary",
                      use_container_width=True, disabled=conteo is None,
                      on_click=_cambiar_modo, args=("Contar", conteo))


def _ruta_express(autorizadas):
    modo = st.session_state.get(_ESTADO_MODO, "Precio")
    if modo == "Precio" and "Precios" in autorizadas:
        return "Precios"
    if modo == "Contar" and "Inventario" in autorizadas:
        # El módulo existente puede dirigir a Sesión, Zonas o Resultados.
        # Solo se respeta esa navegación si el usuario conserva los permisos.
        pagina = st.session_state.get("pagina")
        if pagina in RUTAS_CONTEO and pagina in autorizadas:
            st.session_state[_ESTADO_CONTEO] = pagina
            return pagina
        return _elegir_conteo(autorizadas)
    return None


def _accesos_conteo(pagina, autorizadas):
    # Las pantallas de sesión y zona no se conocen internamente. Mantener
    # sus accesos aquí permite preparar/seleccionar el inventario sin hacer
    # visible todo el menú comercial. También se puede volver al conteo.
    opciones = [(r, n) for r, n in (("Inventario", "Conteo"), ("Sesión", "Sesión de inventario"),
                                    ("Zonas", "Zonas"), ("Resultados", "Resultados"))
                if r in autorizadas and r != pagina]
    if opciones:
        with st.expander("Opciones del inventario", expanded=False):
            for ruta, etiqueta in opciones:
                st.button(etiqueta, key=f"_express_count_{ruta}", use_container_width=True,
                          on_click=_cambiar_subpantalla, args=(ruta,))


def _renderizar(pagina, autorizadas):
    # No confiar en la selección del navegador ni en los callbacks.
    if pagina not in autorizadas or pagina not in PAGINAS_FUNCIONES:
        st.warning("No tienes acceso a esta operación.")
        return
    # Mantener el identificador que esperan las pantallas del proyecto.
    st.session_state["pagina"] = pagina
    try:
        PAGINAS_FUNCIONES[pagina]()
    except Exception as exc:
        _mostrar_error(exc, "la carga de la pantalla")


def _herramientas_originales(c):
    """Ruta de compatibilidad, oculta en el menú lateral hasta activarse.

    Mantiene la navegación original para cambio de empresa/ajustes/administración
    sin agregar accesos principales al flujo de Precio y Contar. Su selección
    vuelve a comprobarse contra los permisos originales.
    """
    try:
        sidebar()
    except Exception as exc:
        _mostrar_error(exc, "el menú original")
        st.stop()
    if not st.session_state.get("autenticado", False):
        st.stop()
    # sidebar() puede cambiar empresa y solicitar un rerun. Si continúa en
    # esta ejecución, volver a obtener la configuración antes de autorizar.
    try:
        c = cfg()
    except Exception as exc:
        _mostrar_error(exc, "la configuración de la empresa")
        st.stop()
    autorizadas = _autorizadas(c)
    consulta = str(st.session_state.get("gs_q", "")).strip()
    if len(consulta) >= 2:
        try:
            # Contrato del buscador global original: no asumir su estructura.
            render_busqueda_inv(consulta, st.session_state.get("_menu_opciones", []))
        except Exception as exc:
            _mostrar_error(exc, "la búsqueda")
    else:
        _renderizar(st.session_state.get("pagina", "Inicio"), autorizadas)
    footer()


def main():
    for clave, valor in {"autenticado": False, "usuario": None, "pagina": "Inicio", "gs_q": ""}.items():
        st.session_state.setdefault(clave, valor)

    c = _conexion()
    inyectar_estilos()
    ui_pwa_inyectar()

    try:
        if necesita_asistente():
            asistente_inicial()
    except Exception as exc:
        _mostrar_error(exc, "la configuración inicial")
        st.stop()

    if not st.session_state.autenticado:
        _limpiar_express()
        # Las marcas temporales no deben heredarse de un login anterior.
        for clave in ("login_timestamp", "ultima_actividad"):
            st.session_state.pop(clave, None)
        st.markdown(CSS_LOGIN, unsafe_allow_html=True)
        try:
            pantalla_login()
        except Exception as exc:
            _mostrar_error(exc, "el inicio de sesión")
        st.stop()

    _comprobar_sesion(c)
    autorizadas = _autorizadas(c)
    _inicializar_modo(autorizadas)

    # El menú lateral comienza cerrado. Sirve solamente para cerrar la sesión,
    # consultar la política de inactividad y recuperar herramientas del sistema
    # anterior si se necesitan; no se carga el menú original en modo Express.
    activar = st.sidebar.checkbox("Herramientas originales", key=_ESTADO_HERRAMIENTAS,
                                  help="Acceso opcional a configuración y módulos existentes según tus permisos.")
    anterior = bool(st.session_state.get(_ESTADO_HERRAMIENTAS_ANT, False))
    st.session_state[_ESTADO_HERRAMIENTAS_ANT] = activar
    if activar:
        _herramientas_originales(c)
        return

    if anterior:
        # Al cerrar las herramientas originales se recupera el modo operativo.
        st.session_state["gs_q"] = ""
        modo = st.session_state.get(_ESTADO_MODO, "Precio")
        destino = "Precios" if modo == "Precio" else _elegir_conteo(autorizadas)
        if destino in autorizadas:
            _cambiar_modo(modo, destino)

    st.sidebar.caption(f"Inactividad: {c.inactividad_min} min · Sesión máxima: {c.sesion_max_horas} h")
    if st.sidebar.button("Cerrar sesión", key="_express_logout", use_container_width=True):
        _cerrar("cierre voluntario")

    st.markdown(CSS_EXPRESS, unsafe_allow_html=True)
    # Al perder permisos durante una sesión, ofrecer el otro modo autorizado.
    if st.session_state.get(_ESTADO_MODO) == "Precio" and "Precios" not in autorizadas:
        conteo = _elegir_conteo(autorizadas)
        if conteo:
            _cambiar_modo("Contar", conteo)
    elif st.session_state.get(_ESTADO_MODO) == "Contar" and not _elegir_conteo(autorizadas):
        if "Precios" in autorizadas:
            _cambiar_modo("Precio", "Precios")

    _alternador(autorizadas)
    pagina = _ruta_express(autorizadas)
    if pagina is None:
        st.warning("Tu perfil no tiene acceso a Precio ni a Contar. Solicita los permisos al administrador.")
        return

    # Evita la búsqueda global y las secciones adicionales en modo Express.
    # No se utiliza una tabla de demostración ni se hacen escrituras propias.
    _renderizar(pagina, autorizadas)
    if st.session_state.get(_ESTADO_MODO) == "Contar":
        _accesos_conteo(pagina, autorizadas)


if __name__ == "__main__":
    main()
