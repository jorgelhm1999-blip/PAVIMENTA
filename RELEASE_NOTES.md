PAVIMENTA V7 incorpora bordillos editables, captura visual de extremos y nombres de pavimentos.

- Propuestas tipo III en acera–calzada y acera–aparcamiento; IV en calzada–aparcamiento y en CONTORNO en contacto con acera; VI en perímetros de isletas circulares, pendientes de revisión como glorietas.
- CONTORNO_LIN no se convierte entero en bordillo: las divisiones interiores de parcelas sin contacto con acera quedan fuera de la propuesta.
- Pestaña Bordillos: selección en plano o tabla, cambio de tipo (II, III, IV, VI, IX-A, IX-B, IX-C), Sin bordillo, división por clic, incorporación desde líneas existentes o mediante dos puntos y deshacer.
- Revisión explícita: solo se exportan los bordillos activos y confirmados, en capas BORDILLO_*. Se añade un CSV de longitudes y estado por tramo.
- La regeneración conserva las ediciones manuales, también los tramos quitados y divididos. Si cambian las superficies, se solicita actualizar los bordillos antes de exportarlos.
- Al acercar el cursor a un extremo durante un cierre o trazado manual aparece un marcador verde. La captura prioriza extremos y utiliza el mismo punto que muestra. La línea provisional anticipa el cierre.
- Nombres de pavimentos editables, independientes de la función ACERA/MEDIANA/etc. que utiliza la IA. Los nuevos nombres aparecen en la interfaz, el CSV y las capas PAV_SOMB_*/PAV_LIM_*.
- El proyecto guarda nombres y revisión de bordillos, y sigue abriendo los proyectos anteriores.

Descarga **PAVIMENTA_V7_Windows_x64.zip**, extrae toda la carpeta y abre **PAVIMENTA.exe**. El DXF original se conserva. Las curvas de salida mantienen la discretización configurada. La asignación de bordillos debe revisarse con el plano y las soluciones de proyecto; no se infieren automáticamente pasos rebajados IX a partir de los pasos elevados.
