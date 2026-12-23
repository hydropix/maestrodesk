#!/bin/sh
# Installs the voice of the module speak in ~/.local/share/maestro-speak (about 250 MB): the Pocket TTS program of the
# official release, the French model and one voice. No root, no system package. Pinned release and Hugging Face
# revision; size and sha256 of each file checked (mismatch -> stop, the file is not kept).
#   sh install.sh [voice]      voice: SPEAK_VOICE of <instance>/env/speak.env, else paul
# Re-runnable: what is already in place and right is not downloaded again. Remove: delete the folder.
# Only voices recorded in VCTK (CC BY 4.0) are offered: some others of the model forbid commercial use.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
dest=${SPEAK_HOME:-$HOME/.local/share/maestro-speak}
instance=${MAESTRO_INSTANCE:-$HOME/maestro-instance}
release=${SPEAK_RELEASE_URL:-https://github.com/kyutai-labs/pocket-tts/releases/download/v4.0.1}
model=${SPEAK_MODEL_URL:-https://huggingface.co/kyutai/pocket-tts-without-voice-cloning/resolve/1e08e6a23401048648a9fdcfde2f89348215c2a7/languages/french}

voice=${1:-}
[ -n "$voice" ] || voice=$(sed -n 's/^SPEAK_VOICE=//p' "$instance/env/speak.env" 2>/dev/null | tail -n 1 | tr -d "\"' ")
voice=${voice:-paul}

voices='
7a7fae31e4b0e16102cb2514f96189cdb57c8403f5f7aba2b37aa942e2d03488 7620408 anna
d5f6e1176878323101cecf7595c3a8fd998048a0a5eefb864dbfcc0e453065f8 7178040 azelma
956942f32745023f512ca99a45514648c8bbf4a4edc5bb5fdcb7c1a5dd5fbf97 6195000 charles
8e216220a7e8a69f7aa01ec85db2e63a445f9af6b907c43640a53a1889e6125b 6932280 eponine
b642a43b786fb60571656814cc66f9c24f8a457ea9f727903ea97d647d5ceedb 6145848 eve
2ebba7baef8586851c589226e58414b21386a20dbac4c45746cd4317e51ff57b 6440760 fantine
b7513caf686418ec303dfd87dc6ddbcc020df9bf5964cb4afcd0b72b602afa6f 5900088 george
1482685d8a1a22a7294df650f61293bab353445710e26a60ae057cbf4ad85221 7325496 jane
8d5d4f03bce7660da0ea81d96f8a0ea0913685b21fbbbd7bba714242822368dc 5949240 mary
7dc7c44c71e514fcec8203a310676c410b3a68280dd52f6d60c424d51a8b638a 7128888 michael
85d2f623d5de93dbc33b56f7cbdb90bfaf100c1a7a0958848326223bc7cda5ed 6833976 paul
dca0db2aa7d5e63dab39a1826f7a4833b6852057eebb1ce21f4cd0945dce9870 6686520 vera
'
line=$(printf '%s' "$voices" | awk -v v="$voice" '$3 == v')
if [ -z "$line" ]; then
  echo "unknown voice: $voice (one of:$(printf '%s' "$voices" | awk '{ printf " %s", $3 }'))" >&2
  exit 2
fi

case $(uname -s)-$(uname -m) in
  Linux-x86_64)
    grep -qw avx2 /proc/cpuinfo || { echo "this processor has no AVX2: the program would not start" >&2; exit 2; }
    arch=x86_64 archive='9abff0aa138a804e44052952d8c3bdaae247fb267ca8f4b83fe178897d1a0559 8641335'
    program='3bb8962b52b04be0144fba2ac01f4a9f2b390337649d7b2460b722f1830f4c51 24634728' ;;
  Linux-aarch64)
    arch=aarch64 archive='2b9a727bffd86ea6d73370d675cbd91a7db118f11b7f5a60343c2d5da12b187a 8172287'
    program='824bc8b41dd6421a567c7cdd557adc3b4472135843cb70ce0272a0176c80973d 22301448' ;;
  *) echo "no program for this machine ($(uname -s) $(uname -m)): Linux x86_64 or aarch64" >&2; exit 2 ;;
esac
name=pocket-tts-3.3.0-$arch-unknown-linux-gnu

# right <file> <sha256> <size>
right() { [ -f "$1" ] && [ "$(stat -c %s "$1")" = "$3" ] && echo "$2  $1" | sha256sum -c --status 2>/dev/null; }

# fetch <url> <file> <sha256> <size>
fetch() {
  right "$2" "$3" "$4" && return 0
  echo "downloading $2 ($4 bytes)"
  curl -fL --retry 3 -sS -o "$2.part" "$1" || { rm -f "$2.part"; echo "FAILED: $1" >&2; exit 1; }
  right "$2.part" "$3" "$4" || { rm -f "$2.part"; echo "FAILED: $1 does not match the expected size or checksum" >&2; exit 1; }
  mv "$2.part" "$2"
}

mkdir -p "$dest/french"
cd "$dest"
# shellcheck disable=SC2086  # "sha256 size"
if ! right pocket-tts $program; then
  fetch "$release/$name.tar.gz" engine.tar.gz $archive
  rm -rf unpack && mkdir unpack
  tar -xzf engine.tar.gz -C unpack --no-same-owner --strip-components=1 "$name/pocket-tts" "$name/LICENSE"
  right unpack/pocket-tts $program || { rm -rf unpack engine.tar.gz; echo "FAILED: unexpected program in the archive" >&2; exit 1; }
  chmod 755 unpack/pocket-tts
  mv unpack/LICENSE LICENSE
  mv unpack/pocket-tts pocket-tts # replaced in one go: a running service keeps the old one until it restarts
  rm -rf unpack engine.tar.gz
fi
fetch "$model/tokenizer.json" french/tokenizer.json 6211acffe9cb95172f71f0051f18e26ea305b2b32ea00b331ee976551c70887f 246403
fetch "$model/model.safetensors" french/model.safetensors 56366cfed6c25bfcd3bf4c61e66e06efaf52e78a5d06e1dcade1c588495bc699 219029196
# shellcheck disable=SC2086
set -- $line
fetch "$model/embeddings/$3.safetensors" "french/$3.safetensors" "$1" "$2"
cp "$here/french.yaml" french/config.yaml
echo "voice ready: $dest (french, $voice). Service: maestro-speak"
