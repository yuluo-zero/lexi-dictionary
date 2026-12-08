"""Optional offline sentence translation (OPUS-MT / Argos model packages).

The models are deliberately optional: the base installer stays small, and the
user installs only the direction(s) they need from the model centre.
"""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import tempfile
import threading
import zipfile

from . import config

log = logging.getLogger(__name__)

MODEL_ROOT = os.path.join(config.DATA_DIR, "translate-models")
_PAIRS = {"en_zh": ("en", "zh"), "zh_en": ("zh", "en")}
_HIGH_DIR = os.path.join(MODEL_ROOT, "hy_mt2")
_HIGH_MODEL = "model.gguf"
_HIGH_EXE = os.path.join("llama", "llama-completion.exe")
HIGH_MODEL_URLS = [
    "https://hf-mirror.com/tencent/Hy-MT2-1.8B-GGUF/resolve/main/Hy-MT2-1.8B-Q4_K_M.gguf",
    "https://huggingface.co/tencent/Hy-MT2-1.8B-GGUF/resolve/main/Hy-MT2-1.8B-Q4_K_M.gguf",
]
HIGH_RUNTIME_URLS = [
    "https://github.com/yuluo-zero/lexi-dictionary/releases/download/v1.7.0/lexi-llama-runtime.zip",
    "https://github.com/ggml-org/llama.cpp/releases/download/b12973/llama-b12973-bin-win-cpu-x64.zip",
]
_LOADED = {}
_LOCK = threading.Lock()

# Argos / OPUS-MT models derived from the OPUS project are CC-BY 4.0.
ATTRIBUTION = (
    "Offline models: Argos Translate / OPUS-MT (Jörg Tiedemann, Santhosh Thottingal), "
    "CC-BY 4.0. https://github.com/argosopentech/argos-translate\n"
    "High-quality option: Hy-MT2-1.8B-GGUF (Apache 2.0), llama.cpp (MIT)."
)


def model_path(pair: str) -> str:
    return os.path.join(MODEL_ROOT, pair)


def installed(pair: str) -> bool:
    base = model_path(pair)
    return (
        os.path.isfile(os.path.join(base, "model", "model.bin"))
        and os.path.isfile(os.path.join(base, "sentencepiece.model"))
    )


def installed_pairs():
    return [p for p in _PAIRS if installed(p)]


def installed_size(pair: str) -> int:
    total = 0
    base = model_path(pair)
    for root, _dirs, files in os.walk(base):
        for name in files:
            try:
                total += os.path.getsize(os.path.join(root, name))
            except OSError:
                pass
    return total


def high_installed() -> bool:
    return (
        os.path.isfile(os.path.join(_HIGH_DIR, _HIGH_MODEL))
        and os.path.isfile(os.path.join(_HIGH_DIR, _HIGH_EXE))
    )


def high_size() -> int:
    if not high_installed():
        return 0
    total = 0
    for root, _dirs, files in os.walk(_HIGH_DIR):
        for name in files:
            try:
                total += os.path.getsize(os.path.join(root, name))
            except OSError:
                pass
    return total


def check_disk_space(required_bytes: int, path: str = MODEL_ROOT) -> tuple[bool, int]:
    """Return (enough, free_bytes) for the volume containing *path*."""
    probe = os.path.abspath(path)
    while probe and not os.path.exists(probe):
        parent = os.path.dirname(probe)
        if parent == probe:
            break
        probe = parent
    try:
        free = shutil.disk_usage(probe or os.path.abspath(".")).free
    except OSError:
        return True, 0
    return free >= required_bytes, free


def validate_gguf(path: str) -> bool:
    """Basic integrity check: file exists, >= 1 MB, starts with GGUF magic."""
    try:
        if not os.path.isfile(path) or os.path.getsize(path) < 1024 * 1024:
            return False
        with open(path, "rb") as f:
            return f.read(4) == b"GGUF"
    except OSError:
        return False


def _atomic_swap_dir(staging: str, dest: str):
    """Replace *dest* with *staging*, rolling back if the swap fails."""
    backup = dest + ".old"
    if os.path.exists(backup):
        shutil.rmtree(backup, ignore_errors=True)
    had_dest = os.path.exists(dest)
    if had_dest:
        os.replace(dest, backup)
    try:
        os.replace(staging, dest)
    except Exception:
        if had_dest and os.path.exists(backup) and not os.path.exists(dest):
            try:
                os.replace(backup, dest)
            except OSError:
                pass
        raise
    if os.path.exists(backup):
        shutil.rmtree(backup, ignore_errors=True)


def install_high_pack(path: str):
    """Install a pack containing model.gguf and llama runtime."""
    os.makedirs(MODEL_ROOT, exist_ok=True)
    tmp = tempfile.mkdtemp(prefix="lexi-high-", dir=MODEL_ROOT)
    staging = _HIGH_DIR + ".new"
    try:
        with zipfile.ZipFile(path) as zf:
            if zf.testzip() is not None:
                raise ValueError("压缩包损坏")
            _safe_extract(zf, tmp)
        model = None
        for root, _dirs, files in os.walk(tmp):
            if _HIGH_MODEL in files:
                model = os.path.join(root, _HIGH_MODEL)
                break
        if not model or not validate_gguf(model):
            raise ValueError("Hy-MT2 高质量包缺少或损坏了 model.gguf")
        exe = None
        for root, _dirs, files in os.walk(tmp):
            if "llama-completion.exe" in files:
                exe = os.path.join(root, "llama-completion.exe")
                break
        if not exe:
            raise ValueError("Hy-MT2 高质量包缺少 llama.cpp 运行时")
        release("high")
        shutil.rmtree(staging, ignore_errors=True)
        os.makedirs(staging, exist_ok=True)
        shutil.copy2(model, os.path.join(staging, _HIGH_MODEL))
        shutil.copytree(os.path.dirname(exe), os.path.join(staging, "llama"),
                        dirs_exist_ok=True)
        _atomic_swap_dir(staging, _HIGH_DIR)
        release("high")
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def install_high_model(path: str, move: bool = False):
    """Install the GGUF model without touching the llama runtime."""
    if not validate_gguf(path):
        raise ValueError("下载的 Hy-MT2 模型文件不完整或已损坏")
    os.makedirs(_HIGH_DIR, exist_ok=True)
    release("high")
    target = os.path.join(_HIGH_DIR, _HIGH_MODEL)
    tmp_target = target + ".new"
    same_drive = (
        os.path.splitdrive(os.path.abspath(path))[0].lower()
        == os.path.splitdrive(os.path.abspath(target))[0].lower()
    )
    if move and same_drive:
        os.replace(path, target)
        return
    try:
        shutil.copy2(path, tmp_target)
        os.replace(tmp_target, target)
        if move:
            try:
                os.unlink(path)
            except OSError:
                pass
    except Exception:
        try:
            if os.path.exists(tmp_target):
                os.unlink(tmp_target)
        except OSError:
            pass
        raise


def install_high_runtime(path: str):
    """Extract a llama.cpp zip and install its runtime beside the GGUF."""
    os.makedirs(MODEL_ROOT, exist_ok=True)
    tmp = tempfile.mkdtemp(prefix="lexi-llama-", dir=MODEL_ROOT)
    staging = _HIGH_DIR + ".runtime.new"
    try:
        with zipfile.ZipFile(path) as zf:
            if zf.testzip() is not None:
                raise ValueError("llama.cpp 运行包损坏")
            _safe_extract(zf, tmp)
        exe = None
        for root, _dirs, files in os.walk(tmp):
            if "llama-completion.exe" in files:
                exe = os.path.join(root, "llama-completion.exe")
                break
        if not exe:
            raise ValueError("llama.cpp 运行包缺少 llama-completion.exe")
        release("high")
        os.makedirs(_HIGH_DIR, exist_ok=True)
        shutil.rmtree(staging, ignore_errors=True)
        os.makedirs(staging, exist_ok=True)
        shutil.copytree(os.path.dirname(exe), staging, dirs_exist_ok=True)
        _atomic_swap_dir(staging, os.path.join(_HIGH_DIR, "llama"))
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def remove_high():
    release("high")
    shutil.rmtree(_HIGH_DIR, ignore_errors=True)


def _safe_extract(zf: zipfile.ZipFile, dest: str):
    root = os.path.abspath(dest)
    for info in zf.infolist():
        name = info.filename.replace("\\", "/")
        if name.startswith("/") or ".." in name.split("/"):
            raise ValueError("模型包包含非法路径")
        target = os.path.abspath(os.path.join(root, *name.split("/")))
        if not target.startswith(root + os.sep) and target != root:
            raise ValueError("模型包包含非法路径")
    zf.extractall(dest)


def _find_model_dir(root: str):
    for base, _dirs, files in os.walk(root):
        if "sentencepiece.model" in files and os.path.isfile(
            os.path.join(base, "model", "model.bin")
        ):
            return base
    return None


def _pair_for_dir(base: str, archive_name: str = "") -> str:
    meta = os.path.join(base, "metadata.json")
    if os.path.isfile(meta):
        try:
            with open(meta, "r", encoding="utf-8") as f:
                data = json.load(f)
            pair = "%s_%s" % (data.get("from_code"), data.get("to_code"))
            if pair in _PAIRS:
                return pair
        except Exception:
            pass
    low = (archive_name + " " + base).lower().replace("-", "_")
    if "zh_en" in low or "zh-en" in low or "chinese_english" in low:
        return "zh_en"
    if "en_zh" in low or "en-zh" in low or "english_chinese" in low:
        return "en_zh"
    return "en_zh"


def install_archive(path: str) -> str:
    """Install an Argos `.argosmodel` / zip package. Returns the pair name."""
    os.makedirs(MODEL_ROOT, exist_ok=True)
    tmp = tempfile.mkdtemp(prefix="lexi-model-", dir=MODEL_ROOT)
    staging = ""
    try:
        with zipfile.ZipFile(path) as zf:
            if zf.testzip() is not None:
                raise ValueError("模型压缩包损坏")
            _safe_extract(zf, tmp)
        base = _find_model_dir(tmp)
        if not base:
            raise ValueError("没有找到模型文件（sentencepiece.model / model.bin）")
        pair = _pair_for_dir(base, os.path.basename(path))
        dest = model_path(pair)
        staging = dest + ".new"
        release(pair)
        if os.path.isdir(staging):
            shutil.rmtree(staging, ignore_errors=True)
        os.makedirs(staging, exist_ok=True)
        shutil.copytree(base, staging, dirs_exist_ok=True)
        _atomic_swap_dir(staging, dest)
        release(pair)
        return pair
    except Exception:
        if staging:
            shutil.rmtree(staging, ignore_errors=True)
        raise
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def remove(pair: str):
    release(pair)
    shutil.rmtree(model_path(pair), ignore_errors=True)


def _strip_piece(text: str) -> str:
    text = (text or "").replace("▁", " ").replace("</s>", "").strip()
    return re.sub(r"\s+", " ", text).strip()


def _load(pair: str):
    with _LOCK:
        if pair in _LOADED:
            return _LOADED[pair]
        if not installed(pair):
            return None
        try:
            import ctranslate2
            import sentencepiece as spm
        except Exception as exc:
            raise RuntimeError("缺少本地翻译运行库：%s" % exc)
        base = model_path(pair)
        with open(os.path.join(base, "sentencepiece.model"), "rb") as f:
            sp = spm.SentencePieceProcessor(model_proto=f.read())
        tr = ctranslate2.Translator(
            os.path.join(base, "model"), device="cpu", compute_type="int8",
            inter_threads=2, intra_threads=2,
        )
        _LOADED[pair] = (sp, tr)
        return _LOADED[pair]


def release(pair: str | None = None):
    with _LOCK:
        if pair is None:
            _LOADED.clear()
        else:
            _LOADED.pop(pair, None)


def _high_translate(text: str, src: str, tgt: str):
    exe = os.path.join(_HIGH_DIR, _HIGH_EXE)
    model = os.path.join(_HIGH_DIR, _HIGH_MODEL)
    if not (os.path.isfile(exe) and os.path.isfile(model)):
        return None
    instruction = (
        "请将以下文本翻译为英语，注意只需要输出翻译后的结果，不要额外解释："
        if src == "zh"
        else "Translate the following text into Chinese. "
             "Note that you should only output the translated result without any additional explanation:"
    )
    prompt = (
        "<|im_start|>user\n" + instruction + "\n\n" + text + "<|im_end|>\n"
        "<|im_start|>assistant\n"
    )
    max_tokens = min(1024, max(256, len(text) * 2))
    timeout = max(30, min(90, 20 + len(text) // 10))
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    proc = subprocess.run(
        [exe, "-m", model, "-p", prompt, "-n", str(max_tokens), "--temp", "0",
         "--no-conversation"],
        cwd=os.path.dirname(exe), capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=timeout, creationflags=flags,
    )
    if proc.returncode != 0:
        err_tail = (proc.stderr or "").strip()[-240:]
        log.warning("llama-completion failed (code=%s): %s", proc.returncode, err_tail)
        return None
    raw = proc.stdout or ""
    if "<|im_start|>assistant" in raw:
        raw = raw.split("<|im_start|>assistant", 1)[1]
    raw = raw.split("<|im_start|>user", 1)[0]
    raw = raw.replace("[end of text]", "").replace("<|im_end|>", "").strip()
    raw = re.sub(r"\s+", " ", raw).strip()
    return raw or None


def translate(text: str, settings: dict | None = None):
    """Translate one sentence with the installed model; return None if absent."""
    text = (text or "").strip()
    if not text:
        return None
    from . import online

    src = "zh" if online.has_cjk(text) else "en"
    tgt = "en" if src == "zh" else "zh"
    use_high = bool(settings and settings.get("offline_model") == "high")
    if use_high and high_installed():
        try:
            out = _high_translate(text, src, tgt)
            if out:
                return {
                    "source": text, "text": out, "src": src, "tgt": tgt,
                    "provider": "local-high", "error": "", "cached": False,
                }
        except Exception:
            pass
    pair = "%s_%s" % (src, tgt)
    if pair not in _PAIRS or not installed(pair):
        return None
    if settings is not None and not bool(settings.get("offline_enabled_" + pair, True)):
        return None
    try:
        loaded = _load(pair)
        sp, tr = loaded
        tokens = sp.encode(text, out_type=str)
        result = tr.translate_batch(
            [tokens], beam_size=2, max_decoding_length=512,
            repetition_penalty=1.05,
        )[0].hypotheses[0]
        out = _strip_piece(sp.decode(result))
        if not out:
            return None
        return {
            "source": text,
            "text": out,
            "src": src,
            "tgt": "en" if src == "zh" else "zh",
            "provider": "local",
            "error": "",
            "cached": False,
        }
    except Exception:
        return None


def model_meta(pair: str) -> dict:
    base = model_path(pair)
    meta = {}
    path = os.path.join(base, "metadata.json")
    if os.path.isfile(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                meta = json.load(f)
        except Exception:
            meta = {}
    return {
        "pair": pair,
        "name": "英 → 中" if pair == "en_zh" else "中 → 英",
        "size": installed_size(pair),
        "installed": installed(pair),
        "version": str(meta.get("package_version") or ""),
    }



