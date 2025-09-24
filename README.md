# Robot Wikipedia: Extractor de Resúmenes de Ciudades Colombianas

Este proyecto automatiza la extracción de resúmenes de ciudades colombianas desde Wikipedia, Wikidata y otras fuentes, exportando los resultados a un Excel minimalista.

## Características

- **Extracción inteligente de resúmenes**: Obtiene resúmenes del lead de Wikipedia, secciones específicas (Clima, Economía, etc.) y fallback a Wikidata o APIs.
- **Normalización automática**: Maneja prefijos como "Ciudad de", "Municipio de", etc., insensible a mayúsculas.
- **Actualización incremental**: Agrega nuevas ciudades al Excel existente sin perder datos previos.
- **Manejo de errores**: Crea archivos con timestamp si el Excel está ocupado.
- **Modos flexibles**: Interactivo, por argumentos o desde CSV.

## Requisitos

- Python 3.11+
- Dependencias: ver `requirements.txt`

## Instalación

```bash
python -m venv .venv
# Windows
.\.venv\Scripts\activate
# macOS/Linux
source .venv/bin/activate

pip install -r requirements.txt
```

## Uso

### Modo Interactivo

```bash
python -m src.main
```

Ingresa ciudades como "Bogotá" o "Ciudad de Medellín", puedes agregar varias desde la terminal, al finalizar Deja vacío y presiona enter.

### Procesar Ciudad Específica

```bash
python -m src.main --city "Bogotá"
```

### Desde CSV

```bash
python -m src.main --input data/ciudades.csv --limit 5
```

### Opciones Avanzadas

- `--out`: Especificar archivo de salida (default: `output/ciudades_info.xlsx`)
- `--log-level DEBUG`: Más detalles en logs

## Salida

El Excel generado contiene solo 4 columnas esenciales:

- `id`: UUID único
- `ciudad`: Nombre normalizado
- `resumen`: Texto del resumen (máx. 1100 caracteres)
- `fuente_url`: Enlace a Wikipedia / google genera errores de catcha por muchas solicitudes y requiere una api key para poder gestionar las solicitudes

Si el archivo existe, se actualiza agregando nuevas filas.

## Estructura del Proyecto

- `src/main.py`: Punto de entrada principal
- `src/parse_wikipedia.py`: Parsing de HTML de Wikipedia
- `src/wikipedia_api.py`: Cliente para APIs de Wikipedia
- `src/wikidata.py`: Cliente para Wikidata
- `src/config.py`: Configuraciones
- `tests/`: Tests unitarios

## Desarrollo

Ejecutar tests:

```bash
python -m pytest tests/
```

## Notas

- Los resúmenes se obtienen priorizando: HTML de Wikipedia > API de Wikipedia > Wikidata.
- Maneja errores de red y crea backups automáticos.
- Compatible con proxies si se configuran.

Cuando no se encuentra informacion para alguno de estos campos el valor es `no se encontro`.

## Estructura

```
project-root/
  data/
    ciudades.csv
  output/            # Se crea en la primera ejecucion
  src/
    config.py
    google_to_wiki.py
    parse_wikipedia.py
    wikipedia_api.py
    main.py
  tests/
    test_parse_wikipedia.py
  requirements.txt
  README.md
```

## Notas de estabilidad y TOS

- El robot usa `webdriver-manager` para obtener `chromedriver` y esperas explicitas (`WebDriverWait`).
- Google puede mostrar reCAPTCHA u otros bloqueos; si ocurre, se registra un warning y se continua con la siguiente ciudad.
- Respeta los terminos de servicio de Google y Wikipedia. Evita ejecuciones masivas y ajusta `between_requests` en `src/config.py` si necesitas mas pausas.
- Wikipedia puede cambiar el formato de la infobox o de las secciones. El parser es tolerante a variaciones comunes, pero algunos campos podrian quedar vacios.

## Pruebas

```bash
python -m pytest -q
```

## Pruebas del proyecto dentro de la terminal, guarda el excel con la investigacion dentro de wikipedia

```bash

principal:

python -m src.main

toma el archivo de ciudades.cvs actua de forma automatica:
python -m src.main --input data/ciudades.csv --out output/ciudades_info.xlsx --headful --limit 5
python -m src.main --input data/ciudades.csv --out output/ciudades_info.xlsx
```
