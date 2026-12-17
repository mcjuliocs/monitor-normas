import io
from datetime import datetime
from reportlab.lib.pagesizes import letter
from reportlab.lib import colors
from reportlab.pdfgen import canvas
from reportlab.graphics.shapes import Drawing, Polygon as RLPolygon, String, Rect
from reportlab.graphics import renderPDF
import math
import os
import shutil
import sqlite3
import subprocess
import tempfile
import ezdxf
import csv
import requests
from shapely.geometry import Polygon, LineString, MultiPoint
from shapely.ops import polygonize, unary_union

DB_NAME = 'auditorias.db'
RUTA_ODA = r"C:\Program Files\ODA\ODAFileConverter 27.11.0\ODAFileConverter.exe"

URL_GOOGLE_SHEETS_CSV = "https://docs.google.com/spreadsheets/d/1vaqjunOuSFjsg6GrF8q-C6DgEtGnpZiiEwy2tzW2tDQ/export?format=csv"

def obtener_catalogo_municipios():
    """Descarga el catálogo de reglas por municipio desde Google Sheets con respaldo local."""
    respaldo = {
        "Estado de México (Base General)": {
            "ESTACIONAMIENTO": {"ancho_min": 2.50, "largo_min": 5.00, "area_min": 0.0, "articulo": "Art. 142 - Cajones mínimos"},
            "HABITACIONES": {"ancho_min": 0.0, "largo_min": 0.0, "area_min": 9.00, "articulo": "Art. 89 - Habitabilidad mínima"},
            "AREA_LIBRE": {"ancho_min": 0.0, "largo_min": 0.0, "area_min": 25.0, "articulo": "Libro Quinto Edomex - Área Libre"}
        }
    }

    if not URL_GOOGLE_SHEETS_CSV.startswith("http"):
        return respaldo

    try:
        resp = requests.get(URL_GOOGLE_SHEETS_CSV, timeout=8)
        resp.raise_for_status()
        resp.encoding = 'utf-8-sig'
        lector = csv.DictReader(io.StringIO(resp.text))
        catalogo = {}

        for fila in lector:
            fila_limpia = {k.strip(): v.strip() for k, v in fila.items() if k}
            muni = fila.get('municipio', '')
            if not muni:
                continue

            ancho_c = float(fila_limpia['ancho_cajon'].replace('%', '').strip())
            largo_c = float(fila_limpia['largo_cajon'].replace('%', '').strip())
            area_h = float(fila_limpia['area_habitacion'].replace('%', '').strip())
            area_l = float(fila_limpia['area_libre_pct'].replace('%', '').strip())

            catalogo[muni] = {
                "ESTACIONAMIENTO": {
                    "ancho_min": ancho_c,
                    "largo_min": largo_c,
                    "area_min": 0.0,
                    "articulo": fila_limpia.get('art_cajon') or 'Normativa Municipal'
                },
                "HABITACIONES": {
                    "ancho_min": 0.0,
                    "largo_min": 0.0,
                    "area_min": area_h,
                    "articulo": fila_limpia.get('art_hab') or 'Normativa Municipal'
                },
                "AREA_LIBRE": {
                    "ancho_min": 0.0,
                    "largo_min": 0.0,
                    "area_min": area_l,
                    "articulo": fila_limpia.get('art_libre') or 'PMDU Municipal'
                }
            }
        return catalogo if catalogo else respaldo
    except Exception as e:
        print("⚠️ ERROR LEYENDO GOOGLE SHEETS:", e)
        return respaldo

def obtener_normas_vigentes(municipio_seleccionado=""):
    """Devuelve las reglas exactas del municipio elegido desde Google Sheets."""
    catalogo = obtener_catalogo_municipios()
    if municipio_seleccionado in catalogo:
        return catalogo[municipio_seleccionado]
    primer_muni = next(iter(catalogo))
    return catalogo[primer_muni]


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
    insunits = doc.header.get('$INSUNITS', 0)
    if insunits == 4:
        return 0.001, "Milímetros (mm)"
    elif insunits == 5:
        return 0.01, "Centímetros (cm)"
    elif insunits == 6:
        return 1.0, "Metros (m)"
    return 1.0, "Sin unidad definida (Asumido: Metros)"

def obtener_capas_dxf(ruta_archivo):
    ruta_dxf, carpeta_temp = asegurar_archivo_dxf(ruta_archivo)
    try:
        doc = ezdxf.readfile(ruta_dxf)
        msp = doc.modelspace()
        _, nombre_unidad = detectar_factor_escala(doc)
        
        capas_activas = set()
        for entidad in msp.query('LWPOLYLINE LINE INSERT'):
            capas_activas.add(entidad.dxf.layer)

        capas_ordenadas = sorted(list(capas_activas))
        sug_estac, sug_hab, sug_terreno, sug_const = "", "", "", ""

        for capa in capas_ordenadas:
            c_lower = capa.lower()
            if not sug_estac and any(k in c_lower for k in ["estac", "cajon", "auto", "park", "vehic", "coch"]):
                sug_estac = capa
            if not sug_hab and any(k in c_lower for k in ["hab", "rec", "dorm", "cuarto", "sala"]):
                sug_hab = capa
            if not sug_terreno and any(k in c_lower for k in ["terreno", "predio", "lote", "poligonal", "limite"]):
                sug_terreno = capa
            if not sug_const and any(k in c_lower for k in ["desplante", "const", "edif", "planta", "huella"]):
                sug_const = capa

        return capas_ordenadas, sug_estac, sug_hab, sug_terreno, sug_const, nombre_unidad
    finally:
        if carpeta_temp:
            shutil.rmtree(carpeta_temp, ignore_errors=True)

def evaluar_geometria_shapely(poli, factor_escala):
    if not poli.is_valid:
        poli = poli.buffer(0)
    if poli.is_empty:
        return None

    coords_raw = list(poli.exterior.coords)
    puntos_m = [(x * factor_escala, y * factor_escala) for x, y in coords_raw]
    poli_m = Polygon(puntos_m)

    if not poli_m.is_valid:
        poli_m = poli_m.buffer(0)
    if poli_m.is_empty or poli_m.area <= 0.05:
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
    return ancho, largo, area_real, centro.x, centro.y, puntos_m, poli_m

def extraer_poligonos_de_capa(msp, capa_objetivo):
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

def auditar_plano(ruta_archivo, capa_estac="", capa_hab="", capa_terreno="", capa_const="", escala_manual="auto", municipio=""):
    normas_activas = obtener_normas_vigentes(municipio)
    ruta_dxf, carpeta_temp = asegurar_archivo_dxf(ruta_archivo)

    try:
        doc = ezdxf.readfile(ruta_dxf)
        msp = doc.modelspace()

        if escala_manual == "m":
            factor_escala, nombre_unidad = 1.0, "Metros (Forzado 1:1)"
        elif escala_manual == "cm":
            factor_escala, nombre_unidad = 0.01, "Centímetros (Forzado ÷100)"
        elif escala_manual == "mm":
            factor_escala, nombre_unidad = 0.001, "Milímetros (Forzado ÷1000)"
        else:
            factor_escala, nombre_unidad = detectar_factor_escala(doc)

        resultados = []
        poligonos_svg = []
        todas_x = []
        todas_y = []

        tareas = []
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

                ancho, largo, area, cx, cy, puntos_m, _ = medicion

                if tipo_norma == "HABITACIONES" and ancho < 0.80:
                    continue

                todas_x.extend([p[0] for p in puntos_m])
                todas_y.extend([p[1] for p in puntos_m])

                if tipo_norma == "ESTACIONAMIENTO":
                    cumple = ancho >= regla["ancho_min"] and largo >= regla["largo_min"]
                    detalle = f"[{origen}] Capa '{capa}' | Mínimo: {regla['ancho_min']}m x {regla['largo_min']}m ({regla['articulo']})"
                    etiqueta = f"ESTAC ({ancho}x{largo}m)"
                else:
                    cumple = area >= regla["area_min"]
                    detalle = f"[{origen}] Capa '{capa}' | Mínimo: {regla['area_min']} m² ({regla['articulo']})"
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
                    "tipo": "normal",
                    "etiqueta": etiqueta,
                    "cx": cx,
                    "cy": cy
                })

        if capa_terreno and capa_const:
            figs_terreno = extraer_poligonos_de_capa(msp, capa_terreno)
            figs_const = extraer_poligonos_de_capa(msp, capa_const)

            polis_terreno = []
            for p_raw, _ in figs_terreno:
                med = evaluar_geometria_shapely(p_raw, factor_escala)
                if med:
                    polis_terreno.append(med[6])
                    todas_x.extend([p[0] for p in med[5]])
                    todas_y.extend([p[1] for p in med[5]])
                    poligonos_svg.append({
                        "puntos": med[5],
                        "cumple": True,
                        "tipo": "terreno",
                        "etiqueta": f"TERRENO ({med[2]} m²)",
                        "cx": med[3],
                        "cy": med[4]
                    })

            polis_const = []
            meds_const = []
            for p_raw, _ in figs_const:
                med = evaluar_geometria_shapely(p_raw, factor_escala)
                if med:
                    polis_const.append(med[6])
                    meds_const.append(med)
                    todas_x.extend([p[0] for p in med[5]])
                    todas_y.extend([p[1] for p in med[5]])

            if polis_terreno and polis_const:
                area_terreno_total = round(unary_union(polis_terreno).area, 2)
                area_construida_total = round(unary_union(polis_const).area, 2)
                area_libre_m2 = round(max(area_terreno_total - area_construida_total, 0), 2)
                porcentaje_libre = round((area_libre_m2 / area_terreno_total) * 100, 1)
                cos_ocupado = round(area_construida_total / area_terreno_total, 2)

                regla_al = normas_activas.get("AREA_LIBRE", {"area_min": 25.0, "articulo": "PMDU Edomex"})
                min_libre_pct = regla_al["area_min"]
                cumple_al = porcentaje_libre >= min_libre_pct

                resultados.append({
                    "capa": "ÁREA LIBRE / COS",
                    "medidas": f"Libre: {porcentaje_libre}% ({area_libre_m2} m²) | COS: {cos_ocupado}",
                    "cumple": cumple_al,
                    "detalle": f"Terreno: {area_terreno_total} m² | Desplante: {area_construida_total} m² | Exigido: ≥ {min_libre_pct}% libre ({regla_al['articulo']})"
                })

                for med in meds_const:
                    poligonos_svg.append({
                        "puntos": med[5],
                        "cumple": cumple_al,
                        "tipo": "normal",
                        "etiqueta": f"DESPLANTE ({med[2]} m²)",
                        "cx": med[3],
                        "cy": med[4]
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
        cx, cy = mapear(poli["cx"], poli["cy"])

        if poli.get("tipo") == "terreno":
            elementos.append(
                f'<polygon points="{pts_str}" fill="rgba(245, 184, 0, 0.05)" stroke="#F5B800" stroke-width="2.5" stroke-dasharray="8 5" />'
            )
            elementos.append(
                f'<text x="{cx}" y="{cy - 18}" fill="#F5B800" font-size="11" font-weight="bold" '
                f'text-anchor="middle" font-family="Segoe UI, sans-serif">{poli["etiqueta"]}</text>'
            )
            continue

        color_borde = "#2ECC71" if poli["cumple"] else "#E74C3C"
        color_relleno = "rgba(46, 204, 113, 0.18)" if poli["cumple"] else "rgba(231, 76, 60, 0.22)"

        elementos.append(
            f'<polygon points="{pts_str}" fill="{color_relleno}" stroke="{color_borde}" stroke-width="3" />'
        )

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

def generar_reporte_pdf(ruta_archivo, capa_estac="", capa_hab="", capa_terreno="", capa_const="", escala_manual="auto", municipio=""):
    """Genera un Dictamen Técnico en PDF en memoria con resumen, dibujo 2D y artículos legales."""
    resultados, _, nombre_unidad = auditar_plano(
        ruta_archivo, capa_estac, capa_hab, capa_terreno, capa_const, escala_manual
    )
    normas_activas = obtener_normas_vigentes(municipio)
    ruta_dxf, carpeta_temp = asegurar_archivo_dxf(ruta_archivo)

    poligonos_pdf = []
    todas_x, todas_y = [], []

    try:
        doc = ezdxf.readfile(ruta_dxf)
        msp = doc.modelspace()
        if escala_manual == "m":
            factor_escala = 1.0
        elif escala_manual == "cm":
            factor_escala = 0.01
        elif escala_manual == "mm":
            factor_escala = 0.001
        else:
            factor_escala, _ = detectar_factor_escala(doc)

        tareas = []
        if capa_estac:
            tareas.append(("ESTACIONAMIENTO", capa_estac))
        if capa_hab and capa_hab != capa_estac:
            tareas.append(("HABITACIONES", capa_hab))

        for tipo_norma, capa in tareas:
            regla = normas_activas[tipo_norma]
            for poli_raw, _ in extraer_poligonos_de_capa(msp, capa):
                med = evaluar_geometria_shapely(poli_raw, factor_escala)
                if not med:
                    continue
                ancho, largo, area, cx, cy, puntos_m, _ = med
                if tipo_norma == "HABITACIONES" and ancho < 0.80:
                    continue
                todas_x.extend([p[0] for p in puntos_m])
                todas_y.extend([p[1] for p in puntos_m])
                cumple = (ancho >= regla["ancho_min"] and largo >= regla["largo_min"]) if tipo_norma == "ESTACIONAMIENTO" else (area >= regla["area_min"])
                poligonos_pdf.append({"puntos": puntos_m, "cumple": cumple, "tipo": "normal"})

        if capa_terreno and capa_const:
            polis_t, polis_c, meds_c = [], [], []
            for p_raw, _ in extraer_poligonos_de_capa(msp, capa_terreno):
                med = evaluar_geometria_shapely(p_raw, factor_escala)
                if med:
                    polis_t.append(med[6])
                    todas_x.extend([p[0] for p in med[5]])
                    todas_y.extend([p[1] for p in med[5]])
                    poligonos_pdf.append({"puntos": med[5], "cumple": True, "tipo": "terreno"})
            for p_raw, _ in extraer_poligonos_de_capa(msp, capa_const):
                med = evaluar_geometria_shapely(p_raw, factor_escala)
                if med:
                    polis_c.append(med[6])
                    meds_c.append(med)
                    todas_x.extend([p[0] for p in med[5]])
                    todas_y.extend([p[1] for p in med[5]])
            if polis_t and polis_c:
                area_t = unary_union(polis_t).area
                area_c = unary_union(polis_c).area
                pct_libre = ((max(area_t - area_c, 0)) / area_t) * 100
                cumple_al = pct_libre >= normas_activas.get("AREA_LIBRE", {"area_min": 25.0})["area_min"]
                for med in meds_c:
                    poligonos_pdf.append({"puntos": med[5], "cumple": cumple_al, "tipo": "normal"})
    finally:
        if carpeta_temp:
            shutil.rmtree(carpeta_temp, ignore_errors=True)

    buffer = io.BytesIO()
    c = canvas.Canvas(buffer, pagesize=letter)
    ancho_pag, alto_pag = letter  # 612 x 792 pts

    c.setFillColor(colors.HexColor("#121314"))
    c.rect(0, alto_pag - 85, ancho_pag, 85, fill=1, stroke=0)
    c.setFillColor(colors.HexColor("#F5B800"))
    c.rect(0, alto_pag - 88, ancho_pag, 3, fill=1, stroke=0)

    c.setFont("Helvetica-Bold", 20)
    c.drawString(40, alto_pag - 42, "PlanoCheck")
    c.setFillColor(colors.white)
    c.setFont("Helvetica", 10)
    c.drawString(40, alto_pag - 60, "DICTAMEN TÉCNICO DE AUDITORÍA NORMATIVA — ESTADO DE MÉXICO")

    fecha_str = datetime.now().strftime("%d/%m/%Y %H:%M")
    c.setFillColor(colors.HexColor("#A0A4AB"))
    c.setFont("Helvetica", 9)
    c.drawRightString(ancho_pag - 40, alto_pag - 42, f"Fecha: {fecha_str}")
    c.drawRightString(ancho_pag - 40, alto_pag - 56, f"Escala: {nombre_unidad}")

    y = alto_pag - 115
    nombre_plano = os.path.basename(ruta_archivo)
    aprobados = sum(1 for r in resultados if r['cumple'])
    rechazados = len(resultados) - aprobados

    c.setFillColor(colors.HexColor("#121314"))
    c.setFont("Helvetica-Bold", 12)
    c.drawString(40, y, f"Archivo Auditado: {nombre_plano}")

    y -= 22
    c.setFont("Helvetica-Bold", 10)
    c.setFillColor(colors.HexColor("#2ECC71"))
    c.drawString(40, y, f"✔ APROBADOS: {aprobados}")
    c.setFillColor(colors.HexColor("#E74C3C"))
    c.drawString(160, y, f"✖ RECHAZADOS: {rechazados}")
    c.setFillColor(colors.HexColor("#383A3E"))
    c.drawString(290, y, f"TOTAL ELEMENTOS: {len(resultados)}")

    y -= 15
    if poligonos_pdf and todas_x and todas_y:
        dibujo_w, dibujo_h = 532, 210
        d = Drawing(dibujo_w, dibujo_h)
        d.add(Rect(0, 0, dibujo_w, dibujo_h, fillColor=colors.HexColor("#18191B"), strokeColor=colors.HexColor("#4A4D52"), strokeWidth=1))

        min_x, max_x = min(todas_x), max(todas_x)
        min_y, max_y = min(todas_y), max(todas_y)
        margen = 25
        escala = min((dibujo_w - 2 * margen) / max(max_x - min_x, 1), (dibujo_h - 2 * margen) / max(max_y - min_y, 1))

        for poli in poligonos_pdf:
            pts_flat = []
            for px, py in poli["puntos"]:
                pts_flat.extend([margen + (px - min_x) * escala, margen + (py - min_y) * escala])

            if poli["tipo"] == "terreno":
                poly_shape = RLPolygon(pts_flat, fillColor=None, strokeColor=colors.HexColor("#F5B800"), strokeWidth=1.5, strokeDashArray=[4, 3])
            else:
                borde = colors.HexColor("#2ECC71") if poli["cumple"] else colors.HexColor("#E74C3C")
                relleno = colors.Color(0.18, 0.8, 0.44, alpha=0.25) if poli["cumple"] else colors.Color(0.9, 0.3, 0.23, alpha=0.28)
                poly_shape = RLPolygon(pts_flat, fillColor=relleno, strokeColor=borde, strokeWidth=1.5)
            d.add(poly_shape)

        renderPDF.draw(d, c, 40, y - dibujo_h)
        y -= (dibujo_h + 25)

    c.setFillColor(colors.HexColor("#121314"))
    c.setFont("Helvetica-Bold", 11)
    c.drawString(40, y, "DESGLOSE DE VERIFICACIÓN NORMATIVA:")
    y -= 18

    for item in resultados:
        if y < 80:
            c.showPage()
            y = alto_pag - 50

        estado_txt = "CUMPLE" if item["cumple"] else "RECHAZADO"
        color_estado = colors.HexColor("#27AE60") if item["cumple"] else colors.HexColor("#C0392B")

        c.setFillColor(color_estado)
        c.setFont("Helvetica-Bold", 9.5)
        c.drawString(40, y, f"[{estado_txt}]")

        c.setFillColor(colors.HexColor("#121314"))
        c.drawString(115, y, f"{item['capa']} — {item['medidas']}")

        y -= 13
        c.setFillColor(colors.HexColor("#555555"))
        c.setFont("Helvetica", 8.5)
        c.drawString(115, y, item["detalle"])
        y -= 18

    c.setFillColor(colors.HexColor("#7F8C8D"))
    c.setFont("Helvetica-Oblique", 8)
    c.drawString(40, 30, "Generado automáticamente por PlanoCheck — Herramienta de apoyo técnico para revisión normativa.")

    c.save()
    buffer.seek(0)
    return buffer