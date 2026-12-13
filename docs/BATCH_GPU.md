# Transcripción batch con GPU NVIDIA (local, Windows)

Variante de [BATCH.md](BATCH.md) que ejecuta Whisper en una GPU NVIDIA usando
un entorno virtual local (sin Docker). Si la GPU no está disponible, el script
vuelve automáticamente a CPU.

## Requisitos

- GPU NVIDIA con al menos **4 GB de VRAM** y driver ≥ 525 (`nvidia-smi` debe
  funcionar). No hace falta instalar el CUDA Toolkit ni cuDNN en el sistema:
  se instalan como paquetes de pip.
- Python 3.12+ y FFmpeg en el `PATH` (o instalado con WinGet).

## Instalación

Desde la raíz del repositorio, en la rama `batch_gpu`:

```powershell
python -m venv .transcriptor-gpu
& ".\.transcriptor-gpu\Scripts\python.exe" -m pip install -r code\requirements.txt -r code\requirements-gpu.txt -c code\constraints.txt
```

`requirements-gpu.txt` añade cuBLAS (CUDA 12) y cuDNN 9, que `ctranslate2`
necesita para usar la GPU. El script registra sus DLLs automáticamente.

El modelo (~3 GB) se descarga en `.whisper-cache/` la primera vez. Para reusar
una caché existente, define `HF_HOME` antes de ejecutar:

```powershell
$env:HF_HOME = "C:\ruta\a\.whisper-cache"
```

## Ejecución

```powershell
& ".\.transcriptor-gpu\Scripts\python.exe" code\batch_transcribe.py --input "D:\llamadas\lote1" --output "D:\llamadas\lote1_txt"
```

| Opción | Descripción |
| --- | --- |
| `--device auto` | Por defecto. GPU si está disponible; si no, CPU con un aviso. |
| `--device cuda` | Exige GPU; termina con error si no se puede usar. |
| `--device cpu` | Fuerza CPU (`int8`). |
| `--compute-type` | Por defecto `int8_float16` en GPU e `int8` en CPU. |

El resto de opciones (`--recursive`, `--overwrite`, `--no-stereo`),
la reanudación y `_errores.txt` funcionan igual que en [BATCH.md](BATCH.md).

## Resultados medidos (RTX 3050 Laptop, 4 GB)

| Audio | CPU `int8` | GPU `int8_float16` |
| --- | --- | --- |
| Clip estéreo de 0:40 | ~1:40 | 0:12 |
| Llamada estéreo de 2:21 | — | 0:37 |
| Llamada estéreo de 11:37 | — | 3:01 |

- Unas **8× más rápido** que CPU: ~0,25 min de proceso por minuto de audio.
- Pico de VRAM: **~2,1 GB** con `large-v3` en `int8_float16`. `float16`
  ocupa casi el doble y puede no caber en 4 GB.
- La transcripción puede diferir mínimamente de la de CPU (alguna palabra o
  centésimas en los timestamps) por la distinta precisión numérica.
