import math
import os
import shutil
import sqlite3
import subprocess
import tempfile
import ezdxf
from shapely.geometry import Polygon, LineString, MultiPoint
from shapely.ops import polygonize, unary_union

DB_NAME = 'auditorias.db'
RUTA_ODA = r"C:\Program Files\ODA\ODAFileConverter 27.11.0\ODAFileConverter.exe"

def asegurar_archivo_dxf(ruta_archivo):
    """Si el archivo es .dwg, usa ODA en Windows; en Linux/Render pide convertir a .dxf."""
    if ruta_archivo.lower().endswith('.dxf'):
        return ruta_archivo, None

    if os.name != 'nt' or not os.path.exists(RUTA_ODA):
        raise RuntimeError(
            "El servidor en la nube actualmente solo procesa archivos .DXF. "
            "Exporta tu plano a .DXF en AutoCAD y súbelo."
        )

    carpeta_entrada = os.path.dirname(os.path.abspath(ruta_archivo))
    nombre_archivo = os.path.basename(ruta_archivo)
    nombre_base = os.path.splitext(nombre_archivo)[0]
    carpeta_salida = tempfile.mkdtemp()

    comando = [
        RUTA_ODA,
        carpeta_entrada,
        carpeta_salida,
        "ACAD2018",
        "DXF",
        "0",
        "1",
        nombre_archivo
    ]

    subprocess.run(comando, check=True)
    ruta_dxf_convertido = os.path.join(carpeta_salida, f"{nombre_base}.dxf")

    if not os.path.exists(ruta_dxf_convertido):
        shutil.rmtree(carpeta_salida, ignore_errors=True)
        raise RuntimeError("ODA File Converter no pudo convertir el archivo .dwg.")

    return ruta_dxf_convertido, carpeta_salida

def detectar_factor_escala(doc):
    """Lee las unidades internas de AutoCAD ($INSUNITS) para convertir todo a metros."""
    insunits = doc.header.get('$INSUNITS', 0)
    if insunits == 4:
        return 0.001, "Milímetros (mm)"
    elif insunits == 5:
        return 0.01, "Centímetros (cm)"
    elif insunits == 6:
        return 1.0, "Metros (m)"
    return 1.0, "Sin unidad definida (Asumido: Metros)"

def obtener_normas_vigentes():
    normas = {
        "ESTACIONAMIENTO": {"ancho_min": 2.50, "largo_min": 5.00, "area_min": 0.0, "articulo": "Art. 142 - Cajones mínimos"},
        "HABITACIONES": {"ancho_min": 0.0, "largo_min": 0.0, "area_min": 9.00, "articulo": "Art. 89 - Habitabilidad mínima"}
    }
    try:
        conn = sqlite3.connect(DB_NAME)
        conn.row_factory = sqlite3.Row
        filas = conn.execute('SELECT * FROM reglas_normativas').fetchall()
        conn.close()
        for f in filas:
            normas[f['tipo']] = {
                "ancho_min": f['ancho_min'],
                "largo_min": f['largo_min'],
                "area_min": f['area_min'],
                "articulo": f['articulo']
            }
    except Exception:
        pass
    return normas

def obtener_capas_dxf(ruta_archivo):
    """Detecta capas con polilíneas, líneas sueltas o bloques."""
    ruta_dxf, carpeta_temp = asegurar_archivo_dxf(ruta_archivo)
    try:
        doc = ezdxf.readfile(ruta_dxf)
        msp = doc.modelspace()
        _, nombre_unidad = detectar_factor_escala(doc)
        
        capas_activas = set()
        for entidad in msp.query('LWPOLYLINE LINE INSERT'):
            capas_activas.add(entidad.dxf.layer)

        capas_ordenadas = sorted(list(capas_activas))
        sugerencia_estac = ""
        sugerencia_hab = ""

        for capa in capas_ordenadas:
            c_lower = capa.lower()
            if not sugerencia_estac and any(k in c_lower for k in ["estac", "cajon", "auto", "park", "vehic", "coch"]):
                sugerencia_estac = capa
            if not sugerencia_hab and any(k in c_lower for k in ["hab", "rec", "dorm", "cuarto", "sala", "muro"]):
                sugerencia_hab = capa

        return capas_ordenadas, sugerencia_estac, sugerencia_hab, nombre_unidad
    finally:
        if carpeta_temp:
            shutil.rmtree(carpeta_temp, ignore_errors=True)

def evaluar_geometria_shapely(poli, factor_escala):
    """Escala un polígono de Shapely a metros y mide su rectángulo mínimo rotado y área."""
    if not poli.is_valid:
        poli = poli.buffer(0)
    if poli.is_empty:
        return None

    coords_raw = list(poli.exterior.coords)
    puntos_m = [(x * factor_escala, y * factor_escala) for x, y in coords_raw]
    poli_m = Polygon(puntos_m)

    if not poli_m.is_valid:
        poli_m = poli_m.buffer(0)
    if poli_m.is_empty or poli_m.area <= 0.05:  # Ignora micro-basura menor a 5 cm²
        return None

    area_real = round(poli_m.area, 2)
    rect_rotado = poli_m.minimum_rotated_rectangle
    if rect_rotado.geom_type != 'Polygon':
        return None

    coords = list(rect_rotado.exterior.coords)
    if len(coords) < 4:
        return None

    lado1 = math.hypot(coords[1][0] - coords[0][0], coords[1][1] - coords[0][1])
    lado2 = math.hypot(coords[2][0] - coords[1][0], coords[2][1] - coords[1][1])

    ancho = round(min(lado1, lado2), 2)
    largo = round(max(lado1, lado2), 2)
    centro = poli_m.representative_point()
    return ancho, largo, area_real, centro.x, centro.y, puntos_m

def extraer_poligonos_de_capa(msp, capa_objetivo):
    """Extrae polígonos de 3 fuentes: Polilíneas cerradas, Líneas sueltas unidas y Bloques (INSERT)."""
    if not capa_objetivo:
        return []

    poligonos_encontrados = []
    lineas_sueltas = []

    for ent in msp.query('LWPOLYLINE'):
        if ent.dxf.layer != capa_objetivo:
            continue
        pts = list(ent.get_points('xy'))
        if len(pts) < 2:
            continue
        if ent.closed and len(pts) >= 3:
            poligonos_encontrados.append((Polygon(pts), "Polilínea"))
        else:
            lineas_sueltas.append(LineString(pts))

    for ent in msp.query('LINE'):
        if ent.dxf.layer != capa_objetivo:
            continue
        p1 = (ent.dxf.start.x, ent.dxf.start.y)
        p2 = (ent.dxf.end.x, ent.dxf.end.y)
        if p1 != p2:
            lineas_sueltas.append(LineString([p1, p2]))

    if lineas_sueltas:
        try:
            red_lineas = unary_union(lineas_sueltas)
            for poli_reconstruido in polygonize(red_lineas):
                poligonos_encontrados.append((poli_reconstruido, "Líneas unidas"))
        except Exception:
            pass

    for ent in msp.query('INSERT'):
        if ent.dxf.layer != capa_objetivo:
            continue
        puntos_bloque = []
        try:
            for sub_ent in ent.virtual_entities():
                if sub_ent.dxftype() == 'LINE':
                    puntos_bloque.append((sub_ent.dxf.start.x, sub_ent.dxf.start.y))
                    puntos_bloque.append((sub_ent.dxf.end.x, sub_ent.dxf.end.y))
                elif sub_ent.dxftype() == 'LWPOLYLINE':
                    puntos_bloque.extend(list(sub_ent.get_points('xy')))
            if len(puntos_bloque) >= 3:
                envoltura = MultiPoint(puntos_bloque).minimum_rotated_rectangle
                if envoltura.geom_type == 'Polygon':
                    poligonos_encontrados.append((envoltura, f"Bloque '{ent.dxf.name}'"))
        except Exception:
            continue

    return poligonos_encontrados

def auditar_plano(ruta_archivo, capa_estac="ESTACIONAMIENTO", capa_hab="HABITACIONES", escala_manual="auto"):
    normas_activas = obtener_normas_vigentes()
    ruta_dxf, carpeta_temp = asegurar_archivo_dxf(ruta_archivo)

    try:
        doc = ezdxf.readfile(ruta_dxf)
        msp = doc.modelspace()
        factor_escala, nombre_unidad = detectar_factor_escala(doc)

        resultados = []
        poligonos_svg = []
        todas_x = []
        todas_y = []

        tareas = []

        if escala_manual == "m":
            factor_escala, nombre_unidad = 1.0, "Metros (Forzado 1:1)"
        elif escala_manual == "cm":
            factor_escala, nombre_unidad = 0.01, "Centímetros (Forzado ÷100)"
        elif escala_manual == "mm":
            factor_escala, nombre_unidad = 0.001, "Milímetros (Forzado ÷1000)"
        else:
            factor_escala, nombre_unidad = detectar_factor_escala(doc)

        if capa_estac:
            tareas.append(("ESTACIONAMIENTO", capa_estac))
        if capa_hab and capa_hab != capa_estac:
            tareas.append(("HABITACIONES", capa_hab))

        for tipo_norma, capa in tareas:
            regla = normas_activas[tipo_norma]
            figuras = extraer_poligonos_de_capa(msp, capa)

            for poli_raw, origen in figuras:
                medicion = evaluar_geometria_shapely(poli_raw, factor_escala)
                if medicion is None:
                    continue

                ancho, largo, area, cx, cy, puntos_m = medicion

                if tipo_norma == "HABITACIONES" and ancho < 0.80:
                    continue

                xs = [p[0] for p in puntos_m]
                ys = [p[1] for p in puntos_m]
                todas_x.extend(xs)
                todas_y.extend(ys)

                if tipo_norma == "ESTACIONAMIENTO":
                    cumple = ancho >= regla["ancho_min"] and largo >= regla["largo_min"]
                    detalle = f"[{origen}] Capa '{capa}' | Escala: {nombre_unidad} | Mínimo: {regla['ancho_min']}m x {regla['largo_min']}m ({regla['articulo']})"
                    etiqueta = f"ESTAC ({ancho}x{largo}m)"
                else:
                    cumple = area >= regla["area_min"]
                    detalle = f"[{origen}] Capa '{capa}' | Escala: {nombre_unidad} | Mínimo: {regla['area_min']} m² ({regla['articulo']})"
                    etiqueta = f"HAB ({area} m²)"

                resultados.append({
                    "capa": f"{tipo_norma} ({capa})",
                    "medidas": f"{ancho}m x {largo}m (Área real: {area} m²)",
                    "cumple": cumple,
                    "detalle": detalle
                })

                poligonos_svg.append({
                    "puntos": puntos_m,
                    "cumple": cumple,
                    "etiqueta": etiqueta,
                    "cx": cx,
                    "cy": cy
                })

        svg_code = generar_svg(poligonos_svg, todas_x, todas_y)
        return resultados, svg_code, nombre_unidad
    finally:
        if carpeta_temp:
            shutil.rmtree(carpeta_temp, ignore_errors=True)

def generar_svg(poligonos, todas_x, todas_y):
    if not poligonos or not todas_x or not todas_y:
        return None

    min_x, max_x = min(todas_x), max(todas_x)
    min_y, max_y = min(todas_y), max(todas_y)

    ancho_real = max(max_x - min_x, 1)
    alto_real = max(max_y - min_y, 1)

    lienzo_w, lienzo_h = 800, 440
    margen = 80
    escala = min((lienzo_w - 2 * margen) / ancho_real, (lienzo_h - 2 * margen) / alto_real)

    def mapear(x, y):
        px = margen + (x - min_x) * escala
        py = lienzo_h - (margen + (y - min_y) * escala)
        return round(px, 1), round(py, 1)

    elementos = []
    for poli in poligonos:
        pts_mapeados = [mapear(x, y) for x, y in poli["puntos"]]
        pts_str = " ".join(f"{px},{py}" for px, py in pts_mapeados)

        color_borde = "#2ECC71" if poli["cumple"] else "#E74C3C"
        color_relleno = "rgba(46, 204, 113, 0.18)" if poli["cumple"] else "rgba(231, 76, 60, 0.22)"

        elementos.append(
            f'<polygon points="{pts_str}" fill="{color_relleno}" stroke="{color_borde}" stroke-width="3" />'
        )

        cx, cy = mapear(poli["cx"], poli["cy"])
        estado_txt = "OK" if poli["cumple"] else "RECHAZADO"

        elementos.append(
            f'<text x="{cx}" y="{cy - 6}" fill="#FFFFFF" font-size="12" font-weight="bold" '
            f'text-anchor="middle" font-family="Segoe UI, sans-serif">{poli["etiqueta"]}</text>'
        )
        elementos.append(
            f'<text x="{cx}" y="{cy + 13}" fill="{color_borde}" font-size="11" font-weight="800" '
            f'text-anchor="middle" font-family="Segoe UI, sans-serif">[{estado_txt}]</text>'
        )

    svg = f'''
    <svg viewBox="0 0 {lienzo_w} {lienzo_h}" style="width: 100%; height: auto; background: #18191B; border-radius: 8px; border: 1px solid #4A4D52;">
        <defs>
            <pattern id="grid" width="25" height="25" patternUnits="userSpaceOnUse">
                <path d="M 25 0 L 0 0 0 25" fill="none" stroke="#26282C" stroke-width="1"/>
            </pattern>
        </defs>
        <rect width="100%" height="100%" fill="url(#grid)" />
        {"".join(elementos)}
    </svg>
    '''
    return svg