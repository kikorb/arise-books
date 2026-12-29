# Arise · Libros

Libros de dominio público que la app **Arise** ofrece para descargar desde la Biblioteca. La idea es que quepan muchos sin agrandar el APK: la app lee `manifest.json` y baja el archivo que elijas.

El criterio es **lectura espiritual**: Evangelios, vida de Cristo, santos y clásicos de la vida interior. Las novelas y la literatura general no van aquí (para eso está importar tu propio ePub).

## Cómo funciona

- `manifest.json` es el catálogo. Cada entrada describe un libro con `id`, `titulo`, `autor`, `idioma`, `archivo`, `formato`, `descripcion` y `fuente`.
- `books/` guarda los archivos. Un libro es un `.epub` (o un `.txt` con `formato: "txt"`).
- La app pide `https://raw.githubusercontent.com/kikorb/arise-books/main/manifest.json`, guarda una copia en el teléfono y sigue funcionando sin red.

## Añadir un libro

1. Copia el archivo a `books/` con un nombre en minúsculas y sin espacios (`mi-libro.epub`).
2. Añade la entrada a `manifest.json`, respetando el `id` (sin espacios) y la ruta en `archivo`.
3. Commit, push. La app lo ve la próxima vez que abras el catálogo.

## Generar ePubs

Los libros generados viven en `tools/`: `build.py` trae el texto de archive.org o
Wikisource, lo limpia (marcas de OCR, notas al pie, encabezados repetidos) y lo
parte en capítulos; `mkbook.py` empaqueta el ePub. Para construir o reconstruir:

```sh
ARISE_CACHE=/tmp python3 tools/build.py build            # todos los libros
ARISE_CACHE=/tmp python3 tools/build.py build <slug>     # solo alguno
```

`ARISE_CACHE` guarda los textos crudos en disco (no hay que volver a descargarlos).
El resultado queda en `build/` (no se versiona); de ahí se copia a `books/`.

Los libros del proyecto (Confesiones, La imitación de Cristo, Historia de un alma y la Biblia) van bundled dentro del APK; este repo es solo para lo que se descarga.