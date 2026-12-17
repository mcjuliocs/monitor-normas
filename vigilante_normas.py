import hashlib
import difflib
import re
import sqlite3
from datetime import datetime
from pypdf import PdfReader

DB_NAME = 'auditorias.db'

def obtener_huella_archivo(ruta_pdf):
    sha256 = hashlib.sha256()
    with open(ruta_pdf, "rb") as f:
        for bloque in iter(lambda: f.read(4096), b""):
            sha256.update(bloque)
    return sha256.hexdigest()

def extraer_texto_pdf(ruta_pdf):
    lector = PdfReader(ruta_pdf)
    lineas = []
    for num_pag, pagina in enumerate(lector.pages, start=1):
        texto = pagina.extract_text()
        if texto:
            for linea in texto.splitlines():
                linea_limpia = linea.strip()
                if linea_limpia:
                    lineas.append(f"[Pág. {num_pag}] {linea_limpia}")
    return lineas

def ejecutar_vigilancia_y_actualizar(pdf_anterior="norma_v1.pdf", pdf_nuevo="norma_v2.pdf"):
    """Compara versiones de PDF y actualiza SQLite si detecta nuevos valores."""
    huella_vieja = obtener_huella_archivo(pdf_anterior)
    huella_nueva = obtener_huella_archivo(pdf_nuevo)

    if huella_vieja == huella_nueva:
        return {"cambio": False, "mensaje": "✅ Sin cambios. El reglamento oficial sigue idéntico."}

    texto_viejo = extraer_texto_pdf(pdf_anterior)
    texto_nuevo = extraer_texto_pdf(pdf_nuevo)

    diferencias = list(difflib.unified_diff(texto_viejo, texto_nuevo, lineterm=''))
    lineas_nuevas = [l[1:] for l in diferencias if l.startswith('+') and not l.startswith('+++')]
    lineas_viejas = [l[1:] for l in diferencias if l.startswith('-') and not l.startswith('---')]

    actualizaciones = []
    fecha_hoy = datetime.now().strftime("%Y-%m-%d %H:%M")

    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()

    for linea in lineas_nuevas:
        linea_lower = linea.lower()
        # Busca números decimales en la línea modificada (ej. 2.70)
        numeros = re.findall(r'\d+\.\d+', linea)

        if "estacionamiento" in linea_lower and "ancho" in linea_lower and numeros:
            nuevo_ancho = float(numeros[0])
            cursor.execute(
                'UPDATE reglas_normativas SET ancho_min = ?, ultima_actualizacion = ? WHERE tipo = ?',
                (nuevo_ancho, fecha_hoy, 'ESTACIONAMIENTO')
            )
            actualizaciones.append(f"Ancho mínimo de estacionamiento actualizado a {nuevo_ancho}m")

        elif ("habitacion" in linea_lower or "habitabilidad" in linea_lower) and numeros:
            nueva_area = float(numeros[0])
            cursor.execute(
                'UPDATE reglas_normativas SET area_min = ?, ultima_actualizacion = ? WHERE tipo = ?',
                (nueva_area, fecha_hoy, 'HABITACIONES')
            )
            actualizaciones.append(f"Área mínima de habitación actualizada a {nueva_area} m²")

    conn.commit()
    conn.close()

    return {
        "cambio": True,
        "mensaje": "🚨 ¡ALERTA! Se detectaron cambios en el reglamento y se actualizó la base de datos.",
        "antes": lineas_viejas,
        "despues": lineas_nuevas,
        "actualizaciones": actualizaciones
    }