# Transcripción batch por terminal (Windows + Docker)

Esta guía permite transcribir una carpeta completa de audios desde PowerShell,
sin abrir la interfaz web. Todo corre en tu equipo, dentro del contenedor
Docker y **sin acceso a red** (`--network none`).

Los audios se procesan uno a uno y cada transcripción se guarda en la carpeta
de resultados apenas termina. El `.txt` es el mismo que entrega la UI:

- canal izquierdo = `[Agente]`, canal derecho = `[Usuario]`;
- timestamps `MM:SS.cc` en la línea de tiempo original de la llamada;
- encabezado `EXT / CEL / FECHA` cuando el nombre sigue el patrón
  `ExtNNN-<teléfono>-<AAMMDD>`.

## Requisitos

- Windows 10/11 con [Docker Desktop](https://www.docker.com/products/docker-desktop/)
  en modo WSL 2.
- Al menos **8 GB de RAM** disponibles para Docker (el modelo `large-v3` en
  `int8` usa unos 3–4 GB) y unos **10 GB** de disco libres.
- Una copia de este repositorio.
- Internet solo para construir la imagen. La transcripción no lo necesita.

## 1. Construir la imagen (una sola vez)

Desde la raíz del repositorio, en la rama `batch_transcription`:

```powershell
git switch batch_transcription
docker build --platform linux/amd64 --build-arg WHISPER_MODEL_SIZE=large -t diva-transcriptor-batch:latest .
```

Tarda varios minutos porque descarga dependencias y el modelo (~3 GB). La
imagen se llama `diva-transcriptor-batch` para no reemplazar la imagen de la
UI (`diva-transcriptor`).

El build es reproducible: `code/constraints.txt` fija la versión exacta de
todas las dependencias, incluidas las indirectas. Sin él, pip instalaría
versiones nuevas incompatibles, como PyAV 19.x, con la que todos los audios
fallan con `open() got an unexpected keyword argument 'metadata_errors'`.
Para comprobar la imagen:

```powershell
docker run --rm --entrypoint pip diva-transcriptor-batch:latest show av
```

Debe mostrar `Version: 18.1.1`.

## 2. Ejecutar el lote

```powershell
.\scripts\run_batch.ps1 -Audios "D:\llamadas\lote1" -Resultados "D:\llamadas\lote1_txt"
```

Si PowerShell bloquea el script por la política de ejecución:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\run_batch.ps1 -Audios "D:\llamadas\lote1" -Resultados "D:\llamadas\lote1_txt"
```

Parámetros:

| Parámetro | Descripción |
| --- | --- |
| `-Audios` | Carpeta con los audios (`.wav`, `.mp3`, `.m4a`, `.ogg`, `.flac`). Se monta en solo lectura. |
| `-Resultados` | Carpeta donde se guardan los `.txt`. Se crea si no existe. |
| `-Recursive` | Incluye subcarpetas; la misma estructura se replica en `-Resultados`. |
| `-Overwrite` | Vuelve a transcribir audios que ya tienen `.txt`. |
| `-Image` | Imagen a usar (por defecto `diva-transcriptor-batch:latest`). |

Las rutas pueden tener espacios; ponlas entre comillas.

Salida en consola:

```text
[17:47:16] Audios encontrados: 2 | ya transcritos: 0 | pendientes: 2
[17:47:16] Modelo: large | dispositivo: cpu | cómputo: int8 | separar canales: sí
[17:47:58] Modelo listo en 00:43
[17:48:01] [1/2] Ext13712-3143875821-041025.wav (audio 00:40) ...
[17:49:47] [1/2] OK en 01:46 -> Ext13712-3143875821-041025_transcript.txt | restante estimado: 01:49
[17:49:47] [2/2] roto.mp3 (audio --:--) ...
[17:49:48] [2/2] ERROR | roto.mp3: Invalid data found when processing input
[17:49:48] Finalizado en 01:50 | OK: 1 | errores: 1 | omitidos (ya existían): 0
```

Las horas del log usan la zona horaria del equipo (el wrapper la pasa al
contenedor).

## 3. Resultados

```text
D:\llamadas\lote1_txt\
├── Ext13712-3143875821-041025_transcript.txt
├── Ext13713-3045618145-041025_transcript.txt
└── _errores.txt          ← solo si algún audio falló
```

- Un `<nombre_audio>_transcript.txt` (UTF-8) por audio.
- `_errores.txt`: un audio por línea con el motivo del fallo. Se elimina
  automáticamente cuando un relanzamiento termina sin errores.

Código de salida del script: `0` sin errores, `1` con algún audio fallido,
`2` error de configuración (Docker apagado, imagen o carpeta inexistente),
`130` interrumpido.

## 4. Interrumpir y reanudar

`Ctrl+C` detiene el lote. Para continuar, ejecuta **el mismo comando**: los
audios que ya tienen `.txt` se omiten y solo se procesan los pendientes y los
que fallaron. Cada `.txt` se escribe de forma atómica, así que nunca queda un
archivo a medias.

## 5. Tiempos esperados

La transcripción corre en CPU. Con `large-v3` cuenta con un orden de
**3–6 minutos de proceso por minuto de audio estéreo** (se transcribe cada
canal por separado), dependiendo de los núcleos y la RAM asignados a Docker y
de la carga del equipo. El log muestra el tiempo restante estimado.
La carga del modelo toma ~30–60 s una vez por lote. Para lotes grandes, deja el
equipo conectado a la corriente y sin suspensión.

Para mejorar la velocidad, en Docker Desktop → *Settings → Resources* asigna
más CPU y memoria.

## Cómo funciona

```mermaid
flowchart LR
    PS["run_batch.ps1<br/>(PowerShell)"] -- "docker run --network none" --> C
    subgraph C["Contenedor diva-transcriptor-batch"]
        B["batch_transcribe.py<br/>(montado desde el repo)"] --> P["audio_utils.transcribe_audio_file()<br/>mismo pipeline que la UI"]
        P --> W["faster-whisper large-v3<br/>modelo embebido"]
    end
    IN[("-Audios<br/>/data/input (solo lectura)")] --> B
    B --> OUT[("-Resultados<br/>/data/output")]
```

- `scripts/run_batch.ps1` valida Docker, la imagen y las rutas, y lanza el
  contenedor montando la carpeta de audios en `/data/input` (solo lectura),
  la de resultados en `/data/output` y `code/batch_transcribe.py` en
  `/app/batch_transcribe.py`. Al montarse desde el repo, los cambios al
  script no obligan a reconstruir la imagen.
- `code/batch_transcribe.py` reutiliza el núcleo de la aplicación
  (`validate_audio_quality`, `transcribe_audio_file` con separación estéreo,
  `build_prompt` y `format_transcription_output`), igual que `app.py`.

## Uso sin Docker (opcional)

Con el entorno virtual del proyecto y FFmpeg instalados:

```powershell
& ".\.transcriptor\Scripts\python.exe" code\batch_transcribe.py --input "D:\llamadas\lote1" --output "D:\llamadas\lote1_txt"
```

Acepta también `--recursive`, `--overwrite` y `--no-stereo`.
