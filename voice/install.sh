#!/bin/sh
# Installs the dictation in ~maestro/voice: venv + Parakeet Ultra (~670 MB in parakeet-ultra/),
# pinned Hugging Face revision, size and sha256 of each file verified (mismatch -> stop, nothing is kept).
# Run as maestro, from ~maestro/voice (stt.py, requirements.txt and this script already copied):
#   sudo -iu maestro sh -c 'cd ~/voice && sh install.sh'
# Re-runnable: what is already in place and verified is not downloaded again.
set -eu
cd "$(dirname "$0")"

[ -x .venv/bin/python ] || python3 -m venv .venv
.venv/bin/pip install -q -r requirements.txt

# fetch <folder> <revision url>; lines "sha256 size file" on input
fetch() {
  mkdir -p "$1"
  while read -r sum size file; do
    if [ -f "$1/$file" ] && [ "$(stat -c %s "$1/$file")" = "$size" ] \
       && echo "$sum  $1/$file" | sha256sum -c --quiet 2>/dev/null; then continue; fi
    echo "downloading $1/$file"
    curl -fL --retry 3 -o "$1/$file.part" "$2/$file"
    if [ "$(stat -c %s "$1/$file.part")" != "$size" ] || ! echo "$sum  $1/$file.part" | sha256sum -c --quiet; then
      rm -f "$1/$file.part"
      echo "FAILED: $1/$file does not match the expected size or checksum" >&2
      exit 1
    fi
    mv "$1/$file.part" "$1/$file"
  done
}

# Parakeet Ultra int8 for sherpa-onnx (community conversion of moondream/parakeet-ultra, CC BY 4.0)
fetch parakeet-ultra https://huggingface.co/tpmaerk/parakeet-ultra-sherpa-onnx-int8/resolve/b86784a3a5356cbd126f710b61cd90c5fe5898f1 <<EOF
f4d06712d32431b1718eceba2153c314ac4425e8fe708a3534f5e56c5ad53697 652282347 encoder.int8.onnx
94373c6405c8149d1c9d1e9862514e0e3e88dab1c7de18fac9d5df9c6ba5efdd 11845275 decoder.int8.onnx
8a71aaccfdba3d451775507a889afd2257d2e754463fd81095a8c8f290f924c2 6355277 joiner.int8.onnx
d58544679ea4bc6ac563d1f545eb7d474bd6cfa467f0a6e2c1dc1c7d37e3c35d 93939 tokens.txt
EOF
.venv/bin/python -c "import sherpa_onnx; print('sherpa-onnx', sherpa_onnx.__version__, 'ok')"
