# PAVIMENTA V14

Beta de escritorio para Windows que delimita y sombrea pavimentos de proyectos de urbanización a partir de capas normalizadas de un DXF/DWG.

**[Descargar versiones](https://github.com/jorgelhm1999-blip/PAVIMENTA/releases)** · El paquete de aplicación se llama **PAVIMENTA_V14_Windows_x64.zip**. Extraer la carpeta completa y abrir `PAVIMENTA.exe`; no requiere Python. El ZIP de código fuente no es el ejecutable.

**Corregido en V3:** un contorno global abierto ya no bloquea la asignación de una isleta u otro recinto cerrado. Solo se marcan los extremos abiertos con círculos rojos. La capa de aparcamiento predeterminada es `APARCAM_LIN` (se sigue aceptando `APARCAMIENTO_LIN` para compatibilidad).

La carpeta `Ejemplos` incluye **Glorieta_contorno_abierto_V14.dxf** para comprobar la asignación sin cerrar todo el límite.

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

## Bordillos, extremos y nombres (V8)

Después de revisar los pavimentos, abre la pestaña **Bordillos** y pulsa **Generar / actualizar bordillos**. La propuesta utiliza la función interna de los recintos, no el nombre de su acabado ni toda una capa indiscriminadamente.

| Encuentro | Propuesta |
| --- | --- |
| Acera–calzada | III |
| Acera–aparcamiento | III |
| Mediana–calzada | III |
| Carril bici–acera | VI |
| Calzada–aparcamiento | IV |
| CONTORNO en contacto con acera (trasdós) | IV |
| Perímetro de isleta circular (revisar como glorieta) | VI |

Las divisiones interiores de parcelas en CONTORNO_LIN, sin contacto con una acera, no generan bordillo. Una isleta circular es solo una candidata a glorieta; la propuesta necesita revisión. No se asignan automáticamente tipos II ni IX-A/B/C, ni se convierten los pasos elevados en pasos rebajados.

- Selecciona un bordillo en el plano o en la tabla. El tramo se resalta. **Aplicar tipo** cambia y confirma su tipo; **Quitar seleccionado** lo descarta y lo marca tachado en la tabla. La casilla **Quitados** permite verlo y recuperarlo con **Aplicar tipo**.
- **Quitar bordillo · clic en dibujo** activa una herramienta persistente: el botón queda marcado y el tramo bajo el cursor se resalta en rojo antes de pulsar. Cada clic quita únicamente el tramo resaltado; no hace falta seleccionarlo y volver al panel. La tolerancia de selección es de 14 píxeles, independiente del zoom. El bordillo desaparece (salvo que actives **Quitados**, que lo muestra gris y punteado). La línea del CAD de origen se conserva; el tramo quitado no se exporta ni vuelve al regenerar. **Ctrl+Z** o **Deshacer edición de bordillos** recupera el último cambio; **Esc** sale de la herramienta y **Supr** quita el bordillo seleccionado. Un clic en vacío no modifica la selección anterior.
- **Dividir tramo en el dibujo** corta en el punto pulsado, conservando el trazado curvo discretizado. Después puedes eliminar o reasignar solo una parte.
- **Añadir desde línea existente** incorpora la geometría de una línea de origen con el tipo elegido; **Añadir tramo · dos puntos** permite trazar una recta con ajuste a extremos/líneas. **Deshacer edición de bordillos** revierte la última operación de bordillos.
- Confirma individualmente o con **Confirmar todos los bordillos…**. Al exportar se incluyen únicamente los activos confirmados, en `BORDILLO_II`, `BORDILLO_III`, `BORDILLO_IV`, `BORDILLO_VI`, `BORDILLO_IX-A`, `BORDILLO_IX-B` y `BORDILLO_IX-C`, según los tipos usados, con color Por capa. El informe `*_bordillos.csv` recoge longitudes en metros y estado de todos los tramos.
- La regeneración conserva las decisiones manuales, incluso supresiones y divisiones. Si cambias los pavimentos o los cierres, actualiza los bordillos y revisa también las decisiones manuales conservadas antes de exportar. Puedes desmarcar **Incluir bordillos confirmados** para exportar solo pavimentos.
- Los cierres y el trazado de dos puntos muestran un marcador verde de extremo (azul para proyección sobre línea), con un radio de captura de 10 píxeles independiente del zoom. Se priorizan extremos incluso si otra línea pasa más cerca. Un segmento provisional muestra el cierre antes del segundo clic.
- **Nombres de pavimentos…** cambia los nombres de los acabados sin alterar sus funciones internas: `ACERA → Loseta hidráulica`, `MEDIANA → Adoquín color crema`. La IA y los bordillos siguen utilizando ACERA/MEDIANA. El nombre aparece en la tabla, herramientas, CSV y capas de salida. Las capas sustituyen acentos y caracteres CAD no válidos; las posibles colisiones de nombres se distinguen automáticamente.

**Guardar proyecto** conserva también los nombres, tipos, confirmaciones, supresiones y divisiones de bordillos. Los proyectos V1–V6 continúan siendo compatibles.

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

Se trabaja sobre líneas, arcos, círculos, elipses, splines y polilíneas del espacio modelo, incluidos bloques insertados. Las XREF no vinculadas se avisan y deben incorporarse/exportarse; los objetos proxy de Civil 3D no se interpretan. La salida contiene los sombreados, límites y bordillos confirmados, para incorporarlos al original conservando sus objetos y estilos.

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

Tipos de pavimento… permite crear acabados con su propia capa y una función para bordillos. Los números de los recintos sombreados se exportan como texto en PAV_NODOS_TXT.

V11: los límites de sombreados conservan arcos circulares de origen en tramos reconocidos. El análisis y las mediciones siguen usando la tolerancia de discretización. Se propone la corona de acera incluso con contorno general abierto.

Calles: crea una calle con nombre y pulsa los sombreados confirmados para asignarlos. «Sin calle» quita la asignación. El CSV incluye Calle y el DXF agrupa los sombreados por calle.

En Calles, la trama diagonal muestra los sombreados de la calle activa. «Quitar de esta calle» desasigna por clic y «Cambiar nombre…» conserva los grupos y las mediciones. La trama solo se ve en pantalla.

V14: «Tipos de pavimento…», junto a la herramienta activa, permite crear varios acabados en el mismo catálogo, con colores y capas DXF independientes. «Recuperar recinto» comprueba el hueco al hacer clic: si está cerrado pero excluido, lo incorpora individualmente; si no está cerrado, indica los extremos abiertos cercanos. Guarda el proyecto para conservar los recintos recuperados.
