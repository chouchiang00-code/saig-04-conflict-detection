"""Optional development utility. Produce 40 TEXT vectors, no image or event data.

Usage: python -B tests/build_prompts.py PATH_TO_FIXED_HF_ASSETS
Needs sentencepiece 0.2.3 in the dev environment. Not required at runtime.
"""
from pathlib import Path
import sys, json, hashlib
import numpy as np
import onnxruntime as ort

ASSETS = {
    "text_model_quantized.onnx": "3a0603d3a00c05a80a6ded4743c16aaac7b1e62cdcc7e362e7ce418659b96400",
    "tokenizer.model": "61a7b147390c64585d6c3543dd6fc636906c9af3865a5548f27f31aee1d4c8e2",
}
PROMPTS = {
    "strike": [
        "a photo of two people in a physical fight.",
        "two people punching and kicking each other.",
        "a street fight with fists raised and arms swinging.",
        "two people in an aggressive fighting stance.",
    ],
    "shove": [
        "one person is shoving another person hard.",
        "two people pushing and struggling against each other.",
        "one person pushing another person backwards with both hands.",
        "a physical confrontation between two people.",
    ],
    "struggle": [
        "a group of people in a brawl.",
        "a photo of people grappling violently.",
        "one person trying to hit another person who is blocking.",
        "a physical fight with two people pulling each other.",
    ],
    "hug": [
        "a photo of two people hugging each other.",
        "two friends smiling and embracing.",
        "two people with their arms around each other.",
        "a warm hug between two people.",
    ],
    "play": [
        "two friends having fun and playing together.",
        "a photo of friends laughing and joking around.",
        "friends playfully wrestling and laughing together.",
        "two people playing a friendly game together.",
    ],
    "dance": [
        "two people performing a dance together.",
        "a group of people dancing.",
        "a dance performance with synchronized movement.",
        "a couple holding hands in a ballroom dance.",
    ],
    "stage": [
        "two people acting in a theatrical performance.",
        "a photo of performers on a stage.",
        "actors rehearsing a play on stage.",
        "people in a choreographed stage show.",
    ],
    "greeting": [
        "two people giving a high five.",
        "two friends raising their hands and touching palms.",
        "two people greeting each other and shaking hands.",
        "two people holding hands and smiling.",
    ],
    "neutral": [
        "two people standing and talking to each other.",
        "two people facing each other with arms down.",
        "a photo of people walking past each other.",
        "two people standing side by side.",
    ],
    "sport": [
        "people playing sports together.",
        "a martial arts demonstration in a gym.",
        "two people training with boxing gloves in a ring.",
        "people exercising together.",
    ],
}


def build(source, out):
    import sentencepiece as sp
    for name, expected in ASSETS.items():
        with (source / name).open("rb") as fp:
            if hashlib.file_digest(fp, "sha256").hexdigest() != expected:
                raise ValueError(f"Incorrect asset digest: {name}")
    tokenizer = sp.SentencePieceProcessor(model_proto=(source / "tokenizer.model").read_bytes())
    prompts = [(k, text) for k, group in PROMPTS.items() for text in group]
    ids = np.full((len(prompts), 64), tokenizer.pad_id(), dtype=np.int64)
    assert tokenizer.pad_id() == 0
    for row, (_, text) in enumerate(prompts):
        tokens = tokenizer.encode(text.lower()) + [tokenizer.eos_id()]
        ids[row, :len(tokens)] = tokens
    opt = ort.SessionOptions()
    opt.intra_op_num_threads = 4
    ort.disable_telemetry_events()
    session = ort.InferenceSession(str(source / "text_model_quantized.onnx"), opt, providers=["CPUExecutionProvider"])
    raw = session.run(["pooler_output"], {"input_ids": ids})[0]
    vectors = raw / np.maximum(np.linalg.norm(raw, axis=-1, keepdims=True), 1e-8)
    assert vectors.shape == (40, 768)
    out.mkdir(exist_ok=True, parents=True)
    np.save(out / "action-text.npy", vectors.reshape(len(PROMPTS), -1, 768), allow_pickle=False)
    (out / "action-text.json").write_text(json.dumps(PROMPTS, indent=2), "utf-8", newline="\r\n")
    print(hashlib.sha256((out / "action-text.npy").read_bytes()).hexdigest())


if __name__ == "__main__":
    build(Path(sys.argv[1]).resolve(), Path(__file__).resolve().parents[1] / "models")
