# DIVA Call Transcriptor v2.0

Aplicación Streamlit para transcribir llamadas en español con
`faster-whisper`. Preprocesa audio con FFmpeg, permite separar canales
estéreo e identifica cada intervención con timestamp y hablante.

## Ejecución local

Requiere Python, `ffmpeg` y `ffprobe`. El modelo Whisper se descarga en el
primer uso y queda almacenado en `.whisper-cache/` dentro del proyecto. Esta
carpeta está excluida de Git y del contexto de construcción de Docker.

```powershell
& ".\.transcriptor\Scripts\python.exe" -m pip install -r code\requirements.txt
& ".\.transcriptor\Scripts\python.exe" -m streamlit run code\app.py --server.port=8521
```

Abre `http://localhost:8521`.

## Imagen Docker autocontenida

El build incluye:

- Python y todas las dependencias de `code/requirements.txt`.
- `ffmpeg` y `ffprobe`.
- El modelo Whisper en `/opt/whisper-model`.
- La aplicación Streamlit y sus módulos.

La máquina que construye la imagen necesita internet para descargar estos
recursos. El servidor que ejecuta la imagen no necesita acceso a internet.

```bash
docker build --platform linux/amd64 \
  --build-arg WHISPER_MODEL_SIZE=large \
  -t diva-transcriptor:latest .
```

El modelo se selecciona durante el build. Para usar `medium` o `small`, hay
que reconstruir la imagen con el valor correspondiente.

### Ejecutar el contenedor

```bash
docker run -d \
  --name diva-transcriptor \
  --restart unless-stopped \
  -p 8521:8522 \
  diva-transcriptor:latest
```

Comprobación:

```bash
curl http://localhost:8521/_stcore/health
docker logs -f diva-transcriptor
```

La aplicación queda disponible en `http://localhost:8521`.

### Exportar para un servidor sin internet

```bash
docker save -o diva-transcriptor-offline-large.tar diva-transcriptor:latest
sha256sum diva-transcriptor-offline-large.tar
```

En PowerShell, el hash se calcula con:

```powershell
Get-FileHash .\diva-transcriptor-offline-large.tar -Algorithm SHA256
```

Copia el TAR al servidor Linux y verifica que el SHA-256 sea el mismo. Después:

```bash
docker load -i diva-transcriptor-offline-large.tar

docker run -d \
  --name diva-transcriptor \
  --restart unless-stopped \
  -p 8521:8522 \
  diva-transcriptor:latest
```

El archivo `*.tar` está excluido de Git.

## Transcripción batch por terminal

Para transcribir una carpeta completa de audios sin usar la interfaz web, uno a
uno y guardando cada `.txt` en una carpeta de resultados, usa el script batch
con la imagen `diva-transcriptor-batch`:

```powershell
.\scripts\run_batch.ps1 -Audios "D:\llamadas\lote1" -Resultados "D:\llamadas\lote1_txt"
```

El procedimiento completo (construcción de la imagen, opciones, reanudación y
tiempos esperados) está en [docs/BATCH.md](docs/BATCH.md).

## Arquitectura de la solución

### Vista general

DIVA Call Transcriptor es una aplicación monolítica en Python organizada en
capas: una interfaz web (Streamlit) y una CLI comparten el mismo núcleo de
procesamiento de audio, que a su vez delega el reconocimiento de voz a un
modelo Whisper que se ejecuta **localmente** (sin APIs externas ni
credenciales). Todo el conjunto, incluido el modelo, se empaqueta en una única
imagen Docker capaz de operar en un servidor sin acceso a internet.

```mermaid
flowchart LR
    subgraph Clientes
        U["👤 Analista de calidad<br/>(navegador)"]
        OP["⌨️ Operador<br/>(terminal)"]
    end

    subgraph Contenedor["🐳 Imagen Docker · python:3.12-slim · puerto 8522"]
        direction TB
        subgraph Presentacion["Capa de presentación"]
            APP["app.py<br/>UI Streamlit<br/>carga por lotes · progreso · ZIP"]
            CLI["transcript_service.py<br/>CLI / API programática<br/>archivo o directorio"]
        end

        subgraph Nucleo["Capa de procesamiento · audio_utils.py"]
            ORQ["transcribe_audio_file()<br/>orquestador del pipeline"]
            AUD["Validación y preprocesamiento<br/>ffprobe · ffmpeg"]
            POST["Post-procesamiento<br/>filtro de alucinaciones<br/>fusión de canales"]
        end

        subgraph Motor["Capa de inferencia · whisper_transcribe.py"]
            WM["WhisperModel (faster-whisper)<br/>CTranslate2 · CPU · int8<br/>instancia única (lru_cache)"]
        end

        FF[("ffmpeg / ffprobe")]
        MOD[("/opt/whisper-model<br/>large-v3 embebido")]
    end

    U -- "HTTP :8521 → 8522<br/>sube wav/mp3/m4a/ogg/flac" --> APP
    OP -- "python transcript_service.py" --> CLI
    APP --> ORQ
    CLI --> ORQ
    ORQ --> AUD --> FF
    ORQ --> WM --> MOD
    WM --> POST
    POST -- "texto con timestamps<br/>y hablante" --> APP
    POST --> CLI
    APP -- "descarga .txt / .zip" --> U
    CLI -- "records/*.txt · resumen .json" --> OP
```

### Pipeline de transcripción

Cada archivo pasa por el siguiente flujo, implementado en
`audio_utils.transcribe_audio_file()`:

```mermaid
flowchart TD
    A["Audio subido<br/>(archivo temporal)"] --> B["validate_audio_quality()<br/>duración menor a 1 s · sample rate menor a 16 kHz<br/>volumen medio menor a -45 dBFS"]
    B -- "advertencias en la UI" --> C{"¿Separar canales<br/>y audio estéreo?"}

    C -- "Sí" --> D["split_stereo_channels()<br/>ffmpeg pan → 2 WAV mono 16 kHz"]
    D --> L["Canal izquierdo → Agente"]
    D --> R["Canal derecho → Usuario"]
    L --> WL["Whisper<br/>segmentos con timestamps"]
    R --> WR["Whisper<br/>segmentos con timestamps"]
    WL --> F["Limpieza por segmento<br/>filter_hallucinations · _remove_repeated_tail<br/>descarta texto degenerado o sin habla"]
    WR --> F
    F --> M["merge_dual_channel_segments()<br/>intercala por tiempo de inicio"]

    C -- "No / mono" --> P["preprocess_audio()<br/>loudnorm EBU R128 · silenceremove<br/>16 kHz mono PCM"]
    P --> WS["Whisper"]
    WS --> FS["filter_hallucinations()"]

    M --> O["format_transcription_output()<br/>encabezado EXT / CEL / FECHA<br/>si el nombre es ExtNNN-telefono-AAMMDD"]
    FS --> O
    O --> Z["Resultado: .txt individual<br/>o ZIP con todo el lote"]
```

Ejemplo de salida para una grabación estéreo (formato `MM:SS.cc [Hablante] texto`):

```text
--------------------------------------------------------------------------------
EXT: Ext123
CEL: 3001234567
FECHA: 251120
--------------------------------------------------------------------------------
00:00.00 [Agente] Buenas tardes, ¿hablo con el señor Luis?
00:13.04 [Usuario] Sí señor, con él habla. ¿Qué necesita?
```

El encabezado solo se agrega cuando el nombre del archivo sigue el patrón
`ExtNNN-<teléfono>-<AAMMDD>`; en caso contrario la salida empieza directamente
por la transcripción.

### Componentes

| Módulo | Responsabilidad |
| --- | --- |
| [code/app.py](code/app.py) | UI Streamlit: carga múltiple de audios, verificación de FFmpeg, carga del modelo con barra de progreso, procesamiento secuencial del lote, métricas de resultado y descarga `.txt` / `.zip`. |
| [code/audio_utils.py](code/audio_utils.py) | Núcleo del dominio: metadatos (`ffprobe`), validación de calidad, preprocesamiento, separación estéreo, orquestación, filtrado de alucinaciones, fusión de canales y formato de salida. |
| [code/whisper_transcribe.py](code/whisper_transcribe.py) | Adaptador del motor: configura y carga `faster-whisper` una sola vez por proceso y normaliza su salida a `{text, segments, language}`. |
| [code/transcript_service.py](code/transcript_service.py) | CLI y API Python para procesar un archivo o un directorio de WAV; guarda `.txt` en `records/` y, opcionalmente, un resumen JSON. |
| [code/batch_transcribe.py](code/batch_transcribe.py) | Transcripción batch de una carpeta con el mismo pipeline que la UI (separación Agente/Usuario); reanudable y con registro de errores. |
| [scripts/run_batch.ps1](scripts/run_batch.ps1) | Wrapper de Windows que ejecuta el batch en Docker sin red. Ver [docs/BATCH.md](docs/BATCH.md). |
| [code/constraints.txt](code/constraints.txt) | Versiones exactas de todas las dependencias, para builds reproducibles. |
| [Dockerfile](Dockerfile) | Imagen autocontenida: Python, dependencias, FFmpeg y el modelo descargado en tiempo de build; fuerza el modo offline en ejecución. |

### Cómo fue diseñada e implementada

**1. Inferencia 100 % local y offline.** Las grabaciones de monitoreo y
auditoría contienen datos personales (nombres, documentos, teléfonos), por lo
que se descartó cualquier servicio de transcripción en la nube. Se eligió
`faster-whisper` (Whisper reimplementado sobre CTranslate2) porque ofrece la
precisión de `large-v3` con menos memoria y buena velocidad en CPU gracias a la
cuantización `int8`. El modelo se descarga **durante el `docker build`** a
`/opt/whisper-model` y el contenedor arranca con `HF_HUB_OFFLINE=1` y
`WHISPER_LOCAL_FILES_ONLY=1`, de modo que nunca intenta salir a internet. El
tamaño del modelo es un argumento de build (`WHISPER_MODEL_SIZE`); el
dispositivo y el tipo de cómputo se ajustan con `WHISPER_DEVICE` y
`WHISPER_COMPUTE_TYPE`.

**2. Hablantes por canal, no por diarización.** Las centrales telefónicas
graban al agente y al cliente en canales separados. En lugar de un modelo de
diarización (más pesado y menos fiable), el sistema separa el estéreo con el
filtro `pan` de FFmpeg y transcribe cada canal por separado: izquierdo =
`Agente`, derecho = `Usuario`. Después intercala los segmentos por su tiempo de
inicio y conserva todos los segmentos de Whisper, para que la línea de tiempo
refleje fielmente la llamada.

**3. Fidelidad temporal antes que audio "embellecido".** En la ruta estéreo no
se aplica `loudnorm` ni recorte de silencios: el *lookahead* de la
normalización y la eliminación de silencios desplazarían los timestamps
respecto al audio original. Ese preprocesamiento (normalización EBU R128,
recorte de silencios y remuestreo a 16 kHz mono) solo se usa en la ruta mono,
donde mejora el reconocimiento sin afectar la alineación entre hablantes. Si
FFmpeg falla al preprocesar, se transcribe el archivo original como respaldo.

**4. Whisper configurado para transcripción literal.** Se fija el idioma `es`,
`beam_size=5`, `temperature=0` y `condition_on_previous_text=False` (evita que
un error se propague en bucles de repetición). También se fijan umbrales de
`no_speech`, `compression_ratio` y `log_prob` para descartar segmentos dudosos,
y `word_timestamps=True` para obtener tiempos precisos. Como `initial_prompt`
se inyecta un vocabulario corto del dominio (Compensar, servicios financieros,
billetera móvil, token…) que orienta la ortografía de los términos de negocio.
Whisper usa ese texto como pista de vocabulario y no como instrucción; por eso
el prompt extenso `BASE_PROMPT` queda documentado en el código pero no se envía
al modelo.

**5. Defensa contra alucinaciones.** Whisper tiende a inventar texto en
silencios o ruido. La solución lo mitiga en tres momentos:

- *Antes*: `validate_audio_quality()` advierte sobre audios muy cortos, de
  8 kHz o casi silenciosos (`volumedetect`).
- *Durante*: los umbrales de decodificación descritos arriba.
- *Después*: expresiones regulares que eliminan frases típicas de subtítulos
  ("Suscríbete al canal", "Amara.org", `[Música]`…), deduplicación de frases
  consecutivas, recorte de colas repetidas y descarte de texto degenerado
  (caracteres repetidos, sin letras o una palabra en bucle).

**6. Núcleo compartido entre UI y CLI.** `app.py` y `transcript_service.py`
son adaptadores delgados sobre `audio_utils.transcribe_audio_file()`, que
siempre devuelve la misma estructura (`text`, `segments`, `language` y, en
estéreo, `channel_warnings`). La lógica de negocio vive en un solo lugar y la
herramienta sirve tanto para uso interactivo como para procesos por lotes
automatizados.

**7. Experiencia de usuario en procesos largos.** Transcribir con `large-v3` en
CPU puede tardar minutos. La UI ejecuta cada trabajo en un `ThreadPoolExecutor`
y consulta su estado cada 0,5 s para animar una barra de progreso estimada a
partir de la duración del audio (`ffprobe`). El modelo se carga una sola vez
por proceso (`lru_cache`), el error de un archivo no detiene el lote, los
resultados se guardan en `st.session_state` para sobrevivir a los
re-renderizados de Streamlit y se ofrece un ZIP con nombres de archivo únicos.

**8. Archivos temporales efímeros.** Los audios subidos y los canales
separados se escriben en archivos temporales que se eliminan en bloques
`finally`, por lo que el contenedor no acumula grabaciones de clientes en
disco.

**9. Portabilidad.** En Windows, el código localiza automáticamente FFmpeg
instalado con WinGet o en `Program Files` aunque no esté en el `PATH`. En
local, el modelo se cachea en `.whisper-cache/` dentro del proyecto; en Docker
se usa el modelo embebido. Un `HEALTHCHECK` sobre `/_stcore/health` permite a
Docker supervisar el servicio.

### Stack tecnológico

| Capa | Tecnología |
| --- | --- |
| Interfaz | Streamlit 1.62 |
| Reconocimiento de voz | faster-whisper 1.2.1 (CTranslate2), modelo Whisper `large-v3` |
| Procesamiento de audio | FFmpeg / ffprobe (`loudnorm`, `silenceremove`, `pan`, `volumedetect`) |
| Lenguaje | Python 3.12 |
| Despliegue | Docker `linux/amd64`, distribución offline con `docker save` / `docker load` |

## Validación

```powershell
& ".\.transcriptor\Scripts\python.exe" -m py_compile code\app.py code\audio_utils.py code\whisper_transcribe.py code\transcript_service.py
curl http://localhost:8521/_stcore/health
```

Consulta [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) para el procedimiento completo
de despliegue y operación offline.
