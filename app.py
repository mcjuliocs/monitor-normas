import os
import sqlite3
from datetime import datetime
from flask import Flask, render_template, request, send_file
from werkzeug.utils import secure_filename
from auditor import auditar_plano, obtener_capas_dxf, obtener_normas_vigentes, obtener_catalogo_municipios, generar_reporte_pdf

app = Flask(__name__)
app.config['UPLOAD_FOLDER'] = 'uploads'
os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)

DB_NAME = 'auditorias.db'

def init_db():
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS historial (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            archivo TEXT,
            fecha TEXT,
            total_elementos INTEGER,
            aprobados INTEGER,
            rechazados INTEGER
        )
    ''')
    conn.commit()
    conn.close()

@app.route('/', methods=['GET', 'POST'])
def index():
    catalogo_municipios = obtener_catalogo_municipios()
    lista_municipios = list(catalogo_municipios.keys())
    municipio_actual = lista_municipios[0] if lista_municipios else ""

    resultados = None
    svg_plano = None
    archivo_actual = None
    capas_disponibles = []
    capa_estac = ""
    capa_hab = ""
    capa_terreno = ""
    capa_const = ""
    escala_manual = "auto"
    unidad_detectada = ""
    error = None

    if request.method == 'POST':
        accion = request.form.get('accion', 'subir')
        municipio_actual = request.form.get('municipio', municipio_actual)

        if accion == 'subir':
            file = request.files.get('plano')
            if not file or file.filename == '':
                error = "No se seleccionó ningún archivo."
            elif not file.filename.lower().endswith(('.dxf', '.dwg')):
                error = "Solo se permiten archivos AutoCAD con extensión .dwg o .dxf"
            else:
                archivo_actual = secure_filename(file.filename)
                ruta_archivo = os.path.join(app.config['UPLOAD_FOLDER'], archivo_actual)
                file.save(ruta_archivo)

                try:
                    capas_disponibles, capa_estac, capa_hab, capa_terreno, capa_const, unidad_detectada = obtener_capas_dxf(ruta_archivo)
                except Exception as e:
                    error = f"Error al procesar el archivo CAD: {str(e)}"

        elif accion == 'mapear':
            archivo_actual = request.form.get('archivo_actual')
            capa_estac = request.form.get('capa_estac', '')
            capa_hab = request.form.get('capa_hab', '')
            capa_terreno = request.form.get('capa_terreno', '')
            capa_const = request.form.get('capa_const', '')
            escala_manual = request.form.get('escala_manual', 'auto')
            ruta_archivo = os.path.join(app.config['UPLOAD_FOLDER'], archivo_actual)

            if os.path.exists(ruta_archivo):
                capas_disponibles, _, _, _, _, unidad_detectada = obtener_capas_dxf(ruta_archivo)
            else:
                error = "El archivo temporal expiró. Por favor súbelo de nuevo."

        if archivo_actual and not error and accion in ['subir', 'mapear']:
            ruta_archivo = os.path.join(app.config['UPLOAD_FOLDER'], archivo_actual)
            try:
                resultados, svg_plano, unidad_detectada = auditar_plano(
                    ruta_archivo, capa_estac, capa_hab, capa_terreno, capa_const, escala_manual, municipio_actual
                )

                if len(resultados) > 0:
                    aprobados = sum(1 for r in resultados if r['cumple'])
                    rechazados = len(resultados) - aprobados
                    fecha_actual = datetime.now().strftime("%Y-%m-%d %H:%M")

                    conn = sqlite3.connect(DB_NAME)
                    cursor = conn.cursor()
                    cursor.execute(
                        'INSERT INTO historial (archivo, fecha, total_elementos, aprobados, rechazados) VALUES (?, ?, ?, ?, ?)',
                        (archivo_actual, fecha_actual, len(resultados), aprobados, rechazados)
                    )
                    conn.commit()
                    conn.close()
            except Exception as e:
                error = f"Error al auditar geometría: {str(e)}"

    conn = sqlite3.connect(DB_NAME)
    conn.row_factory = sqlite3.Row
    historial = conn.execute('SELECT * FROM historial ORDER BY id DESC LIMIT 5').fetchall()
    conn.close()

    normas_vigentes = obtener_normas_vigentes(municipio_actual)

    return render_template(
        'index.html',
        resultados=resultados,
        svg_plano=svg_plano,
        archivo_actual=archivo_actual,
        capas_disponibles=capas_disponibles,
        capa_estac=capa_estac,
        capa_hab=capa_hab,
        capa_terreno=capa_terreno,
        capa_const=capa_const,
        escala_manual=escala_manual,
        unidad_detectada=unidad_detectada,
        historial=historial,
        normas_vigentes=normas_vigentes,
        lista_municipios=lista_municipios,
        municipio_actual=municipio_actual,
        error=error
    )

@app.route('/descargar_pdf', methods=['POST'])
def descargar_pdf():
    archivo_actual = request.form.get('archivo_actual', '')
    capa_estac = request.form.get('capa_estac', '')
    capa_hab = request.form.get('capa_hab', '')
    capa_terreno = request.form.get('capa_terreno', '')
    capa_const = request.form.get('capa_const', '')
    escala_manual = request.form.get('escala_manual', 'auto')
    municipio_actual = request.form.get('municipio', '')

    ruta_archivo = os.path.join(app.config['UPLOAD_FOLDER'], archivo_actual)
    if not archivo_actual or not os.path.exists(ruta_archivo):
        return "El archivo expiró. Por favor vuelve a subirlo para generar el PDF.", 400

    pdf_buffer = generar_reporte_pdf(
        ruta_archivo, capa_estac, capa_hab, capa_terreno, capa_const, escala_manual, municipio_actual
    )
    nombre_pdf = f"Dictamen_{os.path.splitext(archivo_actual)[0]}.pdf"
    return send_file(
        pdf_buffer,
        as_attachment=True,
        download_name=nombre_pdf,
        mimetype='application/pdf'
    )

init_db()

if __name__ == '__main__':
    app.run(debug=True)