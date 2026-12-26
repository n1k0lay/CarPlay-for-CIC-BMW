#!/usr/bin/env bash
# Compare two prepared simulator builds on the same 18-frame CABAC clips.
# Usage: bench.sh DECODE SIM_BEFORE SIM_AFTER
set -euo pipefail
decode=${1:?path to decode}
before=${2:?prepared original blob}
after=${3:?prepared candidate blob}
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

compare() {
    echo "== $1"
    local filter=$2 sim log
    shift 2
    ffmpeg -v error -y -f lavfi -i "$filter" -frames:v 18 -threads 1 -c:v libx264 -bf 0 \
        "$@" -pix_fmt yuv420p -f h264 "$tmp/test.264"
    ffmpeg -v error -y -i "$tmp/test.264" -pix_fmt yuv420p "$tmp/ref.yuv"
    for sim in "$before" "$after"; do
        log=$("$decode" "$sim" "$tmp/test.264" "$tmp/ref.yuv" -c) || { echo "$log"; exit 1; }
        echo "$log"
        [[ "$log" == *": 18 frames, 0 bad;"* ]] || exit 1
    done
}

for res in 800x320 720x240 1280x480; do
    src="testsrc2=s=$res:r=30"
    opts=(-refs 1 -x264-params weightp=0:keyint=60:scenecut=0 -crf 23)
    compare "$res-motion" "$src" -profile:v high "${opts[@]}"
    compare "$res-map" "testsrc2=s=1920x1080:r=30,zoompan=z='1.2+on*0.012':x='iw/4+on*6':y='ih/5':d=18:s=$res:fps=30" -profile:v high "${opts[@]}"
    compare "$res-noise" "$src,noise=alls=8:allf=t+u:all_seed=18" -profile:v high "${opts[@]}"
    compare "$res-scroll" "$src,trim=end_frame=1,loop=-1:1:0,setpts=N/30/TB[bg];testsrc2=s=144x112:r=30[fg];[bg][fg]overlay=x='60+4*n':y=80" "${opts[@]}"
done

src=testsrc2=s=800x320:r=30
opts=(-profile:v high -refs 1 -crf 20)
compare many testsrc2=s=1280x480:r=30 -profile:v high -refs 3 -x264-params scenecut=0 -crf 20
compare slices "$src" "${opts[@]}" -x264-params scenecut=0:slices=4
compare intra "$src" -g 1 -x264-params scenecut=0 -crf 20
compare crop testsrc2=s=720x404:r=30 "${opts[@]}" -x264-params scenecut=0
compare fade "$src,fade=in:0:12" "${opts[@]}" -x264-params scenecut=0:weightp=2
compare quiet "$src,trim=end_frame=1,loop=-1:1:0,setpts=N/30/TB" "${opts[@]}" -x264-params scenecut=0
