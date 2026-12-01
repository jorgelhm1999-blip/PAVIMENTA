V4 corrige el color de los sombreados exportados a CAD.

- Todos los HATCH se exportan con color **Por capa (BYLAYER)**, incluidos los sólidos y los patrones ANSI31, ANSI32 y AR-CONC.
- Se conservan los colores de las capas **PAV_SOMB_*** y **PAV_LIM_***. Los sombreados ya no llevan blanco/negro forzado.
- Cambiar el color de una capa en AutoCAD cambia el de sus sombreados. Los límites también quedan Por capa.
- Se mantienen las correcciones de V3: trabajo con contorno abierto, cierres manuales y capa APARCAM_LIN.

Descarga **PAVIMENTA_V4_Windows_x64.zip**, extrae toda la carpeta y abre **PAVIMENTA.exe**. Vuelve a exportar el CAD desde esta versión para obtener las propiedades corregidas.

La comprobación automática revisa el color de los HATCH en los DXF guardados y reabiertos para los cuatro patrones, y también comprueba el ejecutable Windows antes de publicarse.
