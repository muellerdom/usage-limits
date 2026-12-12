#!/bin/bash
set -eu
cd "$(dirname "$0")"
root="$PWD"
out="$(mktemp -d /private/tmp/usage-limits.XXXXXXXX)"
trap 'rm -rf "$out"' EXIT
app="$out/Usage Limits.app/Contents"
mkdir -p "$app/MacOS" "$app/Resources" build/modules
cd /private/tmp
compile() {
    xcrun swiftc -target "$(uname -m)-apple-macosx14.0" -module-cache-path "$root/build/modules" "$@"
}
compile "$root/Sources/Quota.swift" "$root/Sources/Providers.swift" "$root/Tests/main.swift" -o "$out/tests"
"$out/tests"
compile -O "$root"/Sources/*.swift -o "$app/MacOS/UsageLimits"
cp "$root"/Resources/* "$app/Resources/"
cp "$root/Info.plist" "$app/"
codesign --force --sign - "$out/Usage Limits.app"
codesign --verify "$out/Usage Limits.app"
cd "$root"
# Replace the executable inode so macOS discards the previous code signature.
stage="$(mktemp -d build/stage.XXXXXXXX)"
cp -R "$out/Usage Limits.app" "$stage/"
if [ -d "build/Usage Limits.app" ]; then
    mv "build/Usage Limits.app" "$stage/previous.app"
fi
mv "$stage/Usage Limits.app" build/
rm -rf "$stage"
"build/Usage Limits.app/Contents/MacOS/UsageLimits" --verify-icons
