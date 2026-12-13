import onnxruntime as ort
import numpy as np
from tokenizers import Tokenizer
from pathlib import Path
from PIL import Image, ImageOps
from media import DATA, frame_bytes, decode_frame
import subprocess, io, re
from functools import lru_cache

root = Path(__file__).parent / "models"
opts = ort.SessionOptions()
opts.intra_op_num_threads = 2
opts.add_session_config_entry("session.intra_op.allow_spinning", "0")


def model(name):
    return ort.InferenceSession(
        str(root / (name + "_model_quantized.onnx")),
        opts,
        providers=["CPUExecutionProvider"],
    )


image = model("vision")
language = model("text")
tokenizer = Tokenizer.from_file(str(root / "tokenizer.json"))
tokenizer.enable_truncation(max_length=77)
tokens = 0


def norm(x):
    return x / np.linalg.norm(x, axis=-1, keepdims=True)


@lru_cache(None)
def encode(cue):
    global tokens
    ids = tokenizer.encode(cue).ids
    tokens += len(ids)
    return norm(
        language.run(None, {"input_ids": np.array([ids], dtype=np.int64)})[0][0]
    )


@lru_cache(None)
def frames(path, start, end):
    f = (DATA / path).resolve()
    if not f.is_relative_to(DATA / "media"):
        raise ValueError(path)
    ims = []
    if path.endswith(".mp4"):
        for ms in [start, (start + end) // 2, max(start, end - 150)]:
            raw = frame_bytes(f, ms) if ms == start else decode_frame(f, ms)
            if raw:
                ims.append(Image.open(io.BytesIO(raw)))
    else:
        ims = [Image.open(f)]
    if not ims:
        return None
    arr = (
        np.array(
            [np.asarray(ImageOps.pad(im.convert("RGB"), (224, 224))) for im in ims]
        )
        / 255
    )
    arr = (arr - [0.48145466, 0.4578275, 0.40821073]) / [
        0.26862954,
        0.26130258,
        0.27577711,
    ]
    return norm(
        image.run(None, {"pixel_values": arr.transpose(0, 3, 1, 2).astype("float32")})[
            0
        ]
    )


def match(r):
    note = r["limit"].get("reason", "")
    if "trafficking handoff" not in note:
        return
    cue = note.split(". ", 1)[-1].split("The approved package")[0].strip()
    target = re.split(r"\. (?=[A-Z])", cue)[0]
    path = r["ad"]["media_path"]
    if not path:
        return
    v = r["segments"]
    start = min((i["segment_start_ms"] for i in v), default=0)
    end = max((i["segment_end_ms"] for i in v), default=0)
    samples = frames(path.splitlines()[0], start, end)
    if samples is None:
        return
    similarity = float((samples @ encode(target)).max())
    if "telugu" in target.lower():
        similarity = float(bool(re.search("[\u0c00-\u0c7f]", r["ad"]["ad_copy"])))
    r["visual"] = dict(
        cue=target,
        similarity=round(similarity, 5),
        description=describe_frames(samples, cue, start, end),
    )


# Generic visual hypotheses. Rank the sampled frames without treating a text
# match as proof of placement eligibility.
SCENES = {
    "sport": (
        "a person running outdoors facing the camera with text overlay",
        "side profile of a runner wearing an ear clip",
        "a wide street scene with runners",
    ),
    "product": (
        "a black shoe on a plain background",
        "a white shoe with a dark logo",
        "a silver mobile phone",
        "a black mobile phone",
        "a product package held in a hand",
    ),
    "lifestyle": (
        "a group sharing a meal at a table",
        "a person standing in a kitchen",
        "a passenger sitting on a train",
        "a person at a laptop",
        "people talking outdoors",
        "a close up of packaged food",
    ),
    "interface": (
        "a mobile app screen",
        "a computer software dialog",
        "a calendar or schedule grid",
        "a document cover with a large title",
        "a text title card",
        "a checkout form",
    ),
}


def describe_frames(samples, cue, start, end):
    if re.search(r"runni|runner|ear clip|workout|side-on", cue, re.I):
        prompts = SCENES["sport"]
    elif re.search(r"shoe|device|SKU", cue, re.I):
        prompts = SCENES["product"]
    elif re.search(
        r"checkout|dialog|pdf|screen|grid|schedule|card|draft|workflow", cue, re.I
    ):
        prompts = SCENES["interface"]
    else:
        return ""
    scores = np.stack([samples @ encode(prompt) for prompt in prompts])
    i, j = np.unravel_index(scores.argmax(), scores.shape)
    when = ""
    if end > start and len(samples) == 3:
        when = f" at {[start,(start+end)//2,max(start,end-150)][j]/1000:g}s"
    return f"CLIP suggests {prompts[i]}{when}. Verify visually."
