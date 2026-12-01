V6 incorpora respaldo automático de modelos en las consultas de IA.

- Modelo principal configurable; respaldos gemini-3.8-flash y gemini-3.6-flash, con imágenes de entrada y salida JSON.
- Opción para activar/desactivar respaldos en Configurar IA. Cambia ante errores temporales o modelo no encontrado; máximo un intento por modelo y grupo.
- No intenta sortear cuota agotada (429), claves incorrectas ni errores de permisos.
- Muestra el modelo utilizado. Prefiere el respaldo que funciona durante el resto de esa ejecución.
- Conserva las correcciones manuales confirmadas, el botón de activación y la exportación Por capa.

Descarga **PAVIMENTA_V6_Windows_x64.zip** y extrae toda la carpeta. Los modelos requieren acceso y cuota en tu cuenta. El respaldo no garantiza disponibilidad ni gratuidad. Los intentos adicionales pueden consumir cuota. Pruebas automáticas con respuestas simuladas; la conexión real se realiza con tu clave desde el ejecutable.
