#!/bin/sh
# Installs the voice of the module speak in ~/.local/share/maestro-speak (about 250 MB): the Pocket TTS program of the
# official release, the model of one language and one voice. No root, no system package. Pinned release and Hugging Face
# revision; size and sha256 of each file checked (mismatch -> stop, the file is not kept).
#   sh install.sh [voice]      voice: SPEAK_VOICE of <instance>/env/speak.env, else the default one of the language
# Language: voice_lang.py (setting speak_lang, else the voice already installed, else lang). Files: voice_<lang>.txt.
# Re-runnable: what is already in place and right is not downloaded again. Remove: delete the folder.
# Only voices recorded in VCTK (CC BY 4.0) are offered: some others of the model forbid commercial use.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
dest=${SPEAK_HOME:-$HOME/.local/share/maestro-speak}
instance=${MAESTRO_INSTANCE:-$HOME/maestro-instance}
release=${SPEAK_RELEASE_URL:-https://github.com/kyutai-labs/pocket-tts/releases/download/v4.0.1}

# setting <NAME>: its value in <instance>/env/speak.env
setting() { sed -n "s/^$1=//p" "$instance/env/speak.env" 2>/dev/null | tail -n 1 | tr -d "\"' "; }

for name in MAESTRO_LANG MAESTRO_SPEAK_LANG; do # same variables as the service, which reads this file
  value=$(setting $name)
  [ -z "$value" ] || export "$name=$value"
done
lang=$(SPEAK_HOME=$dest MAESTRO_INSTANCE=$instance python3 "$here/voice_lang.py")
sheet=$here/voice_$lang.txt
if [ ! -f "$sheet" ]; then
  echo "no voice for speak_lang = $lang (one of:$(cd "$here" && ls voice_*.txt | sed 's/^voice_\(.*\)\.txt$/ \1/' | tr -d '\n'))" >&2
  exit 2
fi
folder=$(sed -n 's/^model //p' "$sheet")
model=${SPEAK_MODEL_URL:-https://huggingface.co/kyutai/pocket-tts-without-voice-cloning/resolve/$(sed -n 's/^revision //p' "$sheet")/languages/$folder}

voice=${1:-}
[ -n "$voice" ] || voice=$(setting SPEAK_VOICE)
[ -n "$voice" ] || voice=$(sed -n 's/^default //p' "$sheet")

line=$(awk -v v="$voice" '$1 == "voice" && $4 == v { print $2, $3, $4 }' "$sheet")
if [ -z "$line" ]; then
  echo "unknown voice: $voice (one of:$(awk '$1 == "voice" { printf " %s", $4 }' "$sheet"))" >&2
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

mkdir -p "$dest/$folder"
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
sed -n 's/^file //p' "$sheet" > "$folder/files"
while read -r sha size file; do
  fetch "$model/$file" "$folder/$file" "$sha" "$size"
done < "$folder/files"
rm -f "$folder/files"
# shellcheck disable=SC2086
set -- $line
fetch "$model/embeddings/$3.safetensors" "$folder/$3.safetensors" "$1" "$2"
cp "$here/$folder.yaml" "$folder/config.yaml" # last: this file says that the language is installed
echo "voice ready: $dest ($folder, $voice). Service: maestro-speak"
