"""
DIVA Call Transcriptor - transcripción batch por terminal.

Procesa, uno a uno, todos los audios de una carpeta y guarda cada
transcripción como ``<nombre>_transcript.txt`` en la carpeta de resultados,
apenas termina. Usa exactamente el mismo pipeline que la UI Streamlit
(separación estéreo Agente/Usuario, filtro de alucinaciones y encabezado
EXT/CEL/FECHA), por lo que el .txt resultante es equivalente al que se
descarga desde la interfaz.

Pensado para ejecutarse dentro del contenedor Docker (ver docs/BATCH.md):

    python batch_transcribe.py --input /data/input --output /data/output

También funciona en local con el entorno virtual del proyecto:

    python code/batch_transcribe.py --input C:/audios --output C:/resultados

Con GPU NVIDIA (entorno con code/requirements-gpu.txt, ver docs/BATCH_GPU.md):

    python code/batch_transcribe.py --input C:/audios --output C:/resultados --device cuda
"""

import argparse
import ctypes
import os
import sys
import time
from datetime import datetime
from pathlib import Path

DEVICE_CHOICES = ("auto", "cpu", "cuda")
DEFAULT_COMPUTE_TYPE = {"cpu": "int8", "cuda": "int8_float16"}
# DLLs que ctranslate2 necesita en Windows para CUDA 12 / cuDNN 9.
_CUDA_DLLS = ("cublas64_12.dll", "cublasLt64_12.dll", "cudnn_ops64_9.dll")


def _register_cuda_dlls() -> None:
    """Hace visibles las DLLs de CUDA instaladas con pip (paquetes nvidia-*)."""
    if os.name != "nt":
        return
    nvidia_root = Path(sys.prefix) / "Lib" / "site-packages" / "nvidia"
    for bin_dir in sorted(nvidia_root.glob("*/bin")):
        os.add_dll_directory(str(bin_dir))
        os.environ["PATH"] = f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}"


def _cuda_problem() -> str | None:
    """Devuelve por qué no se puede usar CUDA, o None si está disponible."""
    try:
        import ctranslate2
    except ImportError as exc:
        return f"ctranslate2 no disponible ({exc})"
    if ctranslate2.get_cuda_device_count() < 1:
        return "no se detectó una GPU NVIDIA con CUDA"
    if os.name == "nt":
        for dll in _CUDA_DLLS:
            try:
                ctypes.WinDLL(dll)
            except OSError:
                return f"falta {dll}; instala code/requirements-gpu.txt"
    return None


def _configure_device(argv: list[str] | None) -> tuple[str, str | None]:
    """
    Fija WHISPER_DEVICE / WHISPER_COMPUTE_TYPE antes de importar
    whisper_transcribe, que los lee al importarse.
    """
    pre = argparse.ArgumentParser(add_help=False)
    pre.add_argument("--device", choices=DEVICE_CHOICES,
                     default=os.environ.get("WHISPER_DEVICE", "auto"))
    pre.add_argument("--compute-type", default=None)
    known, _ = pre.parse_known_args(argv)

    _register_cuda_dlls()
    note = None
    device = known.device
    if device in ("auto", "cuda"):
        problem = _cuda_problem()
        if problem and device == "cuda":
            raise SystemExit(f"ERROR: --device cuda no es posible: {problem}")
        if problem:
            note = f"GPU no disponible ({problem}); se usa CPU."
        device = "cpu" if problem else "cuda"

    compute_type = known.compute_type or DEFAULT_COMPUTE_TYPE[device]
    os.environ["WHISPER_DEVICE"] = device
    os.environ["WHISPER_COMPUTE_TYPE"] = compute_type
    return device, note


_DEVICE, _DEVICE_NOTE = _configure_device(sys.argv[1:])

from audio_utils import (  # noqa: E402  (requiere el dispositivo ya configurado)
    build_prompt,
    format_transcription_output,
    get_audio_duration,
    transcribe_audio_file,
    validate_audio_quality,
)
from whisper_transcribe import (  # noqa: E402
    WHISPER_COMPUTE_TYPE,
    WHISPER_DEVICE,
    WHISPER_MODEL_SIZE,
    ensure_model_loaded,
)

# Mismos formatos que acepta la UI.
AUDIO_EXTENSIONS = {".wav", ".mp3", ".m4a", ".ogg", ".flac"}
ERRORS_FILE_NAME = "_errores.txt"


def fmt_duration(seconds: float | None) -> str:
    if seconds is None:
        return "--:--"
    minutes, secs = divmod(int(round(seconds)), 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours:d}:{minutes:02d}:{secs:02d}" if hours else f"{minutes:02d}:{secs:02d}"


def _configure_console() -> None:
    """Evita que un caracter no representable en la consola detenga el lote."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass


def log(message: str) -> None:
    print(f"[{datetime.now():%H:%M:%S}] {message}", flush=True)


def find_audios(input_dir: Path, recursive: bool) -> list[Path]:
    pattern = "**/*" if recursive else "*"
    return sorted(
        path
        for path in input_dir.glob(pattern)
        if path.is_file() and path.suffix.lower() in AUDIO_EXTENSIONS
    )


def output_path_for(audio: Path, input_dir: Path, output_dir: Path) -> Path:
    """Replica la subcarpeta relativa del audio dentro de la carpeta de salida."""
    relative_parent = audio.parent.relative_to(input_dir)
    return output_dir / relative_parent / f"{audio.stem}_transcript.txt"


def write_atomically(path: Path, text: str) -> None:
    """Escribe a un temporal y lo renombra, para no dejar .txt incompletos."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_name(path.name + ".partial")
    # newline="\n": mismos saltos de línea que el .txt descargado desde la UI.
    tmp_path.write_text(text, encoding="utf-8", newline="\n")
    os.replace(tmp_path, path)


def transcribe_one(audio: Path, stereo: bool, prompt: str) -> tuple[str, list[str]]:
    """Mismo flujo que app.py: validar, transcribir y formatear."""
    warnings = list(validate_audio_quality(str(audio)))
    raw = transcribe_audio_file(
        str(audio),
        initial_prompt=prompt,
        handle_stereo=stereo,
    )
    warnings.extend(raw.get("channel_warnings", []))
    if stereo and not any(seg.get("speaker") for seg in raw["segments"]) and raw["text"]:
        warnings.append("El audio no es estéreo: se transcribió sin separar Agente/Usuario.")
    return format_transcription_output(audio.name, raw["text"]), warnings


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Transcribe en batch todos los audios de una carpeta.",
    )
    parser.add_argument(
        "--input",
        default=os.environ.get("BATCH_INPUT_DIR", "/data/input"),
        help="Carpeta con los audios (por defecto: /data/input).",
    )
    parser.add_argument(
        "--output",
        default=os.environ.get("BATCH_OUTPUT_DIR", "/data/output"),
        help="Carpeta donde se guardan los .txt (por defecto: /data/output).",
    )
    parser.add_argument(
        "--recursive",
        action="store_true",
        help="Incluir subcarpetas; la estructura se replica en la salida.",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Volver a transcribir audios que ya tienen .txt en la salida.",
    )
    parser.add_argument(
        "--no-stereo",
        action="store_true",
        help="No separar canales Agente (izq.) / Usuario (der.).",
    )
    parser.add_argument(
        "--device",
        choices=DEVICE_CHOICES,
        default="auto",
        help="auto (GPU si está disponible, si no CPU), cpu o cuda.",
    )
    parser.add_argument(
        "--compute-type",
        default=None,
        help="Tipo de cómputo de CTranslate2 (por defecto: int8 en CPU, "
        "int8_float16 en GPU; con 4 GB de VRAM evitar float16).",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    _configure_console()
    args = parse_args(argv)
    input_dir = Path(args.input).resolve()
    output_dir = Path(args.output).resolve()
    stereo = not args.no_stereo

    if not input_dir.is_dir():
        log(f"ERROR: no existe la carpeta de audios: {input_dir}")
        return 2
    if output_dir == input_dir or input_dir in output_dir.parents:
        log("AVISO: la carpeta de resultados está dentro de la de audios.")
    output_dir.mkdir(parents=True, exist_ok=True)

    audios = find_audios(input_dir, args.recursive)
    if not audios:
        log(f"No se encontraron audios ({', '.join(sorted(AUDIO_EXTENSIONS))}) en {input_dir}")
        return 0

    pending = [
        audio for audio in audios
        if args.overwrite or not output_path_for(audio, input_dir, output_dir).exists()
    ]
    skipped = len(audios) - len(pending)

    log(f"Audios encontrados: {len(audios)} | ya transcritos: {skipped} | pendientes: {len(pending)}")
    log(f"Entrada: {input_dir}")
    log(f"Salida:  {output_dir}")
    log(
        f"Modelo: {WHISPER_MODEL_SIZE} | dispositivo: {WHISPER_DEVICE} | "
        f"cómputo: {WHISPER_COMPUTE_TYPE} | separar canales: {'sí' if stereo else 'no'}"
    )
    if _DEVICE_NOTE:
        log(f"AVISO: {_DEVICE_NOTE}")
    if not pending:
        log("Nada que hacer. Use --overwrite para volver a transcribir.")
        return 0

    log("Cargando modelo Whisper...")
    started_model = time.monotonic()
    ensure_model_loaded()
    log(f"Modelo listo en {fmt_duration(time.monotonic() - started_model)}")

    prompt = build_prompt()
    errors: list[tuple[str, str]] = []
    ok = 0
    batch_started = time.monotonic()
    width = len(str(len(pending)))

    for idx, audio in enumerate(pending, 1):
        relative = audio.relative_to(input_dir)
        target = output_path_for(audio, input_dir, output_dir)
        duration = get_audio_duration(str(audio))
        prefix = f"[{idx:>{width}}/{len(pending)}]"
        log(f"{prefix} {relative} (audio {fmt_duration(duration)}) ...")

        started = time.monotonic()
        try:
            text, warnings = transcribe_one(audio, stereo, prompt)
            write_atomically(target, text)
        except KeyboardInterrupt:
            log("Interrumpido por el usuario. Al relanzar se retoma desde este audio.")
            return 130
        except Exception as exc:  # un audio con error no detiene el lote
            errors.append((str(relative), f"{type(exc).__name__}: {exc}"))
            log(f"{prefix} ERROR | {relative}: {exc}")
            continue

        ok += 1
        for warning in warnings:
            log(f"{prefix}   aviso: {warning}")
        elapsed = time.monotonic() - started
        avg = (time.monotonic() - batch_started) / idx
        remaining = avg * (len(pending) - idx)
        log(
            f"{prefix} OK en {fmt_duration(elapsed)} -> {target.relative_to(output_dir)}"
            f" | restante estimado: {fmt_duration(remaining)}"
        )

    errors_path = output_dir / ERRORS_FILE_NAME
    if errors:
        lines = [f"Lote del {datetime.now():%Y-%m-%d %H:%M:%S}", ""]
        lines += [f"{name}\t{message}" for name, message in errors]
        write_atomically(errors_path, "\n".join(lines) + "\n")
    elif errors_path.exists():
        errors_path.unlink()  # el lote anterior falló, pero este terminó limpio

    log("=" * 60)
    log(
        f"Finalizado en {fmt_duration(time.monotonic() - batch_started)} | "
        f"OK: {ok} | errores: {len(errors)} | omitidos (ya existían): {skipped}"
    )
    if errors:
        log(f"Detalle de errores en: {errors_path}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
