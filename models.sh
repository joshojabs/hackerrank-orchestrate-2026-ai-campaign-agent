#!/bin/sh
set -eu
cd "$(dirname "$0")"
mkdir -p models
for f in tokenizer.json onnx/vision_model_quantized.onnx onnx/text_model_quantized.onnx; do
 curl --retry 3 -fsSL "https://huggingface.co/Xenova/clip-vit-base-patch32/resolve/main/$f" -o "models/${f##*/}"
done
sha256sum -c checksums
