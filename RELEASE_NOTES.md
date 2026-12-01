V5 incorpora IA opcional con clave propia de Gemini, directamente desde el ejecutable.

- **Configurar IA**: clave oculta, modelo editable y consulta de modelos disponibles. Clave de sesión o guardada con cifrado para el usuario de Windows.
- **Proponer pavimentos con IA**: se activa únicamente al pulsar el botón y confirmar que has revisado los cierres. Muestra los recintos y las consultas previstas; permite añadir indicaciones.
- Gemini recibe vistas numeradas y datos de bordes/recintos. La aplicación valida la respuesta y muestra propuestas sin confirmar automáticamente. Las zonas de valoración baja quedan pendientes.
- **Actuar de nuevo con IA** permite repetir. Por defecto conserva todos los recintos confirmados y las correcciones manuales. Puedes corregir pocos errores a mano o liberar zonas para otra consulta.
- Deshacer una propuesta completa y cancelar consultas. Un fallo o respuesta inválida conserva el trabajo anterior.
- Se mantiene la exportación CAD Por capa y el reconocimiento APARCAM_LIN de las versiones anteriores.

Descarga **PAVIMENTA_V5_Windows_x64.zip**, extrae toda la carpeta y abre **PAVIMENTA.exe**. Configura tu clave en la propia aplicación; no hace falta Vercel.

La consulta envía vistas del plano y metadatos de los recintos a Gemini y puede consumir cuota. La IA clasifica recintos existentes; no cierra huecos ni inventa límites. Las pruebas de API de esta entrega son simuladas: la primera consulta real se realiza con tu clave desde el ejecutable.
