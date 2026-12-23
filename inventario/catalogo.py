"""Catálogo único: identidad por sucursal y código, precios vigentes y cambios auditados."""
import json
import math
from uuid import uuid4
import pandas as pd
import streamlit as st
from inventario.contexto import backend, datos, tabla, cfg, permiso
from inventario.nucleo import permisos
from inventario.nucleo.esquemas import HEADERS_INVENTARIO, HEADERS_CAMBIOS_CATALOGO
from inventario.nucleo.importadores import escribir_productos
from inventario.servicios import cargar_inventario, cargar_sesiones, refrescar_tabla, registrar_auditoria, clave_producto, coincidencias_codigo
from inventario.utilidades import ahora, limpiar_codigo, limpiar_numero


def sucursales(disponibles=None):
    inv = cargar_inventario() if disponibles is None else disponibles
    permitidas = permisos.sucursales_usuario(st.session_state.get("usuario"))
    nombres = list(dict.fromkeys([str(s).strip() for s in inv["Sucursal"] if str(s).strip()] + list(cfg().sucursales or [])))
    if permitidas is not None:
        nombres = [s for s in nombres if s.casefold() in {x.casefold() for x in permitidas}]
    return nombres


def clave(p):
    return (str(p.get("Sucursal", "")).strip().casefold(),
            (limpiar_codigo(p.get("CodigoBarras", "")) or limpiar_codigo(p.get("CodigoProducto", "")) or str(p.get("Producto",""))).casefold())


def alcance(inv, sucursal):
    return inv[inv["Sucursal"].str.strip().str.casefold() == str(sucursal).strip().casefold()].copy()


def precio_vigente(inv, llave):
    encontrados = inv[inv.apply(clave, axis=1).map(lambda x: x == llave)] if not inv.empty else inv
    return encontrados.iloc[0].to_dict() if len(encontrados) == 1 else None


def _campos(p):
    return {c: p.get(c, "") for c in ("CodigoBarras", "CodigoProducto", "Producto", "Categoria", "CostoUnitario", "PrecioVenta")}


def _cambios(antes, despues):
    a, d = _campos(antes), _campos(despues)
    if antes:
        for c in ("CostoUnitario", "PrecioVenta"):
            a[c], d[c] = limpiar_numero(a[c]), limpiar_numero(d[c])
    return a, d


def fila_historial(antes, despues, tipo):
    if not despues:
        return
    a, d = _cambios(antes, despues)
    if antes and a == d:
        return
    u = st.session_state.usuario
    fila = [str(uuid4()), ahora(), u.get("Usuario",""), despues.get("Sucursal",""),
            despues.get("CodigoBarras",""), despues.get("CodigoProducto",""), despues.get("Producto",""),
            json.dumps(a if antes else {}, ensure_ascii=False, default=str), json.dumps(d, ensure_ascii=False, default=str),
            tipo, "NO", "", ""]
    return fila

def guardar_historial(antes, despues, tipo):
    fila = fila_historial(antes, despues, tipo)
    if fila:
        tabla("cambios_catalogo").append_row(fila, value_input_option="RAW")


def historial_catalogo():
    rows = tabla("cambios_catalogo").get_all_records()
    return permisos.filtrar_sucursales(pd.DataFrame(rows, columns=HEADERS_CAMBIOS_CATALOGO), st.session_state.usuario)


def revisar_cambio(id_cambio):
    if not (permiso("importar") or permiso("configurar")):
        raise ValueError("No tienes permiso para revisar cambios.")
    with backend()._cerrojo:
        t = tabla("cambios_catalogo")
        scope = historial_catalogo()
        if id_cambio not in scope["IdCambio"].tolist():
            raise ValueError("Cambio fuera de tu alcance.")
        for i, r in enumerate(t.get_all_values()[1:], 2):
            if r[0] == id_cambio:
                t.update(f"K{i}:M{i}", [["SI", st.session_state.usuario["Usuario"], ahora()]], value_input_option="RAW")
                return


def editar_producto(original, cambios):
    if not (permiso("importar") or permiso("configurar")):
        raise ValueError("No tienes permiso para editar productos.")
    if set(cambios) - {"Producto", "Categoria", "PrecioVenta", "CostoUnitario"}:
        raise ValueError("Para mantener la identidad del inventario, no se modifican códigos desde esta pantalla.")
    if not str(cambios.get("Producto", original.get("Producto",""))).strip():
        raise ValueError("El nombre es obligatorio.")
    for c in ("PrecioVenta", "CostoUnitario"):
        if c in cambios and (not math.isfinite(float(cambios[c])) or float(cambios[c]) < 0):
            raise ValueError("Precio y costo deben ser números positivos o cero.")
    with backend()._cerrojo:
        refrescar_tabla("inventario", cargar_inventario)
        previo = precio_vigente(cargar_inventario(), clave(original))
        if previo is None or _campos(previo) != _campos(original):
            raise ValueError("El producto cambió o no tienes acceso. Vuelve a consultarlo.")
        t = tabla("inventario")
        grid = t.get_all_values()
        h = grid[0]
        match = [i for i, r in enumerate(grid[1:], 2) if clave(dict(zip(h,r))) == clave(previo)]
        if len(match) != 1:
            raise ValueError("Código duplicado en la sucursal.")
        nuevo = {**previo, **cambios}
        if _campos(previo) == _campos(nuevo):
            return
        fila = list(grid[match[0]-1]) + [""] * max(0, len(h)-len(grid[match[0]-1]))
        for c,v in cambios.items():
            fila[h.index(c)] = v
        t.update(f"A{match[0]}", [fila], value_input_option="RAW")
        cargar_inventario.clear()
        guardar_historial(previo, nuevo, "EDICION")
        registrar_auditoria("EDITAR_PRODUCTO", f"{nuevo['Sucursal']} · {nuevo['Producto']}")


def importar_catalogo(out, modo):
    if not permiso("importar"):
        raise ValueError("No tienes permiso para importar.")
    usuario = st.session_state.usuario
    out = out.copy()
    if out.apply(clave,axis=1).duplicated().any():
        raise ValueError("Hay códigos duplicados en el archivo para la misma sucursal.")
    for c in ("PrecioVenta","CostoUnitario","StockSistema","StockMinimo"):
        v = pd.to_numeric(out[c],errors="coerce")
        if v.isna().any() or not v.map(math.isfinite).all() or (c!="StockSistema" and (v<0).any()):
            raise ValueError(f"Hay valores inválidos en {c}.")
    scoped = permisos.filtrar_sucursales(out, usuario)
    if len(scoped) != len(out):
        raise ValueError("El archivo contiene sucursales que no tienes autorizadas.")
    if modo == "reemplazar" and permisos.rol_de(usuario) != "ADMIN":
        raise ValueError("Solo un administrador puede reemplazar todo el catálogo.")
    with backend()._cerrojo:
        refrescar_tabla("inventario", cargar_inventario)
        before = cargar_inventario()
        if modo == "reemplazar":
            refrescar_tabla("sesiones", cargar_sesiones)
            if (cargar_sesiones()["Estado"].str.upper() == "ABIERTA").any():
                raise ValueError("Cierra las sesiones activas antes de reemplazar el catálogo.")
        # Los dos identificadores deben apuntar a un único producto en cada sucursal.
        def mapa(df):
            result = {}
            for p in df.to_dict("records"):
                k = clave(p)
                for campo in ("CodigoProducto","CodigoBarras"):
                    code = limpiar_codigo(p.get(campo,"")).casefold()
                    if code:
                        idx = (k[0],code)
                        if idx in result and result[idx] != k:
                            raise ValueError(f"Código ambiguo en {p['Sucursal']}: {code}")
                        result[idx] = k
            return result
        m_in = mapa(out); m_old = mapa(before)
        if modo != "reemplazar":
            for i,k in m_in.items():
                if i in m_old and m_old[i] != k:
                    raise ValueError(f"El código {i[1]} ya pertenece a otro identificador. Revisa el código de barras y SKU.")
        originales = {clave(p):p for p in before.to_dict("records")}
        res = escribir_productos(datos(), out, modo)
        cargar_inventario.clear()
        # Registrar las diferencias reales en el backend oficial.
        actual = {clave(p):p for p in cargar_inventario().to_dict("records")}
        filas=[]
        for k,p in actual.items():
            previo = originales.get(k)
            if previo is None:
                # Altas por importación masiva inicial no generan centenares de alertas.
                continue
            a,d = _cambios(previo,p)
            if a != d:
                filas.append(fila_historial(previo,p,"IMPORTACION"))
        if filas:
            tabla("cambios_catalogo").append_rows(filas,value_input_option="RAW")
        return res
