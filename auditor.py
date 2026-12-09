import ezdxf

NORMA_VIGENTE = {
    "ESTACIONAMIENTO": {"ancho_min": 2.50, "largo_min": 5.00, "articulo": "Art. 142 - Cajones mínimos"},
    "HABITACIONES": {"area_min": 9.00, "articulo": "Art. 89 - Habitabilidad mínima"}
}

def auditar_plano(ruta_archivo):
    doc = ezdxf.readfile(ruta_archivo)
    msp = doc.modelspace()
    resultados = []
    poligonos_svg = []
    todas_x = []
    todas_y = []

    for entidad in msp.query('LWPOLYLINE'):
        if entidad.closed:
            capa = entidad.dxf.layer
            puntos = list(entidad.get_points('xy'))
            
            xs = [p[0] for p in puntos]
            ys = [p[1] for p in puntos]
            todas_x.extend(xs)
            todas_y.extend(ys)

            ancho = round(max(xs) - min(xs), 2)
            largo = round(max(ys) - min(ys), 2)
            area = round(ancho * largo, 2)

            cumple = None
            detalle = ""

            if capa == "ESTACIONAMIENTO":
                regla = NORMA_VIGENTE["ESTACIONAMIENTO"]
                cumple = ancho >= regla["ancho_min"] and largo >= regla["largo_min"]
                detalle = f"Mínimo exigido: {regla['ancho_min']}m x {regla['largo_min']}m ({regla['articulo']})"

            elif capa == "HABITACIONES":
                regla = NORMA_VIGENTE["HABITACIONES"]
                cumple = area >= regla["area_min"]
                detalle = f"Mínimo exigido: {regla['area_min']} m² ({regla['articulo']})"

            if cumple is not None:
                resultados.append({
                    "capa": capa,
                    "medidas": f"{ancho}m x {largo}m (Área: {area} m²)",
                    "cumple": cumple,
                    "detalle": detalle
                })

                poligonos_svg.append({
                    "puntos": puntos,
                    "capa": capa,
                    "cumple": cumple,
                    "etiqueta": f"{capa} ({ancho}x{largo}m)",
                    "cx": sum(xs) / len(xs),
                    "cy": sum(ys) / len(ys)
                })

    svg_code = generar_svg(poligonos_svg, todas_x, todas_y)
    return resultados, svg_code


def generar_svg(poligonos, todas_x, todas_y):
    """Convierte los polígonos auditados en un plano 2D SVG con escala automática."""
    if not poligonos or not todas_x or not todas_y:
        return None

    min_x, max_x = min(todas_x), max(todas_x)
    min_y, max_y = min(todas_y), max(todas_y)

    ancho_real = max(max_x - min_x, 1)
    alto_real = max(max_y - min_y, 1)

    lienzo_w, lienzo_h = 800, 420
    margen = 55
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
            f'<text x="{cx}" y="{cy - 6}" fill="#FFFFFF" font-size="13" font-weight="bold" '
            f'text-anchor="middle" font-family="Segoe UI, sans-serif">{poli["etiqueta"]}</text>'
        )
        elementos.append(
            f'<text x="{cx}" y="{cy + 14}" fill="{color_borde}" font-size="12" font-weight="800" '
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