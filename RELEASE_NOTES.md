V3 corrige el bloqueo al sombrear con CONTORNO_LIN abierto.

- Los recintos cerrados se pueden seleccionar, asignar y exportar aunque el límite general esté incompleto. Una isleta cerrada ya no depende del cierre de todo el proyecto.
- Los cierres manuales crean recintos utilizables inmediatamente y conservan las asignaciones de las zonas que no cambian.
- La geometría permanece en su color normal. Los círculos rojos señalan extremos abiertos; no se pinta todo el dibujo en rojo.
- Aparcamiento: nombre predeterminado **APARCAM_LIN**, con compatibilidad para el anterior APARCAMIENTO_LIN y los proyectos guardados.
- Aviso claro de límite global sin verificar al trabajar por recintos. El CSV también identifica esa condición. Cuando CONTORNO está cerrado se mantiene el recorte estricto a su interior.
- Incluye un ejemplo con contorno abierto para comprobar el sombreado de la isleta.

Descarga **PAVIMENTA_V3_Windows_x64.zip**, extrae la carpeta completa y abre **PAVIMENTA.exe**. No requiere Python. El programa y el ZIP se comprueban en Windows antes de publicarse; las pruebas incluyen el clic real sobre la isleta con un contorno abierto.

DXF funciona directamente. DWG requiere ODA File Converter instalado. El archivo CAD original se conserva y los sombreados se exportan por capas a un archivo aparte.
