# PAVIMENTA V4

Beta de escritorio para Windows que delimita y sombrea pavimentos de proyectos de urbanización a partir de capas normalizadas de un DXF/DWG.

**[Descargar versiones](https://github.com/jorgelhm1999-blip/PAVIMENTA/releases)** · El paquete de aplicación se llama **PAVIMENTA_V4_Windows_x64.zip**. Extraer la carpeta completa y abrir `PAVIMENTA.exe`; no requiere Python. El ZIP de código fuente no es el ejecutable.

**Corregido en V3:** un contorno global abierto ya no bloquea la asignación de una isleta u otro recinto cerrado. Solo se marcan los extremos abiertos con círculos rojos. La capa de aparcamiento predeterminada es `APARCAM_LIN` (se sigue aceptando `APARCAMIENTO_LIN` para compatibilidad).

La carpeta `Ejemplos` incluye **Glorieta_contorno_abierto_V4.dxf** para comprobar la asignación sin cerrar todo el límite.

**V4:** todos los HATCH exportados tienen color **Por capa (BYLAYER)**, tanto sólidos como con patrón. Mantienen los colores de las capas PAV_SOMB_*; cambiar el color de una capa en AutoCAD actualiza sus sombreados.

## Qué hace

| Capa de origen | Uso |
| --- | --- |
| `ACERA_LIN` | Borde de acera, incluidos anillos de glorieta |
| `ISLETA_LIN` | Bordes de isletas |
| `MEDIANA_LIN` | Bordes de medianas |
| `APARCAM_LIN` | Bordes de aparcamiento |
| `CARRIL BICI_LIN` | Bordes de carril bici |
| `CONTORNO_LIN` | Límite cerrado de la actuación |
| `CIERRE_LIN` | Separadores auxiliares opcionales |

La calzada se propone a partir de los recintos contiguos a bordes de acera. No necesita una capa de calzada. Se ignoran ejes, marcas viales y otras capas, para evitar que un paso de peatones divida un pavimento. Los nombres se pueden cambiar en Ajustes; se admiten nombres de capas con prefijos `XREF|` cuando la geometría está incorporada en el dibujo.

## Flujo de trabajo

1. Abrir **Ejemplo** o cargar un CAD de prueba. Verificar unidades en Ajustes.
2. Si CONTORNO está abierto, puedes trabajar sobre los recintos locales que sí estén cerrados. Para verificar el límite global, completar el contorno en CAD o con **Cerrar CONTORNO · dos puntos**.
3. Inspeccionar los recintos. Los círculos rojos marcan extremos abiertos; las líneas del dibujo permanecen visibles aunque todavía no cierren una zona.
4. Si hace falta, elegir **Marcar calzada y recalcular propuestas** y pulsar la calzada. La propuesta inicial usa la vecindad de recintos de acera y su superficie; no es una identificación garantizada.
5. Corregir con **Asignar · Pavimento** y un clic dentro del recinto: se sombrea inmediatamente y queda confirmado. Se puede excluir un recinto o añadir un cierre de cálculo entre dos puntos, con ajuste a líneas cercanas. Cada cierre recalcula las zonas, aunque el contorno general siga abierto.
6. Confirmar las propuestas revisadas. Los recintos pequeños se conservan como pendientes, sin descartarlos de forma silenciosa. Los recintos sin confirmar no se exportan.
7. Exportar DXF/DWG e informe CSV de todos los recintos, incluidos los pendientes y excluidos. El DXF contiene `HATCH` reales y polilíneas cerradas en capas `PAV_SOMB_*` / `PAV_LIM_*`, en las coordenadas del origen. Si el contorno está abierto, la exportación avisa de que se trata de recintos locales y el CSV indica que el límite global no se ha verificado.
8. Insertar el resultado en el dibujo original en **0,0,0; escala 1; giro 0**, comprobando las unidades de inserción. El archivo original no se modifica.

En la glorieta sintética incluida, desde el centro: **ISLETA → anillo ACERA → CALZADA → ACERA exterior**. Se incluyen aparcamiento, mediana y carril bici. El ejemplo no es una digitalización de la captura del proyecto.

**Guardar proyecto** conserva asignaciones, ajustes y cierres en `.pavimenta.json`. Mantener el CAD junto al proyecto en su ubicación relativa. Si cambia su contenido, se impide aplicar asignaciones antiguas a geometrías nuevas; debe recalcularse abriéndolo como CAD nuevo. Al añadir cierres, solo se recuperan asignaciones cuya geometría no cambió.

## DWG y Civil 3D

DXF funciona sin conversor. Para DWG se necesita [ODA File Converter](https://www.opendesign.com/guestfiles/oda_file_converter) instalado por el usuario; se detecta en `Program Files/ODA` o se selecciona su ejecutable desde Ajustes. No se distribuye ODA ni se necesita una clave API.

Se trabaja sobre líneas, arcos, círculos, elipses, splines y polilíneas del espacio modelo, incluidos bloques insertados. Las XREF no vinculadas se avisan y deben incorporarse/exportarse; los objetos proxy de Civil 3D no se interpretan. La salida contiene solamente los sombreados y límites, para incorporarlos al original conservando sus objetos y estilos.

## Limitaciones que conviene probar en esta beta

- **Ambigüedad de lados:** una capa de borde y el sentido de una polilínea no determinan qué pavimento existe a cada lado. La inferencia sigue la sucesión de bordes desde la calzada; recorridos contradictorios y zonas sin información quedan pendientes. Dos límites consecutivos de la misma clase pueden necesitar asignación manual.
- **Geometría incompleta:** una separación ausente puede unir dos pavimentos. Se detectan tramos colgantes, pero no puede deducirse toda la intención del dibujo. Se pueden trazar cierres o corregir el CAD y abrirlo de nuevo.
- **Tolerancias:** por defecto se ajustan extremos hasta 2 cm en la copia de cálculo. La pantalla y los avisos muestran el resultado del ajuste; no se alteran las entidades originales. Verificar unidades antes de analizar.
- **Curvas:** se discretizan con desviación máxima configurada (1 cm por defecto); los HATCH y límites de salida contienen segmentos y no son asociativos. Las mediciones corresponden a esa discretización.
- **Contorno:** cuando está completamente cerrado, recorta todos los recintos al límite de actuación. Si falta o está abierto, se permite trabajar con las regiones finitas que realmente delimitan las líneas del dibujo, sin inventar una envolvente ni rellenar espacio abierto. Ese modo no garantiza el límite global: hay que revisar los recintos y confirmar la exportación parcial. Se conservan las exclusiones anidadas que sí estén definidas por bucles cerrados.
- **Planta:** proyección XY. Revisar la coincidencia entre superficies que difieran en Z. No interpreta espacio papel.
- **Patrones:** SOLID, ANSI31, ANSI32 y AR-CONC; patrón/escala/ángulo globales en V4 y editables por capa en AutoCAD. El color de vista previa es una ayuda para revisar; el patrón elegido se aplica al exportar.

La V3 incluye pruebas con contornos abiertos, asignación mediante clic real, cierres manuales, aparcamiento APARCAM_LIN y proyectos antiguos. La validación del trazado, capas y criterios del proyecto requiere un **DWG/DXF real**, además de la captura de referencia.

## Desarrollo y compilación

Python 3.12. Dependencias fijadas en `requirements*.txt`.

```bash
python -m pip install -r requirements-dev.txt
python -m pytest -q
python main.py
```

En Windows, generar el ZIP portátil con:

```powershell
./tools/build_windows.ps1
```

El script compila con PyInstaller, crea el icono, incluye dos ejemplos y comprueba **el ejecutable Windows generado** con una carga, cálculo, exportación DXF y apertura de interfaz sin pantalla. Comprueba también la asignación y exportación de una isleta con CONTORNO abierto. Si falla, no se empaqueta ni publica.

GitHub Actions ejecuta las pruebas y genera el paquete en cada cambio de `main`. Tras pasar las comprobaciones publica una beta de GitHub con el ZIP en Assets. Los resultados parciales de un workflow fallido no se publican como versión.

## Versiones V1, V2, V3…

La fuente de versión es el archivo `VERSION`. Para una nueva entrega: incrementar a `V5`, actualizar la documentación y las notas de versión; enviar a `main`. El flujo crea el tag y la Release con ese nombre. Una versión ya publicada en otro commit no se reemplaza: debe incrementarse. Una reejecución del mismo commit permite volver a subir su paquete.

Para analizar un fallo: indicar la versión, qué zonas deberían quedar sombreadas y facilitar un DXF recortado con las capas afectadas. El registro local está en `.pavimenta/pavimenta.log`, dentro de la carpeta de usuario.
