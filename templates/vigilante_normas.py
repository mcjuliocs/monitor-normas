import hashlib
import difflib
import json
import os
import requests
from pypdf import PdfReader

ARCHIVO_ESTADO = "estado_normas.json"

def descargar_pdf(url, nombre_local):
    """Descarga un PDF oficial desde internet."""
    headers = {'User-Agent': 'Mozilla/5.0'}
    respuesta = requests.get(url, headers=headers, timeout=15)
    respuesta.raise_for_status()
    with open(nombre_local, 'wb') as f:
        f.write(respuesta.content)
    return nombre_local

def obtener_huella_archivo(ruta_pdf):
    """Genera un código SHA-256 único basado en el contenido del PDF."""
    sha256 = hashlib.sha256()
    with open(ruta_pdf, "rb") as f:
        for bloque in iter(lambda: f.read(4096), b""):
            sha256.update(bloque)
    return sha256.hexdigest()

def extraer_texto_pdf(ruta_pdf):
    """Extrae todo el texto limpio de un PDF página por página."""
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

def detectar_cambios(pdf_anterior, pdf_nuevo):
    """Compara dos versiones de un reglamento y devuelve solo las diferencias."""
    huella_vieja = obtener_huella_archivo(pdf_anterior)
    huella_nueva = obtener_huella_archivo(pdf_nuevo)

    if huella_vieja == huella_nueva:
        return {"cambio": False, "mensaje": "✅ Sin cambios. El reglamento sigue idéntico."}

    texto_viejo = extraer_texto_pdf(pdf_anterior)
    texto_nuevo = extraer_texto_pdf(pdf_nuevo)

    diferencias = list(difflib.unified_diff(
        texto_viejo, 
        texto_nuevo, 
        fromfile='Reglamento_Anterior', 
        tofile='Reglamento_Actualizado', 
        lineterm=''
    ))

    cambios_reales = [
        linea for linea in diferencias 
        if (linea.startswith('+') or linea.startswith('-')) 
        and not linea.startswith('+++') 
        and not linea.startswith('---')
    ]

    return {
        "cambio": True,
        "mensaje": "🚨 ¡ALERTA! Se detectaron modificaciones en el reglamento oficial.",
        "total_lineas_modificadas": len(cambios_reales),
        "detalle": cambios_reales
    }

if __name__ == "__main__":
    print("Vigilante de Normas iniciado. Listo para analizar documentos PDF.")
    resultado = detectar_cambios("norma_v1.pdf", "norma_v2.pdf")
    print(resultado["mensaje"])
    if resultado["cambio"]:
        print(f"Líneas afectadas: {resultado['total_lineas_modificadas']}\n")
        for cambio in resultado["detalle"]:
            print(cambio)
