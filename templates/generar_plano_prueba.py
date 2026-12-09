import ezdxf

doc = ezdxf.new('R2010')
msp = doc.modelspace()

doc.layers.add(name="ESTACIONAMIENTO", color=3)  # Verde
doc.layers.add(name="HABITACIONES", color=5)     # Azul

cajon_puntos = [(0, 0), (2.20, 0), (2.20, 5.00), (0, 5.00)]
msp.add_lwpolyline(cajon_puntos, close=True, dxfattribs={'layer': 'ESTACIONAMIENTO'})

recamara_puntos = [(5, 0), (8.00, 0), (8.00, 3.50), (5, 3.50)]
msp.add_lwpolyline(recamara_puntos, close=True, dxfattribs={'layer': 'HABITACIONES'})

doc.saveas("plano_proyecto.dxf")
print("¡Archivo 'plano_proyecto.dxf' generado con éxito!")
