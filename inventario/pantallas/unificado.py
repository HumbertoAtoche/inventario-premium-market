"""Etiquetas, cambios, cierre y recuperación, conectados al backend oficial."""
from datetime import timedelta
import hashlib
import io
import json
import os
from pathlib import Path
import pandas as pd
import streamlit as st
from inventario.contexto import BASE_DIR, empresa_id, permiso, cfg
from inventario.catalogo import alcance, clave, historial_catalogo, importar_catalogo, revisar_cambio, sucursales
from inventario.nucleo import permisos, tiempo
from inventario.nucleo.esquemas import HEADERS_INVENTARIO
from inventario.servicios import (buscar_por_codigo, calcular_resumen, cargar_conteos, cargar_inventario, cargar_sesiones,
    conteos_vigentes, estado_cobertura, guardar_conteo, metricas_cobertura, obtener_sesion_abierta, universo_sesion,
    ultimo_conteo_producto, version_conteo, registrar_auditoria, coincidencias_codigo)
from inventario.ui.componentes import header
from inventario.utilidades import formato_soles, exportar_excel, limpiar_numero, limpiar_codigo


def _sede(inventario, key):
    opciones=sucursales(inventario)
    return st.selectbox("Sucursal", opciones,key=key) if opciones else None


def pantalla_etiquetas(generar_pdf):
    header("Etiquetas de góndola","Precios vigentes del catálogo oficial.")
    inv=cargar_inventario()
    suc=_sede(inv,"etiquetas_suc")
    if suc is None: return
    d=alcance(inv,suc)
    if d.empty:
        st.info("No hay productos.");return
    from inventario.servicios import buscar_productos
    q=st.text_input("Buscar por nombre, SKU o código",key="etiquetas_buscar")
    d=d if not q else buscar_productos(q,d)
    d=d[d["PrecioVenta"]>=0]
    opciones={i:f"{r.Producto} · {formato_soles(r.PrecioVenta)} · {r.CodigoBarras or r.CodigoProducto}" for i,r in d.iterrows()}
    todas=st.checkbox(f"Todas las etiquetas de esta selección ({len(d):,})")
    sel=list(opciones) if todas else st.multiselect("Productos",list(opciones),format_func=opciones.get,key="etiquetas_seleccion_"+hashlib.sha1((suc+"|"+q).encode()).hexdigest()[:10])
    barras=st.checkbox("Incluir código de barras",True)
    copias=st.number_input("Copias por producto",1,100,1)
    etiquetas=[(str(d.loc[i,"Producto"]),float(d.loc[i,"PrecioVenta"]),str(d.loc[i,"CodigoBarras"] or d.loc[i,"CodigoProducto"]),barras) for i in sel for _ in range(copias)]
    if etiquetas and st.checkbox(f"Preparar PDF de {len(etiquetas):,} etiquetas"):
        st.download_button("Descargar PDF (5 × 2 cm)",generar_pdf(etiquetas),file_name="etiquetas.pdf",mime="application/pdf",type="primary",use_container_width=True)


def pantalla_cambios(solo_ediciones=False):
    header("Productos modificados" if solo_ediciones else "Cambios de precio","Historial oficial del catálogo.")
    if not (permiso("importar") or permiso("configurar")):
        st.error("No tienes permiso.");return
    d=historial_catalogo()
    if solo_ediciones: d=d[d["Tipo"]=="EDICION"]
    filas=[]
    for _,r in d.iterrows():
        a,b=json.loads(r["Antes"]),json.loads(r["Despues"])
        if not solo_ediciones and a and a.get("PrecioVenta")==b.get("PrecioVenta") and a.get("CostoUnitario")==b.get("CostoUnitario"): continue
        filas.append({"Id":r["IdCambio"],"Fecha":r["FechaHora"],"Usuario":r["Usuario"],"Sucursal":r["Sucursal"],"Producto":r["Producto"],
                      "Código":r["CodigoBarras"] or r["CodigoProducto"],"Venta anterior":a.get("PrecioVenta"),"Venta actual":b.get("PrecioVenta"),
                      "Costo anterior":a.get("CostoUnitario"),"Costo actual":b.get("CostoUnitario"),"Nombre anterior":a.get("Producto"),
                      "Categoría anterior":a.get("Categoria"),"Categoría actual":b.get("Categoria"),"Revisado":r["Revisado"]})
    if not filas: st.info("No hay cambios registrados.");return
    t=pd.DataFrame(filas)
    if not st.checkbox("Incluir revisados"): t=t[t["Revisado"]!="SI"]
    if t.empty: st.success("Todos los cambios están revisados.");return
    st.dataframe(t.drop(columns="Id"),hide_index=True,use_container_width=True)
    sel=st.multiselect("Marcar como revisados",t["Id"].tolist(),format_func=lambda k:t.loc[t["Id"]==k,"Producto"].iloc[0])
    if st.button("Confirmar revisión",disabled=not sel):
        for k in sel: revisar_cambio(k)
        st.rerun()
    st.download_button("Exportar cambios (Excel)",exportar_excel({"Cambios":t.drop(columns="Id")}),file_name="cambios_catalogo.xlsx",use_container_width=True)


PLANTILLA_FACTURACION = ['NOMBRE PRODUCTO*', 'PRECIO DE VENTA*', 'CÓDIGO DE BARRAS(1)', 'PRECIO DE COMPRA', 'ALMACEN(2)', 'CONTROL STOCK(3)', 'CANTIDAD(4)', 'SKU(5)', 'UNIDAD MEDIDA(6)', 'TIPO IMPUESTO(7)', 'TIPO PRODUCTO(8)', 'CATEGORIA(9)', 'FECHA VENCIMIENTO(9)', 'GANANCIA DESEADA(10)', 'COD. DIGEMID(11)', 'PRECIO EMPAQUE DIGEMID(12)', 'UNIDAD MEDIDA-2(13)', 'CANTIDAD-2(14)', 'PRECIO DE VENTA-2(15)', 'UNIDAD MEDIDA-3(16)', 'CANTIDAD-3(17)', 'PRECIO DE VENTA-3(18)', 'SUBCATEGORÍA(19)', 'CÓDIGO SUNAT(20)', 'REFERENCIA(21)']


def detalle_cierre(sesion):
    dc=cargar_conteos()
    dc=conteos_vigentes(dc[dc["IdSesion"].astype(str)==str(sesion["IdSesion"])])
    dc=dc.copy()
    dc["Unidades buenas"]=dc["StockFisico"]-dc["Vencidos"]
    dc["Valor vencido"]=dc["Vencidos"]*dc["CostoUnitario"]
    return dc


def pantalla_cierre():
    header("Cierre de inventario","Resultados oficiales de la sesión seleccionada.")
    d=cargar_sesiones().sort_values("FechaInicio",ascending=False)
    if d.empty: st.info("No hay sesiones de inventario.");return
    ids=d["IdSesion"].astype(str).tolist()
    sid=st.selectbox("Sesión",ids,format_func=lambda k:f"{d.loc[d['IdSesion'].astype(str)==k,'NombreSesion'].iloc[0]} · {d.loc[d['IdSesion'].astype(str)==k,'Estado'].iloc[0]}")
    ses=d[d["IdSesion"].astype(str)==sid].iloc[0].to_dict()
    dc=detalle_cierre(ses); resumen=calcular_resumen(sid)
    m=metricas_cobertura(sid,ses["Sucursal"])
    st.caption(f"{ses['Sucursal']} · {ses['Estado']} · {m['contados']} de {m['total']} productos verificados. Los pendientes no son faltantes.")
    st.progress(m["cobertura"]/100 if m["total"] else 0)
    a,b,c=st.columns(3)
    a.metric("Faltantes a costo",formato_soles(resumen["ValorFaltantes"]))
    b.metric("Sobrantes a costo",formato_soles(resumen["ValorSobrantes"]))
    c.metric("Vencidos a costo",formato_soles(dc["Valor vencido"].sum()))
    compensar=st.checkbox("Compensar faltantes con sobrantes")
    desfase=max(0.,resumen["ValorFaltantes"]-(resumen["ValorSobrantes"] if compensar else 0))
    st.metric("Desfase",formato_soles(desfase))
    st.caption("El físico incluye unidades vencidas encontradas. No se consideran faltantes; se separan de las unidades aptas para venta.")
    if dc.empty: st.info("Todavía no hay conteos.");return
    cols=["CodigoBarras","CodigoProducto","Producto","StockSistema","StockFisico","Vencidos","Unidades buenas","Diferencia","ValorFaltante","ValorSobrante","Valor vencido","FechaVencimiento"]
    st.dataframe(dc[cols],hide_index=True,use_container_width=True)
    pendientes=estado_cobertura(sid,ses["Sucursal"])
    with st.expander("Distribución referencial del desfase"):
        nombres=st.text_area("Personas a incluir (una por línea)",key="distribucion_cierre")
        trabajadores=list(dict.fromkeys(n.strip() for n in nombres.splitlines() if n.strip()))
        reparto=pd.DataFrame({"Persona":trabajadores,"Importe referencial": [round(desfase/len(trabajadores),2)]*len(trabajadores) if trabajadores else []})
        if trabajadores: st.dataframe(reparto,hide_index=True,use_container_width=True)
        st.caption("Esta simulación no autoriza ningún descuento de planilla.")
    st.download_button("Descargar cierre (Excel)",exportar_excel({"Resumen":pd.DataFrame([resumen]),"Detalle":dc[cols],"Cobertura":pendientes,"Distribución referencial":reparto}),file_name=f"cierre_{sid}.xlsx",use_container_width=True)
    # Para el sistema de facturación, solo productos verificados; no se inventan ceros.
    inv=universo_sesion(sid,ses["Sucursal"])
    precio=alcance(cargar_inventario(),ses["Sucursal"])
    filas=[]
    for _,r in dc.iterrows():
        p=buscar_por_codigo(r["CodigoBarras"] or r["CodigoProducto"],precio) or buscar_por_codigo(r["CodigoBarras"] or r["CodigoProducto"],inv) or {}
        filas.append({"NOMBRE PRODUCTO*":r["Producto"],"PRECIO DE VENTA*":p.get("PrecioVenta",""),"CÓDIGO DE BARRAS(1)":r["CodigoBarras"],
                      "PRECIO DE COMPRA":r["CostoUnitario"],"CONTROL STOCK(3)":"si","CANTIDAD(4)":r["Unidades buenas"],"SKU(5)":r["CodigoProducto"],
                      "CATEGORIA(9)":r["Categoria"],"FECHA VENCIMIENTO(9)":str(r["FechaVencimiento"]).replace("-","/")})
    st.caption("Plantilla de facturación: verifica los campos que el catálogo oficial no almacena (impuestos, subcategoría y equivalencias) antes de importar al sistema externo.")
    st.download_button("Descargar plantilla de stock verificado",exportar_excel({"Campos":pd.DataFrame(filas, columns=PLANTILLA_FACTURACION).fillna("")}),file_name=f"stock_verificado_{sid}.xlsx",use_container_width=True)
    if ses["Estado"]=="ABIERTA" and permiso("sesiones") and st.button("Gestionar cierre de sesión",type="primary"):
        st.session_state.update(inventario_sesion_activa=sid,pagina="Sesión");st.rerun()


def _legacy_catalogo(data,suc):
    filas=[]
    for k,v in data.get("productos",{}).items():
        e=data.get("extras",{}).get(k,{})
        f=e.get("fila",{})
        row=dict.fromkeys(HEADERS_INVENTARIO,"")
        row.update(CodigoBarras=k if k.casefold()!=str(e.get("sku","")).casefold() else "",
                   CodigoProducto=e.get("sku") or k,Producto=str(v[0]),PrecioVenta=float(v[1]),
                   Categoria=e.get("categoria",""),Sucursal=suc,StockSistema=limpiar_numero(f.get("STOCK",0)),
                   CostoUnitario=limpiar_numero(f.get("PRECIO COMPRA",0)),Unidad="UND",Estado="ACTIVO",StockMinimo=0)
        filas.append(row)
    return pd.DataFrame(filas,columns=HEADERS_INVENTARIO)


def _legacy_conteos(data):
    tot={}
    for k,n,*resto in data.get("hist",[]):
        vencido,fecha,retiradas=resto+[False,"",0][len(resto):]
        n,retiradas=float(n),float(retiradas)
        if n<0 or retiradas<0: raise ValueError("Cantidad antigua negativa.")
        r=tot.setdefault(str(k),[0.,0.,""])
        r[0]+=n+retiradas;r[1]+=n if vencido else retiradas
        if fecha and not vencido:
            r[2]=min((v for v in (r[2],str(fecha)) if v),default="")
    return pd.DataFrame([{"Código":k,"Total":v[0],"Vencidos":v[1],"Vence":v[2]} for k,v in tot.items()])


def pantalla_recuperar():
    header("Recuperar registros anteriores","Migración controlada, sin mezclar inventarios ni duplicar registros.")
    if permisos.rol_de(st.session_state.usuario)!="ADMIN":
        st.error("Solo el administrador puede recuperar información histórica.");return
    st.caption("La versión anterior guardaba lista y lecturas en archivos JSON locales. Esta pantalla no borra esos archivos ni los importa automáticamente.")
    ruta=Path(BASE_DIR)/("lista_"+hashlib.sha1(str(empresa_id()).encode()).hexdigest()[:16]+".json")
    cargado=st.file_uploader("Catálogo anterior (lista_*.json)",type="json",key="legacy_catalogo")
    data=None
    try:
        if cargado: data=json.loads(cargado.getvalue())
        elif ruta.is_file(): data=json.loads(ruta.read_text(encoding="utf-8"))
        if data and "productos" in data:
            st.download_button("Respaldar catálogo e historial anterior",json.dumps(data,ensure_ascii=False).encode(),file_name="catalogo_anterior.json")
            suc=_sede(cargar_inventario(),"legacy_sucursal")
            if suc:
                out=_legacy_catalogo(data,suc)
                st.dataframe(out.head(20),hide_index=True,use_container_width=True)
                st.caption(f"{len(out)} productos. Solo se agregarán códigos nuevos; los precios existentes no se sobrescriben.")
                if st.checkbox("Confirmo la sucursal y revisé el catálogo antiguo") and st.button("Importar solo nuevos"):
                    st.success(str(importar_catalogo(out,"agregar_nuevos")))
    except Exception as exc: st.error(f"No se pudo leer o importar el catálogo: {exc}")
    st.divider()
    f=st.file_uploader("Lecturas anteriores (escaner_*.json)",type="json",key="legacy_conteos")
    if not f and data:
        # Exponer únicamente archivos referenciados por el catálogo de esta empresa, no los de otros negocios.
        nombres=[n for n in data.get("conteos",[]) if isinstance(n,str) and Path(n).name==n and n.startswith("escaner_") and n.endswith(".json") and (Path(BASE_DIR)/n).is_file()]
        if nombres:
            n=st.selectbox("Archivo antiguo disponible",[""]+nombres)
            if n:
                raw=(Path(BASE_DIR)/n).read_bytes()
                st.download_button("Respaldar lecturas",raw,file_name=n)
                f=io.BytesIO(raw)
    if f:
        try:
            t=_legacy_conteos(json.loads(f.getvalue()))
            st.dataframe(t,hide_index=True,use_container_width=True)
            st.download_button("Descargar lecturas consolidadas",t.to_csv(index=False).encode("utf-8-sig"),file_name="lecturas_anteriores.csv")
            st.warning("Revisa el conteo original y la sesión antes de migrar. No se importan productos ya contados: así se evita sumar dos veces.")
            ses=obtener_sesion_abierta()
            if not ses: st.info("Abre una sesión oficial para migrar las lecturas.");return
            if st.session_state.get("zona_activa"): st.info("Sal de la zona para recuperar conteos generales.");return
            st.caption(f"Destino: {ses['NombreSesion']} · {ses['Sucursal']}")
            inv=universo_sesion(ses["IdSesion"],ses["Sucursal"])
            if st.checkbox("Confirmo que estas lecturas pertenecen a esta sesión y sucursal") and st.button("Migrar lecturas sin duplicar",type="primary"):
                ok,errores=0,[]
                for r in t.to_dict("records"):
                    p=buscar_por_codigo(r["Código"],inv)
                    if not p or ultimo_conteo_producto(ses["IdSesion"],p) is not None:
                        errores.append(f"{r['Código']}: no encontrado, ambiguo o ya contado");continue
                    try:
                        guardar_conteo(ses,st.session_state.usuario,p,r["Total"],"Migración legado","Recuperación de lecturas antiguas",False,
                                       vencidos=r["Vencidos"],vence=r["Vence"],esperado="")
                        ok+=1
                    except Exception as exc: errores.append(f"{r['Código']}: {exc}")
                st.success(f"{ok} productos migrados a la sesión oficial.")
                if errores: st.warning("Omitidos: "+"; ".join(errores[:30]))
        except Exception as exc: st.error(f"Archivo antiguo inválido: {exc}")
