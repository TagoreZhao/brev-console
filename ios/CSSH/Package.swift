// swift-tools-version:5.9
// libssh2 + OpenSSL (libcrypto), built from official source by ../scripts/build-cssh.sh into CSSH.xcframework.
import PackageDescription

let package = Package(
    name: "CSSH",
    platforms: [.iOS(.v16), .macOS(.v13)],
    products: [.library(name: "CSSH", targets: ["CSSH"])],
    targets: [.binaryTarget(name: "CSSH", path: "CSSH.xcframework")]
)
