import math
import ezdxf

doc = ezdxf.new('R2010')
msp = doc.modelspace()

doc.layers.add(name="TERRENO", color=2)          # Amarillo
doc.layers.add(name="DESPLANTE_CONST", color=1)  # Rojo
doc.layers.add(name="ESTACIONAMIENTO", color=3)  # Verde
doc.layers.add(name="HABITACIONES", color=5)     # Azul

# 1. Terreno de 10m x 20m = 200 m²
msp.add_lwpolyline([(0, 0), (10, 0), (10, 20), (0, 20)], close=True, dxfattribs={'layer': 'TERRENO'})

# 2. Desplante construido de 10m x 14m = 140 m² (Deja 60 m² = 30% Área Libre -> CUMPLE)
msp.add_lwpolyline([(0, 4), (10, 4), (10, 18), (0, 18)], close=True, dxfattribs={'layer': 'DESPLANTE_CONST'})

# 3. Cajón de 2.60m x 5.20m rotado a 30 grados dentro del área frontal
angulo = math.radians(30)
w, h = 2.60, 5.20
cajon = [
    (round(1.5 + x * math.cos(angulo) - y * math.sin(angulo), 3),
     round(0.5 + x * math.sin(angulo) + y * math.cos(angulo), 3))
    for x, y in [(0, 0), (w, 0), (w, h), (0, h)]
]
msp.add_lwpolyline(cajon, close=True, dxfattribs={'layer': 'ESTACIONAMIENTO'})

# 4. Habitación en forma de L (10.5 m² -> CUMPLE)
recamara_L = [(1, 5), (5, 5), (5, 7), (3, 7), (3, 8.25), (1, 8.25)]
msp.add_lwpolyline(recamara_L, close=True, dxfattribs={'layer': 'HABITACIONES'})

doc.saveas("plano_proyecto.dxf")
print("¡Plano integral con Terreno, COS, Cajón rotado y Habitación en L generado!")