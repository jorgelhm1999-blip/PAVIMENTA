# PAVIMENTA V19

Beta de escritorio para Windows que delimita y sombrea pavimentos de proyectos de urbanización a partir de capas normalizadas de un DXF/DWG.

**[Descargar versiones](https://github.com/jorgelhm1999-blip/PAVIMENTA/releases)** · El paquete de aplicación se llama **PAVIMENTA_V19_Windows_x64.zip**. Extraer la carpeta completa y abrir `PAVIMENTA.exe`; no requiere Python. El ZIP de código fuente no es el ejecutable.

**Corregido en V3:** un contorno global abierto ya no bloquea la asignación de una isleta u otro recinto cerrado. Solo se marcan los extremos abiertos con círculos rojos. La capa de aparcamiento predeterminada es `APARCAM_LIN` (se sigue aceptando `APARCAMIENTO_LIN` para compatibilidad).

La carpeta `Ejemplos` incluye **Glorieta_contorno_abierto_V19.dxf** para comprobar la asignación sin cerrar todo el límite.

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

## Secciones constructivas y mediciones (V15)

1. Pulsa **Secciones constructivas…** y selecciona cualquier pavimento base o personalizado.
2. Añade tantas capas como necesites, ordenadas desde la superficie hacia abajo. Introduce el nombre del material y su espesor en **metros** (por ejemplo, 0,05 para 5 cm). Puedes duplicar, eliminar y reordenar filas. La vista gráfica muestra los espesores relativos.
3. Selecciona la explanada compactada E1, E2 o E3 de esa sección y guarda. La explanada se mide en m²: su categoría no determina un espesor. Si hay una capa de suelo tratado o seleccionado de espesor definido, añádela explícitamente.
4. Abre **Mediciones m² / m³**. Se muestran superficies por calle y pavimento, desglose de capas y totales por material tanto del proyecto como por calle. Cada volumen geométrico es el área horizontal confirmada multiplicada por el espesor de la capa. No se asigna volumen a recintos sin sección ni a los no confirmados o excluidos.
5. Exporta el libro Excel (.xlsx) con mediciones por calle, desglose de capas, superficies y total del proyecto; también puedes elegir los tres CSV. Al exportar CAD se generan ambos formatos. El CSV general del dibujo incorpora también el espesor total, volumen y explanada por recinto.

Los proyectos guardan las secciones y sus tipos de explanada. Un CAD nuevo comienza sin secciones de otro proyecto; los proyectos anteriores se pueden abrir y completar. El volumen es teórico de capas colocadas de espesor uniforme, sin factores de compactación, mermas o correcciones por pendientes. Las superficies se calculan en planta.

Los cierres muestran el extremo de captura en verde (azul para proyección sobre una línea) y la vista previa del segmento. Radio de captura: 10 píxeles. **Nombres de pavimentos…** modifica nombres sin alterar su función interna para IA. Los tipos personalizados tienen capas independientes.

## IA opcional en V5 · EXE + clave propia de Gemini

1. Pulsa **Configurar IA…**, introduce tu clave de [Google AI Studio](https://aistudio.google.com/apikey) y elige un modelo con visión y salida JSON. **Comprobar clave y consultar modelos** recupera los disponibles para tu cuenta; el identificador también es editable. Modelo inicial: `gemini-4-hydrogen`, según la documentación consultada para esta entrega. Si tu cuenta no dispone de él, consulta los modelos y selecciona otro compatible.
2. Revisa y completa los cierres que necesites. La IA no se ejecuta al abrir un dibujo, corregirlo o añadir cierres.
3. Pulsa **Proponer pavimentos con IA**. Verás el número de recintos y consultas, los extremos abiertos detectados y un cuadro para indicaciones opcionales. Marca **He revisado los cierres…** para habilitar **Ejecutar IA**.
4. Al terminar aparecen propuestas de pavimentos, sin confirmarse automáticamente. La valoración alta/media/baja es una apreciación del modelo, no una probabilidad calibrada. Las propuestas de confianza baja quedan **Sin asignar**.
5. Revisa y confirma lo correcto. Corrige a mano lo que haga falta. Puedes pulsar **Actuar de nuevo con IA**: por defecto se conservan todos los recintos confirmados, incluidas tus correcciones manuales. Para volver a analizar uno confirmado, asígnalo a **Sin asignar** o desmarca **Conservar recintos confirmados** antes de consultar.
6. **Deshacer último cambio** permite revertir una propuesta IA completa o una asignación manual. Puedes cancelar una consulta; la petición en curso puede tardar hasta su límite de espera en terminar, y se descarta su resultado.

Cada grupo de hasta 24 recintos envía directamente a la API de Gemini dos PNG numerados (vista general y detalle), categorías de bordes, superficies, coordenadas relativas y relaciones entre recintos. No se envía el archivo DWG/DXF completo ni su ruta, aunque las imágenes y metadatos contienen información del proyecto. Los colores de las líneas en esas imágenes representan capas de borde; las propuestas no confirmadas anteriores no se usan como relleno para orientar artificialmente al modelo.

La aplicación valida IDs y categorías y aplica el resultado solamente cuando todos los grupos han terminado correctamente. Una respuesta inválida, un fallo de cuota/red o una cancelación conservan las asignaciones anteriores. Máximo de esta beta: 500 recintos por ejecución. La IA clasifica regiones existentes: no crea límites nuevos ni repara bordes por su cuenta.

La clave permanece en memoria hasta cerrar la aplicación. Opcionalmente puede recordarse con **cifrado DPAPI para el usuario de Windows actual**. No se incluye en el repositorio, el ejecutable, los proyectos guardados ni los registros. El modelo elegido sí se recuerda. No se necesita Vercel.

La consulta requiere conexión y puede consumir cuota de tu API. No hay consultas automáticas al abrir o editar. V6 puede probar modelos de respaldo en una consulta iniciada por el usuario. Las pruebas de esta entrega simulan las respuestas de Gemini y comprueban el flujo de peticiones, las imágenes, la validación y la interfaz. **No se ha realizado una consulta real con una clave del usuario**; la primera prueba real se hace desde el ejecutable con tu clave, modelo y plano.

Referencias de implementación: [GenerateContent REST](https://ai.google.dev/api/generate-content), [visión](https://ai.google.dev/gemini-api/docs/generate-content/image-understanding), [salida estructurada](https://ai.google.dev/gemini-api/docs/generate-content/structured-output).

## DWG y Civil 3D

DXF funciona sin conversor. Para DWG se necesita [ODA File Converter](https://www.opendesign.com/guestfiles/oda_file_converter) instalado por el usuario; se detecta en `Program Files/ODA` o se selecciona su ejecutable desde Ajustes. No se distribuye ODA ni se necesita una clave API.

Se trabaja sobre líneas, arcos, círculos, elipses, splines y polilíneas del espacio modelo, incluidos bloques insertados. Las XREF no vinculadas se avisan y deben incorporarse/exportarse; los objetos proxy de Civil 3D no se interpretan. La salida contiene los sombreados y límites confirmados, para incorporarlos al original conservando sus objetos y estilos.

## Limitaciones que conviene probar en esta beta

- **Ambigüedad de lados:** una capa de borde y el sentido de una polilínea no determinan qué pavimento existe a cada lado. La inferencia sigue la sucesión de bordes desde la calzada; recorridos contradictorios y zonas sin información quedan pendientes. Dos límites consecutivos de la misma clase pueden necesitar asignación manual.
- **Geometría incompleta:** una separación ausente puede unir dos pavimentos. Se detectan tramos colgantes, pero no puede deducirse toda la intención del dibujo. Se pueden trazar cierres o corregir el CAD y abrirlo de nuevo.
- **Tolerancias:** por defecto se ajustan extremos hasta 2 cm en la copia de cálculo. La pantalla y los avisos muestran el resultado del ajuste; no se alteran las entidades originales. Verificar unidades antes de analizar.
- **Curvas:** se discretizan con desviación máxima configurada (1 cm por defecto); los HATCH y límites de salida contienen segmentos y no son asociativos. Las mediciones corresponden a esa discretización.
- **Contorno:** cuando está completamente cerrado, recorta todos los recintos al límite de actuación. Si falta o está abierto, se permite trabajar con las regiones finitas que realmente delimitan las líneas del dibujo, sin inventar una envolvente ni rellenar espacio abierto. Ese modo no garantiza el límite global: hay que revisar los recintos y confirmar la exportación parcial. Se conservan las exclusiones anidadas que sí estén definidas por bucles cerrados.
- **Planta:** proyección XY. Revisar la coincidencia entre superficies que difieran en Z. No interpreta espacio papel.
- **Patrones:** SOLID, ANSI31, ANSI32 y AR-CONC; patrón/escala/ángulo globales en V5 y editables por capa en AutoCAD. El color de vista previa es una ayuda para revisar; el patrón elegido se aplica al exportar.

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

La fuente de versión es el archivo `VERSION`. Para una nueva entrega: incrementar al siguiente número libre (`V9`, `V10`…), actualizar la documentación y las notas de versión; enviar a `main`. El flujo crea el tag y la Release con ese nombre. Una versión ya publicada en otro commit no se reemplaza: debe incrementarse. Una reejecución del mismo commit permite volver a subir su paquete.

Para analizar un fallo: indicar la versión, qué zonas deberían quedar sombreadas y facilitar un DXF recortado con las capas afectadas. El registro local está en `.pavimenta/pavimenta.log`, dentro de la carpeta de usuario.


V6 · MODELOS DE RESPALDO
Configurar IA permite activar/desactivar los respaldos gemini-3.8-flash y gemini-3.6-flash. Se prueba el siguiente ante HTTP 404, 408, 500, 502, 503 o 504; máximo tres intentos por grupo, sin bucles. Un 429 de cuota, un problema de clave o permisos detiene la consulta. Los intentos pueden consumir cuota y los respaldos requieren disponibilidad y acceso en tu cuenta; no garantizan acceso gratuito. La aplicación muestra el modelo consultado y los modelos que produjeron el resultado. Una vez funciona un respaldo se prefiere para los grupos siguientes de esa ejecución.

Estos modelos reciben imágenes y devuelven texto estructurado JSON. La salida Text es la adecuada: los sombreados los crea el motor CAD, no un generador de imágenes. Referencias: https://ai.google.dev/gemini-api/docs/models/gemini-3.8-flash y https://ai.google.dev/gemini-api/docs/models/gemini-3.6-flash

Al abrir un CAD, selecciona las capas reales y asigna una función a cada una. Varias capas pueden compartir función. Ignorar excluye la capa del análisis. La selección se guarda en el proyecto.

Tipos de pavimento… permite crear acabados con su propia capa y una función para IA. Los números de los recintos sombreados se exportan como texto en PAV_NODOS_TXT.

V11: los límites de sombreados conservan arcos circulares de origen en tramos reconocidos. El análisis y las mediciones siguen usando la tolerancia de discretización. Se propone la corona de acera incluso con contorno general abierto.

Calles: crea una calle con nombre y pulsa los sombreados confirmados para asignarlos. «Sin calle» quita la asignación. El CSV incluye Calle. En la exportación, puedes marcar «Agrupar sombreados por calles en CAD» (por defecto desactivado).

En Calles, la trama diagonal muestra los sombreados de la calle activa. «Quitar de esta calle» desasigna por clic y «Cambiar nombre…» conserva los grupos y las mediciones. La trama solo se ve en pantalla.

V14: «Tipos de pavimento…», junto a la herramienta activa, permite crear varios acabados en el mismo catálogo, con colores y capas DXF independientes. «Recuperar recinto» comprueba el hueco al hacer clic: si está cerrado pero excluido, lo incorpora individualmente; si no está cerrado, indica los extremos abiertos cercanos. Guarda el proyecto para conservar los recintos recuperados.

V17 · Materiales y bordillos manuales

En Secciones constructivas, elige el material de cada capa en el desplegable o escribe uno propio. El catálogo común fija su unidad: los dos riegos ECI y ECR-1 y el slurry rojo óxido férrico no admiten espesor y se miden en m². Las mezclas AC22 y AC16 del catálogo, la losa de hormigón 60x40 y los tres adoquines 10x20 conservan espesor y se miden en m². Los hormigones y zahorras restantes del catálogo se miden en m³. Para materiales nuevos se puede elegir m² o m³. La explanada sigue en m².

El volumen geométrico del paquete incluye todas las capas con espesor. Para presupuestar utiliza Unidad y Medición del desglose de capas o del resumen de materiales. Cada riego y cada capa de slurry suma la superficie completa del recinto por cada aparición en la sección. Los nombres libres antiguos no reconocidos mantienen su unidad anterior: revisa las equivalencias en el desplegable.

En Bordillos elige II, III, IV o VI. Al acercarte se previsualiza el tramo entre extremos o cruces: verde para marcar o cambiar tipo, rojo para quitar. Repite el clic con el mismo tipo para desmarcarlo o usa Quitar por clic. Dividir permite limitar una parte ya marcada. Ctrl+Z deshace la última operación de la herramienta. Se conservan las marcas manuales al guardar el proyecto. El CAD incluye capas BORDILLO_II, BORDILLO_III, BORDILLO_IV y BORDILLO_VI según las marcas. El resumen de materiales incluye metros por tipo únicamente para el proyecto, sin reparto por calles.

V18 · Excel de mediciones

El libro Excel contiene cuatro hojas: Mediciones por calle (partida, unidad y cantidad agrupadas), Desglose de capas (calle, pavimento, orden, material, espesor, superficie, unidad y cantidad), Superficies (control de recintos y secciones sin definir) y Total proyecto (incluye bordillos en metros lineales). Los recintos confirmados sin calle se muestran como Sin calle. Las cantidades son números con filtros y encabezados fijos.

V19 · Revisión de calles

En la pestaña Calles, selecciona «Sin calle»: los pavimentos confirmados sin calle asignada aparecen en rojo intenso. Al asignarlos a una calle dejan de aparecer en rojo. Las calles con nombre mantienen su trama de rayas; el resaltado es solo visual y no cambia los colores ni las mediciones de exportación.
