#!/bin/bash
# Downloads the offline cover model (FLUX.2 klein 4B, Apache 2.0) into the folder given as $1.
# Runs in the sd-models service of docker-compose.cover.yml. Files that are already there are kept,
# so after the first run it needs no Internet.
set -u
cd "$1" || exit 1

get() {
  local file=$1 sum=$2 url=$3
  [ -f "$file" ] && { echo "$file: ready"; return 0; }
  echo "$file: downloading"
  curl --fail --location --silent --show-error --retry 5 --retry-all-errors --continue-at - -o "$file.part" "$url"
  local status=$?
  if echo "$sum  $file.part" | sha256sum --check --status; then
    mv "$file.part" "$file" && echo "$file: done"
    return
  fi
  # A cut connection leaves a part that the next run resumes. A full file with a wrong checksum is useless.
  [ $status -eq 0 ] && rm -f "$file.part"
  echo "$file: download failed (curl exit $status)" >&2
  return 1
}

hub=https://huggingface.co
get flux-2-klein-4b-Q8_0.gguf 0bba6951258ec8f92d51114a8fa13e66828297bfff58a738f52729b3ef66fa28 \
  "$hub/leejet/FLUX.2-klein-4B-GGUF/resolve/3b1f5a9dc3abb32238b053aeb3d823c30afdacbd/flux-2-klein-4b-Q8_0.gguf" & diffusion=$!
get Qwen3-4B-Q4_K_M.gguf f6f851777709861056efcdad3af01da38b31223a3ba26e61a4f8bf3a2195813a \
  "$hub/unsloth/Qwen3-4B-GGUF/resolve/22c9fc8a8c7700b76a1789366280a6a5a1ad1120/Qwen3-4B-Q4_K_M.gguf" & encoder=$!
get flux2-vae.safetensors 868fe7b343cc8f3a19dbcfcafbc3d5f888802be3f89bd81b65b3621a066ce8f3 \
  "$hub/Comfy-Org/flux2-klein-4B/resolve/5b3abca5c0dc1ecd4eaf3340868d09063fc1c965/split_files/vae/flux2-vae.safetensors" & vae=$!

failed=0
for job in $diffusion $encoder $vae; do wait "$job" || failed=1; done
exit $failed
