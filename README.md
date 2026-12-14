# DIVA Call Transcriptor v2.0

Aplicación Streamlit para transcribir llamadas en español con
`faster-whisper`. Preprocesa audio con FFmpeg, permite separar canales
estéreo e identifica cada intervención con timestamp y hablante.

## Ramas del repositorio

El proyecto tiene tres ramas. Las tres usan el mismo motor de transcripción
(`code/audio_utils.py` + `code/whisper_transcribe.py`), las mismas dependencias
fijadas (`code/requirements.txt` + `code/constraints.txt`, PyAV 18.1.1) y
producen el mismo formato de `.txt`. Cambian la forma de usarlo y el hardware
donde corre.

```mermaid
gitGraph
  commit id: "v2 funcional"
  branch batch_transcription
  commit id: "batch por terminal (Docker)"
  commit id: "PyAV 18.1.1, zona horaria"
  branch batch_gpu
  commit id: "batch con GPU (venv)"
  commit id: "tiempos medidos GPU"
  checkout main
  commit id: "dependencias fijadas"
```

| | `main` | `batch_transcription` | `batch_gpu` |
| --- | --- | --- | --- |
| **Para qué** | Transcribir llamadas una a una desde el navegador | Transcribir una carpeta completa desde la terminal | Lo mismo que batch, pero en GPU |
| **Interfaz** | Streamlit (UI web) | `scripts/run_batch.ps1` → `code/batch_transcribe.py` | `code/batch_transcribe.py --device auto\|cpu\|cuda` |
| **Entorno** | Docker, imagen `diva-transcriptor:latest` | Docker, imagen `diva-transcriptor-batch:latest` | Entorno virtual local `.transcriptor-gpu` (sin Docker) |
| **Sistema** | Servidor Linux (offline) | Windows + Docker Desktop | Windows + GPU NVIDIA |
| **Hardware** | CPU (`int8`) | CPU (`int8`) | GPU CUDA 12 (`int8_float16`); cae a CPU si no hay GPU |
| **Internet** | Solo para construir la imagen | Solo para construir la imagen; corre con `--network none` | Solo para instalar y descargar el modelo la primera vez |
| **Guía** | [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) | [docs/BATCH.md](https://github.com/cgaravitoc/DIVA-CALL-TRANSCRIPTOR-V2.0/blob/batch_transcription/docs/BATCH.md) | [docs/BATCH_GPU.md](https://github.com/cgaravitoc/DIVA-CALL-TRANSCRIPTOR-V2.0/blob/batch_gpu/docs/BATCH_GPU.md) |

### Cómo funciona cada rama

**`main` (UI de producción).** Es la versión que está desplegada en el
servidor Linux. El usuario abre la aplicación en el navegador, sube un audio,
espera la transcripción y descarga el `.txt`. La imagen Docker incluye Python,
FFmpeg y el modelo Whisper large-v3, así que el servidor no necesita internet.
Procesa un audio a la vez y requiere que alguien esté frente a la pantalla.

**`batch_transcription` (lotes en CPU con Docker).** Contiene todo lo de
`main` sin modificar la UI y agrega un modo por terminal. El usuario indica una
carpeta de audios y una carpeta de resultados:

```powershell
.\scripts\run_batch.ps1 -Audios "D:\llamadas" -Resultados "D:\transcripciones"
```

El script valida Docker y la imagen, monta la carpeta de audios en solo
lectura y transcribe los archivos uno a uno. Cada `<audio>_transcript.txt` se
guarda apenas termina, así que si el proceso se interrumpe se puede volver a
ejecutar y continúa desde el siguiente pendiente. Los audios que fallan se
listan en `_errores.txt` sin detener el lote. El contenedor corre sin red. Esta
rama también agrega al README la arquitectura de la solución.

**`batch_gpu` (lotes en GPU con entorno virtual).** Parte de
`batch_transcription` y agrega soporte CUDA para ejecutar `batch_transcribe.py`
directamente en Windows, sin Docker, usando la GPU NVIDIA del equipo. Las DLL
de CUDA (cuBLAS y cuDNN) se instalan con pip desde `code/requirements-gpu.txt`,
por lo que no hace falta instalar el CUDA Toolkit. Con `--device auto` (valor
por defecto) usa la GPU si está disponible y, si no, avisa y continúa en CPU.

### Diferencias de rendimiento

Tiempos medidos en el mismo equipo (CPU de portátil, GPU RTX 3050 Laptop de
4 GB) con llamadas estéreo:

| Audio | CPU en Docker (`batch_transcription`) | CPU local | GPU (`batch_gpu`) |
| --- | --- | --- | --- |
| Llamada de 2:21 | 6:12 | 5:15 | 0:37 |
| Llamada de 11:37 | — | — | 3:01 |

La GPU es entre 8 y 10 veces más rápida y usó como máximo ~2,1 GB de VRAM. En
CPU, una llamada tarda más que su duración real, por lo que un lote grande
puede tomar horas.

Las transcripciones de Docker y de un entorno local de Windows pueden tener
pequeñas diferencias en audios largos, porque la versión de FFmpeg de cada
entorno es distinta. Dentro del mismo entorno los resultados son
reproducibles.

### Cuál usar según la necesidad

| Necesidad y recursos disponibles | Rama recomendada |
| --- | --- |
| Usuarios no técnicos que transcriben pocas llamadas desde el navegador | `main` |
| Servidor Linux sin internet | `main` |
| Una carpeta con muchos audios, equipo Windows con Docker Desktop y sin GPU | `batch_transcription` |
| Otro científico de datos debe replicar el resultado exacto en su equipo | `batch_transcription` (la imagen fija todo el entorno) |
| Muchos audios o resultados rápidos, con GPU NVIDIA de 4 GB de VRAM o más y driver compatible con CUDA 12 | `batch_gpu` |
| Se tiene GPU pero no se puede instalar Python en el equipo | `batch_transcription` (en CPU) |

Regla práctica: para el trabajo diario con la UI, `main`. Para procesar lotes,
`batch_gpu` si el equipo tiene GPU NVIDIA y `batch_transcription` si no la
tiene o si se necesita un entorno idéntico entre equipos.

### Cambiar de rama

```powershell
git fetch origin
git switch batch_transcription   # o batch_gpu, o main
```

Cada rama trae su propia guía en `docs/`. La imagen batch se construye desde
`batch_transcription` con un nombre distinto (`diva-transcriptor-batch`), de
modo que no reemplaza la imagen de la UI.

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


## Funcionamiento

La transcripción se realiza localmente y no requiere credenciales de servicios
externos. En grabaciones estéreo, el canal izquierdo se identifica como
`Agente` y el derecho como `Usuario`.

```text
00:00:00 [Agente] Buenas tardes, ¿hablo con el señor Luis?
00:13:04 [Usuario] Sí señor, con él habla. ¿Qué necesita?
```

## Componentes

- `code/app.py`: interfaz Streamlit y flujo de procesamiento.
- `code/audio_utils.py`: preprocesamiento y orquestación de transcripción.
- `code/whisper_transcribe.py`: carga local de `faster-whisper`.
- `code/transcript_service.py`: servicio/CLI programático.
- `Dockerfile`: imagen Linux autocontenida con FFmpeg y Whisper.
- `records/`: audios y transcripciones de ejemplo.

## Validación

```powershell
& ".\.transcriptor\Scripts\python.exe" -m py_compile code\app.py code\audio_utils.py code\whisper_transcribe.py code\transcript_service.py
curl http://localhost:8521/_stcore/health
```

Consulta [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) para el procedimiento completo
de despliegue y operación offline.
