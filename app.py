"""Premium Stock V3.0 Enterprise | Punto de entrada de Streamlit.

Ejecutar: streamlit run app.py
Reemplaza únicamente app.py. Requiere los módulos, activos, configuración
y dependencias del proyecto original. No modifica el almacenamiento.
"""
import html
import logging
import os
import time
from datetime import datetime
from zoneinfo import ZoneInfo

import streamlit as st

from inventario.contexto import _estatica, BASE_DIR, backend, cfg, empresa_id, refrescar_conexion

_LOG = logging.getLogger(__name__)
VERSION_UI = "3.0 Enterprise"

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
    --ps-accent: #c92335;
    --ps-accent-dark: #142139;
    --ps-soft: #fff0f1;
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
    padding: clamp(.9rem, 2vw, 1.35rem);
    background: linear-gradient(120deg, #111c30 0%, #1d2b43 70%, #65303f 100%);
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
    color: #e3e8f1;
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
    color: #f1f3f8;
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
    background: rgba(201,35,53,.065);
    line-height: 1.45;
    overflow-wrap: anywhere;
}
.ps-brand strong { display: block; font-size: 1.08rem; }
.ps-brand span { font-size: .84rem; opacity: .85; }
 .ps-work { border: 1px solid rgba(120,130,150,.24); border-radius: 14px; padding: .9rem; min-height: 100px; margin-bottom: .25rem; }
.ps-work strong { display:block; font-size:1rem; margin:.25rem 0; }
.ps-work small { display:block; opacity:.8; line-height:1.45; }
.ps-kicker { font-size:.72rem; font-weight:700; letter-spacing:.08em; text-transform:uppercase; color: #c92335; }
.ps-work { border-top: 3px solid var(--ps-accent); background: rgba(125,135,150,.035); }
.ps-work strong { letter-spacing: -.015em; }
[data-testid="stMain"] [data-testid="stTextInput"] input { min-height: 42px; }
@media (max-width: 760px) {
    [data-testid="stMain"] [data-testid="stHorizontalBlock"] { flex-wrap: wrap; }
    [data-testid="stMain"] [data-testid="stHorizontalBlock"] > [data-testid="stColumn"] { min-width: min(100%, 230px); }
}
.ps-section { font-size:1.1rem; font-weight:700; margin:.6rem 0 .2rem; }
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


# Guías de trabajo: describen acciones, no afirman que existan alertas reales.
FLUJOS = (
    ("01 · Control diario", "Vencimientos", "Revisar vencimientos", "Identifica mercadería que necesita atención y prioriza su revisión."),
    ("02 · Disponibilidad", "Inventario", "Consultar existencias", "Verifica los productos registrados antes de reponer o contar."),
    ("03 · Abastecimiento", "Compras Inteligentes", "Planificar compras", "Consulta las recomendaciones disponibles antes de emitir pedidos."),
    ("04 · Exactitud", "Sesión", "Realizar conteo", "Registra el conteo físico y revisa las diferencias en el flujo existente."),
    ("05 · Seguimiento", "Órdenes de Compra", "Revisar pedidos", "Consulta las órdenes de abastecimiento registradas."),
    ("06 · Gestión", "Resultados", "Evaluar resultados", "Consulta los resultados de los inventarios realizados."),
)


def _boton_ruta(ruta, etiqueta, clave, pagina=None):
    st.button(etiqueta, key=clave, disabled=ruta == pagina,
              use_container_width=True, on_click=_acceso_agrupado, args=(ruta,))


# Guías de operación: no sustituyen las validaciones de los módulos.
GUIAS = {
    "Inventario": ("Busca el producto por nombre o código.", "Revisa la existencia y la ubicación disponibles.", "Si hay diferencias, utiliza el proceso de conteo o movimientos autorizado."),
    "Sesión": ("Selecciona la sesión y zona correspondientes.", "Registra las cantidades físicas encontradas.", "Revisa las diferencias antes de finalizar según el flujo original."),
    "Zonas": ("Identifica la ubicación física que deseas gestionar.", "Revisa los productos asociados y utiliza las opciones disponibles."),
    "Movimientos": ("Identifica el producto y el tipo de movimiento.", "Comprueba cantidad y motivo antes de confirmar.", "Verifica el registro en el historial disponible."),
    "Precios": ("Busca el producto y revisa su precio vigente.", "Verifica el costo y el nuevo precio antes de guardar cambios."),
    "Vencimientos": ("Revisa las fechas y lotes disponibles.", "Separa los productos vencidos de los aptos para venta.", "Registra las acciones mediante los procesos autorizados."),
    "Compras Inteligentes": ("Revisa las recomendaciones disponibles.", "Contrasta existencias, demanda y presupuesto antes de decidir.", "Utiliza órdenes de compra si corresponde."),
    "Órdenes de Compra": ("Consulta los pedidos existentes antes de crear otro.", "Verifica proveedor, cantidades y costos.", "Revisa el estado del pedido en el módulo."),
    "Resultados": ("Selecciona el periodo o sesión disponible.", "Revisa las diferencias y los resultados registrados."),
    "Análisis": ("Selecciona los filtros disponibles.", "Interpreta los indicadores considerando el periodo y la cobertura de datos."),
    "Importar datos": ("Utiliza el formato de importación disponible.", "Comprueba códigos, cantidades y duplicados antes de cargar.", "Revisa el resultado de la importación."),
    "Seguridad y respaldos": ("Consulta las opciones de respaldo disponibles.", "Verifica el alcance antes de ejecutar una restauración."),
    "Configuración": ("Verifica la empresa y los parámetros que deseas modificar.", "Revisa el impacto antes de guardar."),
    "Administración": ("Identifica el usuario o perfil correspondiente.", "Otorga únicamente los permisos necesarios."),
}


def _espacio_usuario():
    # Estado auxiliar efímero: nunca se escribe en el almacenamiento comercial.
    # Reiniciar si cambia la empresa o el usuario; no usarlo para autorización.
    identidad = (str(empresa_id()), str(st.session_state.get("usuario")))
    if st.session_state.get("_ps_workspace_owner") != identidad:
        for k in list(st.session_state.keys()):
            if str(k).startswith("_ps_ws_"):
                del st.session_state[k]
        st.session_state["_ps_workspace_owner"] = identidad
    st.session_state.setdefault("_ps_ws_favs", [])
    st.session_state.setdefault("_ps_ws_recent", [])


def _favorito(ruta):
    favoritos = list(st.session_state.get("_ps_ws_favs", []))
    if ruta in favoritos:
        favoritos.remove(ruta)
    else:
        favoritos.append(ruta)
    st.session_state["_ps_ws_favs"] = favoritos


def _registrar_visita(ruta, autorizadas):
    if ruta not in autorizadas or ruta not in PAGINAS_FUNCIONES:
        return
    recientes = st.session_state["_ps_ws_recent"]
    st.session_state["_ps_ws_recent"] = [ruta] + [p for p in recientes if p != ruta][:5]


def _navegacion_agrupada(pagina, autorizadas, expandido=False):
    with st.expander("Directorio de herramientas", expanded=expandido):
        consulta = st.text_input("Buscar una herramienta", placeholder="Ej. compras, precios, conteo", key="_ps_ws_tools_query").strip().casefold()
        import unicodedata
        def normalizar(t):
            return "".join(c for c in unicodedata.normalize("NFD", t.casefold()) if not unicodedata.combining(c))
        encontrados = 0
        for grupo, rutas in GRUPOS:
            visibles = [p for p in rutas if p in autorizadas and normalizar(consulta) in normalizar(p + " " + ETIQUETAS.get(p,p) + " " + DESCRIPCIONES.get(p, ""))]
            if not visibles:
                continue
            st.markdown(f"**{grupo}**")
            encontrados += len(visibles)
            for inicio in range(0, len(visibles), 2):
                bloque = visibles[inicio:inicio+2]
                for col, ruta in zip(st.columns(2), bloque):
                    with col:
                        _boton_ruta(ruta, ETIQUETAS.get(ruta,ruta), f"_ps_dir_{ruta}", pagina)
                        st.caption(DESCRIPCIONES.get(ruta,""))
        if not encontrados:
            st.info("No encontramos herramientas disponibles con esa búsqueda.")


def _accesos_personales(autorizadas):
    favoritos = [p for p in st.session_state["_ps_ws_favs"] if p in autorizadas and p in PAGINAS_FUNCIONES and p != "Inicio"]
    recientes = [p for p in st.session_state["_ps_ws_recent"] if p in autorizadas and p in PAGINAS_FUNCIONES and p != "Inicio"]
    with st.expander("Mi espacio de trabajo", expanded=bool(favoritos)):
        st.caption("Tus accesos de esta sesión. No modifican los datos de la empresa.")
        for titulo, rutas, prefijo in (("Favoritos", favoritos, "fav"), ("Visitados recientemente", recientes, "rec")):
            st.markdown(f"**{titulo}**")
            if not rutas:
                st.caption("Aún no tienes accesos en esta sección.")
            for i in range(0,len(rutas),3):
                for col, ruta in zip(st.columns(3), rutas[i:i+3]):
                    with col:
                        _boton_ruta(ruta, ETIQUETAS.get(ruta,ruta), f"_ps_{prefijo}_{ruta}")


def _guardar_revision(ruta, clave):
    revisiones = dict(st.session_state.get("_ps_ws_reviews", {}))
    revisiones[ruta] = bool(st.session_state.get(clave, False))
    st.session_state["_ps_ws_reviews"] = revisiones


# Flujos transversales: las confirmaciones son personales, nunca contabilizan stock.
PROCESOS = {
    "Recepción de mercadería": (("Órdenes de Compra", "Contrastar pedido y entrega"), ("Movimientos", "Registrar el ingreso mediante el módulo"), ("Inventario", "Comprobar las existencias"), ("Vencimientos", "Revisar fechas y lotes")),
    "Control de inventario": (("Zonas", "Identificar ubicación"), ("Sesión", "Realizar conteo físico"), ("Resultados", "Revisar diferencias")),
    "Planificación de compras": (("Inventario", "Revisar disponibilidad"), ("Compras Inteligentes", "Evaluar sugerencias"), ("Órdenes de Compra", "Gestionar pedido")),
    "Prevención de pérdidas": (("Vencimientos", "Identificar mercadería en riesgo"), ("Movimientos", "Registrar acciones autorizadas"), ("Resultados", "Consultar resultados")),
}


def _fecha_local():
    try:
        return datetime.now(ZoneInfo("America/Lima"))
    except Exception:
        from datetime import timezone, timedelta
        return datetime.now(timezone(timedelta(hours=-5)))


def _normalizar_dia():
    dia = _fecha_local().date().isoformat()
    if st.session_state.get("_ps_ws_day") != dia:
        for k in list(st.session_state.keys()):
            if str(k).startswith(("_ps_ws_check_", "_ps_ws_step_")):
                del st.session_state[k]
        st.session_state["_ps_ws_day"] = dia
        st.session_state["_ps_ws_reviews"] = {}
        st.session_state["_ps_ws_process"] = {}
    return dia


def _guardar_paso(proceso, indice, clave):
    estados = dict(st.session_state.get("_ps_ws_process", {}))
    pasos = dict(estados.get(proceso, {}))
    pasos[str(indice)] = bool(st.session_state.get(clave, False))
    estados[proceso] = pasos
    st.session_state["_ps_ws_process"] = estados


def _procesos(autorizadas):
    disponibles = [n for n, pasos in PROCESOS.items() if any(r in autorizadas for r, _ in pasos)]
    if not disponibles:
        st.info("No hay procesos disponibles para tu perfil.")
        return
    nombre = st.selectbox("¿Qué proceso vas a realizar?", disponibles, key="_ps_ws_process_choice")
    pasos = PROCESOS[nombre]
    estado = st.session_state.get("_ps_ws_process", {}).get(nombre, {})
    visibles = [(i,r,t) for i,(r,t) in enumerate(pasos) if r in autorizadas]
    total = len(visibles)
    hechos = sum(bool(estado.get(str(i))) for i,_,_ in visibles)
    st.progress(hechos / total, text=f"{hechos} de {total} pasos de revisión personal")
    if total != len(pasos):
        st.caption("Algunos pasos requieren otro perfil. Coordina con el responsable autorizado.")
    for i,ruta,titulo in visibles:
        with st.container(border=True):
            a,b = st.columns([3,1])
            with a:
                st.markdown(f"**{i+1:02d} · {titulo}**")
                clave = f"_ps_ws_step_{nombre}_{i}"
                st.session_state.setdefault(clave, bool(estado.get(str(i))))
                st.checkbox("Marcar como revisado", key=clave, on_change=_guardar_paso, args=(nombre,i,clave))
            with b:
                _boton_ruta(ruta, "Abrir módulo", f"_ps_flow_{nombre}_{i}")
    st.caption("Seguimiento personal de esta sesión y fecha. Marcar un paso no registra ni aprueba operaciones comerciales.")


def _exportar_jornada(autorizadas):
    import csv
    import io
    salida = io.StringIO()
    writer = csv.writer(salida)
    writer.writerow(["Fecha", "Proceso", "Paso", "Revision personal"])
    estados = st.session_state.get("_ps_ws_process", {})
    for nombre,pasos in PROCESOS.items():
        for i,(ruta,titulo) in enumerate(pasos):
            if ruta in autorizadas:
                writer.writerow([_fecha_local().date().isoformat(), nombre, titulo, "Revisado" if estados.get(nombre,{}).get(str(i)) else "Pendiente"])
    st.download_button("Descargar seguimiento personal (CSV)", salida.getvalue().encode("utf-8-sig"), file_name="seguimiento_jornada.csv", mime="text/csv", key="_ps_export_day", use_container_width=True)


def _centro_gestion(autorizadas):
    _normalizar_dia()
    fecha = _fecha_local()
    saludo = "Buenos días" if fecha.hour < 12 else "Buenas tardes" if fecha.hour < 19 else "Buenas noches"
    st.caption(f"{saludo} · {fecha:%d/%m/%Y} · Hora Perú")
    opciones = ("Resumen del negocio", "Procesos guiados", "Mi espacio", "Todas las herramientas")
    vista = st.radio("Espacio de trabajo", opciones, horizontal=True, key="_ps_ws_home_view", label_visibility="collapsed")
    if vista == opciones[0]:
        # Indicadores originales primero: no duplicar ni inventar cifras.
        pantalla_inicio()
        st.markdown("### Acciones de operación")
        disponibles = [f for f in FLUJOS if f[1] in autorizadas]
        for i in range(0,len(disponibles),3):
            for col, (_,ruta,titulo,detalle) in zip(st.columns(3), disponibles[i:i+3]):
                with col:
                    with st.container(border=True):
                        st.markdown(f"**{titulo}**")
                        st.caption(detalle)
                        _boton_ruta(ruta, "Abrir", f"_ps_work_{ruta}")
    elif vista == opciones[1]:
        st.markdown("### Ejecuta un proceso de principio a fin")
        _procesos(autorizadas)
        _exportar_jornada(autorizadas)
    elif vista == opciones[2]:
        _accesos_personales(autorizadas)
        st.markdown("### Revisión diaria")
        disponibles = [f for f in FLUJOS if f[1] in autorizadas]
        for _,ruta,titulo,detalle in disponibles:
            clave = f"_ps_ws_check_{ruta}"
            st.session_state.setdefault(clave, st.session_state.get("_ps_ws_reviews",{}).get(ruta,False))
            st.checkbox(titulo,key=clave,help=detalle,on_change=_guardar_revision,args=(ruta,clave))
        if disponibles:
            hechos = sum(bool(st.session_state.get("_ps_ws_reviews",{}).get(f[1])) for f in disponibles)
            st.progress(hechos/len(disponibles),text=f"{hechos} de {len(disponibles)} revisiones")
        st.caption("Preferencias y revisiones temporales, no registros comerciales.")
    else:
        _navegacion_agrupada("Inicio", autorizadas, expandido=True)


def _ayuda_contextual(pagina, autorizadas):
    with st.expander("Guía rápida de esta sección", expanded=False):
        st.write(DESCRIPCIONES.get(pagina, "Consulta las opciones disponibles."))
        for i, paso in enumerate(GUIAS.get(pagina, ()), 1):
            st.markdown(f"{i}. {paso}")
        st.caption("Los registros se gestionan mediante los formularios originales de cada módulo.")


def _barra_trabajo(pagina, autorizadas):
    if pagina == "Inicio":
        return
    a,b = st.columns(2)
    with a:
        if "Inicio" in autorizadas:
            _boton_ruta("Inicio", "← Centro de gestión", "_ps_top_home")
    with b:
        favorito = pagina in st.session_state["_ps_ws_favs"]
        st.button("Quitar de favoritos" if favorito else "Guardar en favoritos", key="_ps_top_fav", use_container_width=True, on_click=_favorito, args=(pagina,))
    _ayuda_contextual(pagina, autorizadas)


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
    for _k in ("login_timestamp", "ultima_actividad", "_ps_destino_pendiente", "_ps_workspace_owner"):
        st.session_state.pop(_k, None)
    # Estilos exclusivos del acceso; no afectan las pantallas autenticadas.
    st.markdown("""<style>
    [data-testid="stMainBlockContainer"], .main .block-container {
        padding-top: 1rem;
        padding-bottom: 1rem;
    }
    [data-testid="stMain"] [data-testid="stFormSubmitButton"] button {
        background: #c92335 !important;
        border-color: #c92335 !important;
        color: #fff !important;
    }
    [data-testid="stMain"] [data-testid="stFormSubmitButton"] button:hover {
        background: #a91d2d !important;
        border-color: #a91d2d !important;
    }
    </style>""", unsafe_allow_html=True)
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
    c = cfg()
    _autorizadas = set(permisos.paginas_para(st.session_state.usuario, c)) & set(PAGINAS_FUNCIONES)
except Exception as exc:
    _error_amigable(exc, "los permisos de acceso")
    st.stop()

_espacio_usuario()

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
        _registrar_visita(pagina, _autorizadas)
        if pagina == "Inicio":
            st.title("Centro de gestión")
        _barra_trabajo(pagina, _autorizadas)
        if pagina == "Inicio":
            _centro_gestion(_autorizadas)
        else:
            PAGINAS_FUNCIONES[pagina]()
        if pagina != "Inicio":
            _navegacion_agrupada(pagina, _autorizadas)
except Exception as exc:
    _error_amigable(exc, "la carga de la pantalla")

footer()
