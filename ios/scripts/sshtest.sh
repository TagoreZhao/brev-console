#!/bin/zsh
# Build and run ios/sshtest: the iOS app's SSH code, compiled for the Mac, against a running instance.
#   ios/scripts/sshtest.sh <org> <instance>
set -euo pipefail
ROOT=${0:A:h:h}
[[ -f $ROOT/build/macos/lib/libcssh.a ]] || $ROOT/scripts/build-cssh.sh macos
swiftc -O -swift-version 5 -I $ROOT/build/macos/cssh-include -L $ROOT/build/macos/lib -lcssh \
  -o $ROOT/build/sshtest $ROOT/sshtest/main.swift $ROOT/BrevConsole/SSHSession.swift $ROOT/BrevConsole/BrevCore.swift
exec $ROOT/build/sshtest "$@"
