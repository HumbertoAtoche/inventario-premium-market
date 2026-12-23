"""Sesiones, zonas, escáner y conteo por producto."""
import streamlit as st
import pandas as pd
from inventario.nucleo import tiempo
from inventario.catalogo import sucursales
from inventario.servicios import finalizar_sesion, universo_sesion, coincidencias_codigo, cantidades_conteo, version_conteo, refrescar_tabla, cargar_sesiones, clave_producto
from inventario.constantes import HOJA_ZONAS
from inventario.contexto import cfg, hoja_control
from inventario.nucleo import permisos
from inventario.nucleo.esquemas import HEADERS_ZONAS
from inventario.servicios import buscar_por_codigo, buscar_productos, calcular_resumen, cargar_conteos, cargar_conteos_zona, cargar_inventario, cargar_usuarios, cargar_zonas, cerrar_sesion, contar_productos_sesion, conteo_ciego_usuario, crear_sesion, crear_zonas_iniciales, es_diferencia_critica, guardar_conteo, guardar_conteo_zona, guardar_resumen, guardar_zona_estado, metricas_cobertura, obtener_sesion_abierta, pendientes_anteriores, registrar_no_localizado, solicitar_reconteo, solicitud_pendiente, ultimo_conteo_producto, ultimo_conteo_zona, zona_usuario, zonas_sesion
from inventario.ui.componentes import badge, header, kpi, ui_seccion
from inventario.utilidades import exportar_excel, formato_soles, limpiar_codigo, limpiar_numero, mostrar_error_google, safe_text, sonido_confirmacion


def pantalla_zonas():
    header("Zonas de inventario", "Asigna góndolas y áreas sin registrar productos previamente")
    sesion = obtener_sesion_abierta()
    if not sesion:
        st.info("Abre una sesión de inventario para gestionar zonas.")
        return
    usuario = st.session_state.usuario
    admin = permisos.es_supervision(usuario)
    d = zonas_sesion(sesion["IdSesion"])
    if d.empty:
        st.info("Esta sesión todavía no tiene zonas configuradas. Puede seguir usándose el inventario general.")
        if admin and st.button(f"Crear las {len(cfg().zonas)} zonas de {cfg().nombre}", type="primary"):
            crear_zonas_iniciales(sesion)
            st.rerun()
        return
    d["Conteos"] = 0
    cz = cargar_conteos_zona()
    cz = cz[cz["IdSesion"].astype(str) == str(sesion["IdSesion"])]
    if not cz.empty:
        cz = cz.drop_duplicates(["Zona", "CodigoBarras", "CodigoProducto"], keep="last")
        d["Conteos"] = d["Zona"].map(cz.groupby("Zona").size()).fillna(0).astype(int)
    st.dataframe(d[["Zona","Responsable","Estado","Conteos","FechaInicio","FechaFin"]], hide_index=True, use_container_width=True)
    st.caption("Las zonas finalizadas quedan bloqueadas. El avance global se mide por productos únicos; no se inventa un porcentaje por zona.")
    if admin:
        with st.expander("Administrar zonas y responsables", expanded=True):
            usuarios = cargar_usuarios()
            nombres = [str(u) for u in usuarios["Usuario"].tolist()] if not usuarios.empty else []
            zona = st.selectbox("Zona", d["Zona"].tolist(), key="adm_zona")
            actual = d[d["Zona"] == zona].iloc[-1]
            resp = st.selectbox("Responsable", [""] + nombres, index=([""]+nombres).index(actual["Responsable"]) if actual["Responsable"] in nombres else 0)
            estado = st.selectbox("Estado", ["PENDIENTE", "EN PROCESO", "FINALIZADA"], index=["PENDIENTE", "EN PROCESO", "FINALIZADA"].index(actual["Estado"]) if actual["Estado"] in ["PENDIENTE", "EN PROCESO", "FINALIZADA"] else 0)
            if st.button("Guardar asignación / estado", type="primary"):
                guardar_zona_estado(sesion["IdSesion"], zona, resp, estado, usuario["Usuario"])
                st.rerun()
            nueva = st.text_input("Agregar otra zona (opcional)")
            if st.button("Agregar zona") and nueva.strip():
                if nueva.strip().casefold() in d["Zona"].astype(str).str.casefold().tolist():
                    st.warning("La zona ya existe.")
                else:
                    hoja_control(HOJA_ZONAS, HEADERS_ZONAS).append_row([sesion["IdSesion"], nueva.strip(), "", "PENDIENTE", "", "", usuario["Usuario"]], value_input_option="RAW")
                    cargar_zonas.clear()
                    st.rerun()
    mias = d[(d["Responsable"].astype(str).str.casefold() == str(usuario["Usuario"]).casefold()) | admin]
    if not mias.empty:
        st.subheader("Mis zonas")
        zona_elegida = st.selectbox("Selecciona la zona de conteo", ["— Sin zona (inventario general) —"] + mias[mias["Estado"] != "FINALIZADA"]["Zona"].tolist())
        if st.button("Trabajar en esta zona", type="primary"):
            if not zona_elegida.startswith("—"):
                rz = d[d["Zona"] == zona_elegida].iloc[-1]
                if rz["Estado"] == "PENDIENTE":
                    guardar_zona_estado(sesion["IdSesion"], zona_elegida, rz["Responsable"], "EN PROCESO", usuario["Usuario"])
            st.session_state.zona_activa = "" if zona_elegida.startswith("—") else zona_elegida
            st.session_state.producto_pendiente = None
            st.session_state.pagina = "Inventario"
            st.rerun()
        zfinal = st.selectbox("Finalizar una de mis zonas", ["—"] + mias[mias["Estado"] != "FINALIZADA"]["Zona"].tolist())
        if zfinal != "—" and st.checkbox("Confirmo que terminé de revisar esta zona") and st.button("Finalizar zona"):
            r = d[d["Zona"] == zfinal].iloc[-1]
            guardar_zona_estado(sesion["IdSesion"], zfinal, r["Responsable"], "FINALIZADA", usuario["Usuario"])
            if st.session_state.get("zona_activa") == zfinal:
                st.session_state.zona_activa = ""
            st.rerun()


def selector_sesion():
    d = cargar_sesiones()
    abiertas = d[d["Estado"].str.upper() == "ABIERTA"]
    if abiertas.empty:
        return None
    ids = abiertas["IdSesion"].astype(str).tolist()
    actual = str(st.session_state.get("inventario_sesion_activa", ids[-1]))
    elegido = st.selectbox("Sesión activa", ids, index=ids.index(actual) if actual in ids else len(ids)-1,
                            format_func=lambda k: f"{abiertas.loc[abiertas['IdSesion'].astype(str)==k,'NombreSesion'].iloc[0]} · {abiertas.loc[abiertas['IdSesion'].astype(str)==k,'Sucursal'].iloc[0]}", key="elegir_sesion_"+st.session_state.pagina) if len(ids)>1 else ids[0]
    if elegido != st.session_state.get("inventario_sesion_activa"):
        st.session_state.update(inventario_sesion_activa=elegido, zona_activa="", producto_pendiente=None, codigo_pendiente="", reconteo_activo=False)
    return obtener_sesion_abierta()


def pantalla_sesion():
    header("Sesiones de inventario", "Abre, controla y cierra jornadas de conteo")
    usuario = st.session_state.usuario
    sesion = selector_sesion()

    if sesion:
        st.markdown(
            f"<div class='card'><b>🟢 Sesión activa</b><br><br><b>{safe_text(sesion['NombreSesion'])}</b><br>" \
            f"ID: {safe_text(sesion['IdSesion'])}<br>Sucursal: {safe_text(sesion['Sucursal'])}<br>" \
            f"Inicio: {safe_text(sesion['FechaInicio'])}<br>{badge('ABIERTA')}</div>",
            unsafe_allow_html=True,
        )
        conteos = cargar_conteos()
        total = contar_productos_sesion(conteos, sesion["IdSesion"])
        c1, c2 = st.columns(2)
        with c1: kpi("Productos contados", f"{total:,}", "en esta sesión")
        with c2:
            resumen = calcular_resumen(sesion["IdSesion"])
            kpi("Desfase neto", formato_soles(resumen["DesfaseNeto"]), "faltantes - sobrantes")

        m = metricas_cobertura(sesion["IdSesion"], sesion["Sucursal"])
        st.progress(m["cobertura"] / 100, text=f"Cobertura {m['cobertura']:.1f}% · {m['contados']:,}/{m['total']:,} verificados")
        a, b, c = st.columns(3)
        with a: kpi("Pendientes", f"{m['pendientes']:,}", "sin conteo físico")
        with b: kpi("Ceros verificados", f"{m['ceros']:,}", "comprobados")
        with c: kpi("Exactitud", f"{m['exactitud']:.1f}%", "de los contados")
        if m["pendientes"]:
            st.warning(f"Se puede cerrar parcialmente, pero {m['pendientes']:,} productos quedarán pendientes, no como faltantes.")
        observacion_cierre = st.text_area("Observación de cierre", placeholder="Motivo del cierre parcial", key=f"obs_cierre_{sesion['IdSesion']}")
        confirmar_cierre = st.checkbox("Confirmo el cierre y el registro de los productos pendientes", key=f"confirmar_cierre_{sesion['IdSesion']}")
        a1, a2 = st.columns(2)
        with a1:
            if st.button("📷 Continuar inventario", use_container_width=True):
                st.session_state.pagina = "Inventario"
                st.rerun()
        with a2:
            if st.button("🔒 Cerrar sesión", use_container_width=True, disabled=not confirmar_cierre):
                if m["pendientes"] and not observacion_cierre.strip():
                    st.error("Para un cierre parcial debes indicar el motivo.")
                else:
                    try:
                        finalizar_sesion(sesion, observacion_cierre)
                        st.success("Sesión cerrada; pendientes conservados en el universo de la sesión.")
                        st.rerun()
                    except Exception as exc:
                        mostrar_error_google(exc, "cierre de sesión")
    else:
        st.markdown("<div class='card'><b>ℹ️ No hay una sesión abierta.</b><br>Crea una para comenzar el conteo físico.</div>", unsafe_allow_html=True)
        with st.form("crear_sesion"):
            nombre = st.text_input("Nombre de la sesión", placeholder="Ej. Inventario general septiembre")
            c1, c2 = st.columns(2)
            sedes = sucursales()
            sucursal = c1.selectbox("Sucursal", sedes) if sedes else ""
            observacion = c2.text_input("Observación", placeholder="Opcional")
            crear = st.form_submit_button("➕ Crear sesión", use_container_width=True)
            if crear:
                if not nombre.strip() or not sucursal.strip():
                    st.error("Ingresa nombre de sesión y sucursal.")
                else:
                    try:
                        crear_sesion(nombre, sucursal, usuario, observacion)
                        st.success("Sesión creada correctamente.")
                        st.rerun()
                    except Exception as exc:
                        mostrar_error_google(exc, "creación de sesión")


def pantalla_scanner(sesion=None):
    header("Contar productos", "Escanea un código con lector físico o escribe el nombre.")
    with st.form("form_codigo_manual", clear_on_submit=True):
        codigo = st.text_input("Código o nombre", placeholder="Escanea o escribe y pulsa Enter")
        buscar = st.form_submit_button("Buscar producto", type="primary", use_container_width=True)
    if buscar and codigo.strip():
        st.session_state.codigo_pendiente = codigo.strip()
        st.session_state.metodo_entrada = "Lector / código"
        st.rerun()
    if st.checkbox("Usar cámara del celular", key="conteo_camara"):
        try:
            from streamlit_qrcode_scanner import qrcode_scanner
            codigo = qrcode_scanner(key="premium_barcode_scanner")
            if codigo and codigo != st.session_state.get("ultimo_codigo_scan"):
                st.session_state.update(ultimo_codigo_scan=codigo, codigo_pendiente=codigo, metodo_entrada="Cámara")
                st.rerun()
        except Exception:
            st.info("Cámara no disponible. Puedes utilizar el lector o el buscador.")
    if sesion:
        conteos = cargar_conteos()
        propios = conteos[conteos["IdSesion"].astype(str) == str(sesion["IdSesion"])].tail(5).iloc[::-1]
        if not propios.empty:
            st.subheader("Últimos registros de esta sesión")
            cols = ["Producto","MetodoConteo","FechaHora","NombreUsuario"]
            if not conteo_ciego_usuario(st.session_state.usuario):
                cols += ["StockFisico","Vencidos"]
            st.dataframe(propios[cols], hide_index=True, use_container_width=True)


def pantalla_producto(producto, sesion):
    codigo = limpiar_codigo(producto.get("CodigoBarras","")) or limpiar_codigo(producto.get("CodigoProducto",""))
    u = st.session_state.usuario
    zona = st.session_state.get("zona_activa","")
    if zona and zona_usuario(sesion,u) is None:
        st.error("Selecciona una zona asignada y abierta.")
        if st.button("Ir a Zonas"):
            st.session_state.pagina="Zonas";st.rerun()
        return
    previo = ultimo_conteo_zona(sesion["IdSesion"],zona,producto) if zona else ultimo_conteo_producto(sesion["IdSesion"],producto)
    ciego = conteo_ciego_usuario(u)
    if not zona and previo and previo.get("MetodoConteo")=="Por zonas":
        st.warning("Este producto se está contando por zonas. Selecciona la zona correspondiente para sumar o corregir.")
        if st.button("Seleccionar zona",key="seleccionar_zona_producto"):
            st.session_state.pagina="Zonas";st.rerun()
        if st.button("Volver a buscar",key="volver_zona_producto"):
            st.session_state.update(producto_pendiente=None,codigo_pendiente="");st.rerun()
        return
    st.markdown(f'<div class="product-card"><div class="product-name">{safe_text(producto["Producto"])}</div>'
                f'<div class="product-meta">{safe_text(codigo)} · {safe_text(producto["Sucursal"])} · {safe_text(zona or "General")}</div></div>',unsafe_allow_html=True)
    if previo:
        st.warning("Este producto ya fue contado en esta zona." if zona else "Este producto ya fue contado en esta sesión.")
        if not ciego:
            st.caption(f"Última cantidad: {previo['StockFisico']:g} · {previo.get('Vencidos',0):g} vencidas · {previo['NombreUsuario']}")
    if not ciego:
        st.caption(f"Stock del sistema al iniciar la sesión: {limpiar_numero(producto['StockSistema']):g}")
    import hashlib
    token = hashlib.sha1(repr((sesion['IdSesion'],zona,codigo,version_conteo(previo))).encode()).hexdigest()[:16]
    with st.form("conteo_unificado_"+token):
        modo = st.radio("¿Cómo registrar?",["reemplazar","sumar"],format_func=lambda m:"Reemplazar (reconteo)" if m=="reemplazar" else "Sumar unidades adicionales",horizontal=True) if previo else "reemplazar"
        fisico = st.number_input("Cantidad total encontrada" if not previo else "Cantidad a registrar",min_value=0.,value=1.,step=1.)
        vencidos = st.number_input("De esa cantidad, unidades vencidas",min_value=0.,value=0.,step=1.)
        vence = st.date_input("Vencimiento más próximo de las unidades buenas (opcional)",value=None,format="DD/MM/YYYY")
        motivo = st.text_input("Motivo de la corrección" if previo else "Observación (opcional)")
        confirmado = st.checkbox("Verifiqué físicamente las cantidades indicadas.")
        enviar = st.form_submit_button("Guardar conteo",type="primary",use_container_width=True)
    if enviar:
        if not confirmado:
            st.error("Confirma la verificación física antes de guardar.")
        elif previo and not motivo.strip():
            st.error("Indica el motivo de la corrección o suma.")
        else:
            try:
                # El formulario y ambos dispositivos escriben el mismo registro oficial.
                fn = guardar_conteo_zona if zona else guardar_conteo
                fn(sesion,u,producto,fisico,st.session_state.get("metodo_entrada","Búsqueda manual"),motivo,bool(previo),
                   vencidos=vencidos,vence=vence,modo=modo,esperado=version_conteo(previo))
                st.session_state.update(producto_pendiente=None,codigo_pendiente="",ultimo_codigo_scan="",reconteo_activo=False,conteo_aviso="Conteo guardado en la sesión oficial.")
                st.rerun()
            except ValueError as exc:
                st.error(str(exc))
            except Exception as exc:
                mostrar_error_google(exc,"guardar conteo")
    if not previo:
        with st.expander("No encontré físicamente este producto"):
            motivo_nl=st.text_input("Dónde se buscó / motivo",key="nl_"+token)
            if st.button("Registrar no localizado",key="nl_btn_"+token):
                try:
                    registrar_no_localizado(sesion,producto,motivo_nl)
                    st.session_state.update(producto_pendiente=None,codigo_pendiente="")
                    st.rerun()
                except Exception as exc:
                    st.error(str(exc))
    if st.button("Volver a buscar",use_container_width=True):
        st.session_state.update(producto_pendiente=None,codigo_pendiente="",reconteo_activo=False,ultimo_codigo_scan="")
        st.rerun()


def pantalla_inventario():
    sesion = selector_sesion()
    if not sesion:
        header("Inventario físico", "Primero debes abrir una sesión")
        st.warning("No hay sesión abierta para tus sucursales.")
        if permisos.tiene(st.session_state.usuario,"sesiones") and st.button("Abrir sesión", type="primary"):
            st.session_state.pagina="Sesión";st.rerun()
        return
    m = metricas_cobertura(sesion["IdSesion"],sesion["Sucursal"])
    st.caption(f"{sesion['NombreSesion']} · {sesion['Sucursal']} · {st.session_state.get('zona_activa') or 'General'}")
    st.progress(min(1,m["cobertura"]/100),text=f"{m['contados']:,}/{m['total']:,} productos · {m['cobertura']:.1f}%")
    if st.session_state.pop("conteo_aviso",None):
        st.success("Conteo guardado en la sesión oficial.")
    if st.button("Seleccionar zona",key="conteo_zona"):
        st.session_state.pagina="Zonas";st.rerun()
    inv = universo_sesion(sesion["IdSesion"],sesion["Sucursal"])
    pendiente = st.session_state.get("producto_pendiente")
    if pendiente:
        match = inv[clave_producto(inv) == clave_producto(pd.DataFrame([pendiente])).iloc[0]]
        if len(match)==1:
            pantalla_producto(match.iloc[0].to_dict(),sesion);return
        st.session_state.producto_pendiente=None
        st.warning("El producto no corresponde a esta sesión.")
    q = st.session_state.get("codigo_pendiente","")
    if q:
        resultados=buscar_productos(q,inv)
        if resultados.empty:
            st.warning(f"No encontramos «{q}» en el catálogo congelado de esta sesión.")
        elif len(resultados)==1:
            st.session_state.producto_pendiente=resultados.iloc[0].to_dict()
            st.rerun()
        else:
            sel=st.selectbox("Selecciona el producto",list(resultados.index),format_func=lambda i:f"{resultados.loc[i,'Producto']} · {resultados.loc[i,'CodigoBarras'] or resultados.loc[i,'CodigoProducto']}")
            if st.button("Contar producto",type="primary"):
                st.session_state.update(producto_pendiente=resultados.loc[sel].to_dict(),metodo_entrada="Búsqueda manual")
                st.rerun()
        if st.button("Nueva búsqueda"):
            st.session_state.update(codigo_pendiente="",ultimo_codigo_scan="");st.rerun()
        return
    pantalla_scanner(sesion)
    with st.expander("Pendientes del inventario anterior"):
        previos=pendientes_anteriores(sesion)
        if previos.empty: st.caption("No hay pendientes históricos aplicables.")
        else: st.dataframe(previos[["Producto","CodigoProducto","CodigoBarras","EstadoVerificacion"]],hide_index=True,use_container_width=True)
