#!/usr/bin/env bash
# Windows x64, static, limited to offline video and AAC export.
set -euo pipefail
OUT="$(realpath -m "$1")"
[[ ! -e "$OUT" ]]
mkdir -p "$OUT/bin" "$OUT/source-materials"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
PREFIX="$WORK/prefix"
CROSS=x86_64-w64-mingw32-
export LC_ALL=C TZ=UTC PKG_CONFIG_PATH= PKG_CONFIG_LIBDIR="$PREFIX/lib/pkgconfig"
unset PKG_CONFIG_SYSROOT_DIR
export CC="${CROSS}gcc" CXX="${CROSS}g++"
PC="$(command -v pkg-config)"
SOURCE_ROOT="$(cd "$(dirname "$0")/.." && pwd)/source-materials"
fetch() {
    local name="$1" url="$2" rev="$3"
    local archive="$SOURCE_ROOT/$name-$rev.tar.gz" expected
    case "$name" in
      ffmpeg) expected=ee2973b2c01f0cbcf9833d8fdbfa3341d55a5d4309d050f53cef3c7aaa12471a ;;
      x264) expected=1f821a7d4af1b45de110ac90092f5963ec3cfe5bfd111fa3066ac0c09d03a738 ;;
      *) return 1 ;;
    esac
    printf '%s  %s\n' "$expected" "$archive" | sha256sum -c -
    tar -xzf "$archive" -C "$WORK"
    cp "$archive" "$OUT/source-materials/"
}
fetch ffmpeg https://github.com/FFmpeg/FFmpeg.git 74e4393595cf2b5857f0da925c4e0dd74ea306e5
fetch x264 https://github.com/mirror/x264.git b35605ace3ddf7c1a5d67a2eb553f034aef41d55
cp "$0" "$OUT/source-materials/build_encoder_audio_offline.sh"
{
    "$CC" --version
    nasm -v
    pkg-config --version
    dpkg-query -W gcc-mingw-w64-x86-64 binutils-mingw-w64-x86-64 nasm pkg-config mingw-w64-x86-64-dev
} > "$OUT/source-materials/toolchain.txt"
cd "$WORK/x264"
./configure --host=x86_64-w64-mingw32 --cross-prefix="$CROSS" --prefix="$PREFIX" --enable-static --disable-cli --disable-opencl
make -j"$(nproc)"
make install
test -f "$PREFIX/lib/libx264.a"
"$PC" --static --cflags --libs x264
cp COPYING "$OUT/source-materials/x264-COPYING"
cp config.log config.mak "$OUT/source-materials/"
cd "$WORK/ffmpeg"
# Preserve the pinned x264/video configuration, adding only audio transport.
./configure --target-os=mingw32 --arch=x86_64 --enable-cross-compile \
 --cross-prefix="$CROSS" --prefix="$PREFIX" \
 --disable-shared --enable-static --disable-autodetect --disable-network \
 --disable-doc --disable-debug --disable-ffplay --disable-ffprobe \
 --disable-avdevice --disable-everything --enable-ffmpeg \
 --enable-gpl --enable-version3 --enable-libx264 \
 --enable-protocol=file,pipe --enable-demuxer=rawvideo,mov,pcm_f32le \
 --enable-decoder=rawvideo,h264,pcm_f32le,aac \
 --enable-encoder=libx264,wrapped_avframe,aac,pcm_f32le \
 --enable-muxer=mp4,null,pcm_f32le,framehash \
 --enable-filter=pad,scale,format,null,anull,aformat,aresample,atrim \
 --enable-swscale --enable-swresample --enable-avfilter \
 --pkg-config="$PC" --pkg-config-flags=--static --extra-cflags="-I$PREFIX/include" \
 --extra-ldflags="-L$PREFIX/lib -static"
make -j"$(nproc)"
cp ffmpeg.exe "$OUT/bin/"
cp LICENSE.md COPYING.GPLv2 COPYING.GPLv3 COPYING.LGPLv2.1 COPYING.LGPLv3 "$OUT/source-materials/"
cp ffbuild/config.log "$OUT/source-materials/ffmpeg-config.log"
cp ffbuild/config.mak "$OUT/source-materials/ffmpeg-config.mak"
"${CROSS}objdump" -p "$OUT/bin/ffmpeg.exe" | grep 'DLL Name:' > "$OUT/source-materials/windows-imports.txt"
cd "$OUT/source-materials"
sha256sum ./*.tar.gz > SOURCE_SHA256SUMS.txt
cd "$OUT"
sha256sum bin/ffmpeg.exe > BINARY_SHA256SUMS.txt
