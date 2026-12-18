#!/bin/sh
set -eu
cd "$(dirname "$0")"
mkdir -p models
for f in tokenizer.json onnx/vision_model_quantized.onnx onnx/text_model_quantized.onnx; do
 curl --retry 3 -fsSL "https://huggingface.co/Xenova/clip-vit-base-patch32/resolve/main/$f" -o "models/${f##*/}"
done
mkdir -p models/policy
for f in tokenizer.json onnx/model_quantized.onnx; do
 curl --retry 3 -fsSL "https://huggingface.co/Xenova/all-MiniLM-L6-v2/resolve/main/$f" -o "models/policy/${f##*/}"
done
mkdir -p models/llm
curl --retry 3 -fsSL "https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF/resolve/main/qwen2.5-0.5b-instruct-q4_k_m.gguf?download=true" -o models/llm/qwen.gguf
sha256sum -c checksums
