"""Precios, búsqueda y cotización: un catálogo por sucursal y precio recalculado."""
import hashlib
import pandas as pd
import streamlit as st
from inventario.contexto import empresa_id, permiso
from inventario.catalogo import alcance, clave, editar_producto, precio_vigente, sucursales
from inventario.servicios import buscar_productos, cargar_inventario, coincidencias_codigo, refrescar_tabla
from inventario.ui.componentes import header
from inventario.utilidades import formato_soles, safe_text, exportar_excel


def _key(p):
    return hashlib.sha1(repr(clave(p)).encode()).hexdigest()[:16]


def tarjeta_precio(p):
    st.markdown(f'<div class="etiqueta"><h2>{safe_text(p["Producto"])}</h2>'
                f'<div class="precio">{safe_text(formato_soles(p["PrecioVenta"]))}</div>'
                f'<div>{safe_text(p.get("Descripcion",""))} · {safe_text(p.get("Unidad",""))}</div>'
                f'<small>{safe_text(p.get("CodigoBarras") or p.get("CodigoProducto"))}</small></div>',
                unsafe_allow_html=True)


def _editor(p):
    if not (permiso("importar") or permiso("configurar")):
        return
    v = hashlib.sha1(repr(p).encode()).hexdigest()[:12]
    with st.expander("Editar producto y precio"):
        with st.form(f"catalogo_ed_{v}"):
            n = st.text_input("Nombre y presentación", p["Producto"])
            cat = st.text_input("Categoría", p["Categoria"])
            precio = st.number_input("Precio de venta", min_value=0., value=float(p["PrecioVenta"]), step=.1, format="%.2f")
            costo = st.number_input("Costo unitario", min_value=0., value=max(0.,float(p["CostoUnitario"])), step=.1, format="%.2f")
            if st.form_submit_button("Guardar en catálogo oficial", type="primary", use_container_width=True):
                try:
                    editar_producto(p, {"Producto": n.strip(), "Categoria": cat.strip(), "PrecioVenta": precio, "CostoUnitario": costo})
                    st.session_state["catalogo_aviso"] = "Producto actualizado. El precio se refleja en consultas, cotizaciones y etiquetas."
                    st.rerun()
                except ValueError as exc:
                    st.error(str(exc))


def pantalla_precios():
    header("Consulta de precios", "Consulta o cotiza desde el catálogo oficial.")
    inv = cargar_inventario()
    sedes = sucursales(inv)
    if not sedes:
        st.info("No hay sucursales autorizadas.")
        return
    suc = st.selectbox("Sucursal", sedes, key="precio_sucursal_unica") if len(sedes)>1 else sedes[0]
    d = alcance(inv,suc)
    st.caption(f"{suc} · Catálogo oficial · {len(d):,} productos")
    if st.button("Actualizar catálogo", key="precio_actualizar"):
        refrescar_tabla("inventario", cargar_inventario)
        st.rerun()
    if st.session_state.get("catalogo_aviso"):
        st.success(st.session_state.pop("catalogo_aviso"))
    if d.empty:
        st.info("No hay productos en esta sucursal. Cárgalos en Importar datos.")
        if permiso("importar") and st.button("Ir a Importar datos"):
            st.session_state.pagina="Importar datos";st.rerun()
        if st.session_state.usuario.get("Rol","").upper()=="ADMIN" and st.button("Recuperar catálogo anterior"):
            st.session_state.pagina="Recuperar";st.rerun()
        return
    contexto = (empresa_id(), st.session_state.usuario.get("Usuario"), suc)
    if st.session_state.get("precio_contexto") != contexto:
        st.session_state.update(precio_contexto=contexto, precio_consulta="", precio_seleccion=None, precio_cotizacion={})
    carrito = st.session_state.precio_cotizacion
    with st.form("precio_busqueda_unica", clear_on_submit=True):
        q = st.text_input("Escanea o busca por nombre, SKU o barras", placeholder="Código o nombre del producto")
        if st.form_submit_button("Buscar precio", type="primary", use_container_width=True):
            st.session_state.precio_consulta = q.strip()
            st.session_state.precio_seleccion = None
    if st.checkbox("Usar cámara", key="precio_camara"):
        try:
            from streamlit_qrcode_scanner import qrcode_scanner
            code = qrcode_scanner(key="precio_unico_camara")
            if code and code != st.session_state.get("precio_cam_codigo"):
                st.session_state.update(precio_cam_codigo=code, precio_consulta=code, precio_seleccion=None)
                st.rerun()
        except Exception:
            st.info("Cámara no disponible. Puedes escribir el código o usar un lector físico.")
    q = st.session_state.precio_consulta
    if q:
        resultados = buscar_productos(q,d)
        if resultados.empty:
            st.warning(f"No encontramos «{q}».")
        elif len(resultados) == 1:
            st.session_state.precio_seleccion = clave(resultados.iloc[0])
        else:
            opciones = list(resultados.index)
            i = st.selectbox(f"{len(opciones)} coincidencias", opciones, format_func=lambda i: f"{resultados.loc[i,'Producto']} · {resultados.loc[i,'CodigoProducto'] or resultados.loc[i,'CodigoBarras']} · {formato_soles(resultados.loc[i,'PrecioVenta'])}", key="precio_coincidencias_"+hashlib.sha1(q.encode()).hexdigest()[:8])
            st.session_state.precio_seleccion = clave(resultados.loc[i])
    p = precio_vigente(d,st.session_state.precio_seleccion) if st.session_state.precio_seleccion else None
    if p:
        tarjeta_precio(p)
        with st.form("cotizar_producto_"+_key(p)):
            cant = st.number_input("Cantidad para cotizar", min_value=1, value=1, step=1)
            if st.form_submit_button("Agregar a cotización", use_container_width=True):
                k = clave(p)
                carrito[k] = carrito.get(k,0) + int(cant)
                st.rerun()
        _editor(p)
    st.divider()
    st.subheader("Cotización")
    if not carrito:
        st.caption("Agrega un producto para armar una cotización. No modifica el inventario.")
        return
    filas = []
    for k,n in list(carrito.items()):
        prod = precio_vigente(d,k)
        if not prod:
            st.warning(f"Producto {k[1]} ya no disponible en el catálogo.")
            if st.button("Quitar",key="cot_missing_"+hashlib.sha1(repr(k).encode()).hexdigest()):
                carrito.pop(k);st.rerun()
            continue
        a,b = st.columns([3,1])
        with a:
            st.write(f"**{prod['Producto']}** · {formato_soles(prod['PrecioVenta'])}")
            nuevo = st.number_input("Cantidad",min_value=1,value=int(n),step=1,key=f"cot_n_{_key(prod)}_{n}")
            if nuevo != n:
                carrito[k] = nuevo
                st.rerun()
        with b:
            if st.button("Quitar",key=f"cot_q_{_key(prod)}"):
                carrito.pop(k);st.rerun()
        filas.append({"Producto":prod["Producto"],"Código":prod["CodigoProducto"] or prod["CodigoBarras"],"Cantidad":n,
                      "Precio unitario":float(prod["PrecioVenta"]),"Subtotal":round(n*float(prod["PrecioVenta"]),2)})
    if filas:
        t = pd.DataFrame(filas)
        st.dataframe(t,hide_index=True,use_container_width=True)
        st.metric("Total cotizado",formato_soles(t["Subtotal"].sum()))
        st.download_button("Descargar cotización",exportar_excel({"Cotización":t}),file_name="cotizacion.xlsx",use_container_width=True)
    if st.button("Nueva cotización",use_container_width=True):
        carrito.clear();st.rerun()
