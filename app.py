import os
import sqlite3
from datetime import datetime
from flask import Flask, render_template, request
from werkzeug.utils import secure_filename
from auditor import auditar_plano

app = Flask(__name__)
app.config['UPLOAD_FOLDER'] = 'uploads'
os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)

DB_NAME = 'auditorias.db'

def init_db():
    """Crea la base de datos SQLite automáticamente si no existe."""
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
    resultados = None
    svg_plano = None
    archivo_actual = None
    error = None

    if request.method == 'POST':
        if 'plano' not in request.files:
            error = "No se seleccionó ningún archivo."
        else:
            file = request.files['plano']
            if file.filename == '':
                error = "El archivo no tiene nombre."
            elif not file.filename.lower().endswith('.dxf'):
                error = "Solo se permiten archivos con extensión .dxf"
            else:
                filename = secure_filename(file.filename)
                ruta_temporal = os.path.join(app.config['UPLOAD_FOLDER'], filename)
                file.save(ruta_temporal)

                try:
                    resultados, svg_plano = auditar_plano(ruta_temporal)
                    archivo_actual = filename

                    aprobados = sum(1 for r in resultados if r['cumple'])
                    rechazados = len(resultados) - aprobados
                    fecha_actual = datetime.now().strftime("%Y-%m-%d %H:%M")

                    conn = sqlite3.connect(DB_NAME)
                    cursor = conn.cursor()
                    cursor.execute(
                        'INSERT INTO historial (archivo, fecha, total_elementos, aprobados, rechazados) VALUES (?, ?, ?, ?, ?)',
                        (filename, fecha_actual, len(resultados), aprobados, rechazados)
                    )
                    conn.commit()
                    conn.close()
                except Exception as e:
                    error = f"Error al leer el plano DXF: {str(e)}"
                finally:
                    if os.path.exists(ruta_temporal):
                        os.remove(ruta_temporal)

    conn = sqlite3.connect(DB_NAME)
    conn.row_factory = sqlite3.Row
    historial = conn.execute('SELECT * FROM historial ORDER BY id DESC LIMIT 5').fetchall()
    conn.close()

    return render_template(
        'index.html',
        resultados=resultados,
        svg_plano=svg_plano,
        archivo_actual=archivo_actual,
        historial=historial,
        error=error
    )

if __name__ == '__main__':
    init_db()
    app.run(debug=True)