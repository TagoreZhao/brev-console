#!/bin/zsh
# Builds libssh2 + OpenSSL (libcrypto) from official source tarballs into CSSH.xcframework,
# the SSH library the iOS app links against.
#
#   ios/scripts/build-cssh.sh              # macOS + iOS device + iOS simulator (needs Xcode)
#   ios/scripts/build-cssh.sh macos        # only the macOS slice (enough for ios/sshtest)
#
# Sources are downloaded once into ios/vendor-src and checked against pinned SHA-256 sums.
set -euo pipefail

OPENSSL_VER=3.5.10
OPENSSL_SHA=809c73022dfbda5dc7c6c6908cb838d59cbbace61c02f4e6b5cbf0b3c456ca03
LIBSSH2_VER=1.11.1
LIBSSH2_SHA=d9ec76cbe34db98eec3539fe2c899d26b0c837cb3eb466a56b0f109cabf658f7
IOS_MIN=16.0
MACOS_MIN=13.0

ROOT=${0:A:h:h}
VENDOR=$ROOT/vendor-src
BUILD=$ROOT/build
OUT=$ROOT/CSSH
JOBS=$(sysctl -n hw.ncpu)
SLICES=(${@:-macos ios iossim})

fetch() {  # url file sha
  local file=$VENDOR/$2
  [[ -f $file ]] || { mkdir -p $VENDOR; echo "downloading $1"; curl -fsSL -o $file.part $1 && mv $file.part $file; }
  local got=$(shasum -a 256 $file | awk '{print $1}')
  [[ $got == $3 ]] || { echo "checksum mismatch for $2: $got"; exit 1; }
}
fetch https://github.com/openssl/openssl/releases/download/openssl-$OPENSSL_VER/openssl-$OPENSSL_VER.tar.gz openssl-$OPENSSL_VER.tar.gz $OPENSSL_SHA
fetch https://libssh2.org/download/libssh2-$LIBSSH2_VER.tar.gz libssh2-$LIBSSH2_VER.tar.gz $LIBSSH2_SHA

SRC=$BUILD/src
mkdir -p $SRC
[[ -d $SRC/openssl-$OPENSSL_VER ]] || tar xzf $VENDOR/openssl-$OPENSSL_VER.tar.gz -C $SRC
[[ -d $SRC/libssh2-$LIBSSH2_VER ]] || tar xzf $VENDOR/libssh2-$LIBSSH2_VER.tar.gz -C $SRC

build_slice() {
  local slice=$1 ossl_target sdk cflags
  case $slice in
    macos)  ossl_target=darwin64-arm64-cc;        sdk=macosx;          cflags="-arch arm64 -mmacosx-version-min=$MACOS_MIN" ;;
    ios)    ossl_target=ios64-xcrun;              sdk=iphoneos;        cflags="-arch arm64 -mios-version-min=$IOS_MIN" ;;
    iossim) ossl_target=iossimulator-arm64-xcrun; sdk=iphonesimulator; cflags="-arch arm64 -mios-simulator-version-min=$IOS_MIN" ;;
    *) echo "unknown slice $slice"; exit 1 ;;
  esac
  local sysroot=$(xcrun --sdk $sdk --show-sdk-path)
  local pfx=$BUILD/$slice
  if [[ -f $pfx/lib/libcssh.a ]]; then echo "[$slice] already built"; return; fi
  rm -rf $pfx $BUILD/obj-$slice; mkdir -p $pfx $BUILD/obj-$slice/openssl $BUILD/obj-$slice/libssh2

  echo "[$slice] OpenSSL $OPENSSL_VER"
  (cd $BUILD/obj-$slice/openssl &&
   $SRC/openssl-$OPENSSL_VER/Configure $ossl_target no-shared no-tests no-apps no-docs no-dso no-engine \
     no-ui-console no-legacy no-quic --prefix=$pfx --libdir=lib ${cflags#-arch arm64 } >$pfx/openssl-configure.log &&
   make -j$JOBS build_libs >$pfx/openssl-build.log 2>&1 &&
   make install_dev >$pfx/openssl-install.log 2>&1)

  echo "[$slice] libssh2 $LIBSSH2_VER"
  (cd $BUILD/obj-$slice/libssh2 &&
   CC="$(xcrun --sdk $sdk -f clang)" CFLAGS="$cflags -isysroot $sysroot -O2" \
   $SRC/libssh2-$LIBSSH2_VER/configure --host=arm-apple-darwin --prefix=$pfx --disable-shared --enable-static \
     --with-crypto=openssl --with-libssl-prefix=$pfx --without-libz --disable-examples-build \
     --disable-docker-tests --disable-sshd-tests --disable-debug >$pfx/libssh2-configure.log 2>&1 &&
   make -j$JOBS -C src >$pfx/libssh2-build.log 2>&1 &&
   make -C src install >>$pfx/libssh2-build.log 2>&1 &&
   make install-includeHEADERS >>$pfx/libssh2-build.log 2>&1)

  libtool -static -o $pfx/lib/libcssh.a $pfx/lib/libcrypto.a $pfx/lib/libssh2.a 2>/dev/null
  local h=$pfx/cssh-include; mkdir -p $h
  cp $pfx/include/libssh2.h $pfx/include/libssh2_sftp.h $pfx/include/libssh2_publickey.h $h/
  printf '#include "libssh2.h"\n#include "libssh2_sftp.h"\n' > $h/cssh.h
  printf 'module CSSH {\n    header "cssh.h"\n    export *\n}\n' > $h/module.modulemap
  echo "[$slice] done: $pfx/lib/libcssh.a"
}

for s in $SLICES; do build_slice $s; done

if (( ${#SLICES} == 3 )); then
  rm -rf $OUT/CSSH.xcframework
  xcodebuild -create-xcframework \
    -library $BUILD/ios/lib/libcssh.a    -headers $BUILD/ios/cssh-include \
    -library $BUILD/iossim/lib/libcssh.a -headers $BUILD/iossim/cssh-include \
    -library $BUILD/macos/lib/libcssh.a  -headers $BUILD/macos/cssh-include \
    -output $OUT/CSSH.xcframework
  echo "created $OUT/CSSH.xcframework"
fi
