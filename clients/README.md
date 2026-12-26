# AnyBot Native Clients (Flutter)

Single Flutter codebase in `clients/anybot_app/` targeting **Android first** (installable APK) and **Windows desktop** second (portable ZIP + MSIX). See `docs/architecture.md` §15 for the architecture.

## Shared-box toolchain

The Flutter SDK, JDK 17 and Android SDK are installed on the shared Linux box in durable paths outside `/workspace`:

| Component | Path |
| :--- | :--- |
| Flutter SDK (stable) | `/home/box/sdks/flutter` (`FLUTTER_HOME`) |
| Android SDK | `/home/box/sdks/android-sdk` (`ANDROID_HOME` / `ANDROID_SDK_ROOT`) |
| JDK 17 (Eclipse Temurin) | `/home/box/sdks/jdk-17` (`JAVA_HOME`) |
| Environment script | `/home/box/sdks/env.sh` (also sourced from `~/.bashrc`) |

Load the toolchain in any shell:

```bash
source /home/box/sdks/env.sh
flutter --version
flutter doctor
```

Installed Android packages: platform-tools, platforms `android-34`, `android-35`, `android-36`, build-tools `28.0.3`, `34.0.0`, `35.0.0`, `36.0.0`, and the NDK required by the Flutter engine. Flutter 3.50 requires Android SDK 36, which is why 36 is installed in addition to 34/35. All Android SDK licenses are accepted.

> The Linux desktop toolchain (clang, cmake, ninja, pkg-config) is not installed; it is not needed for Android or Windows builds.

## Local development

```bash
source /home/box/sdks/env.sh
cd clients/anybot_app
flutter pub get
flutter analyze
flutter test
flutter build apk --debug      # quick debug APK
flutter build apk --release    # release APK (debug-signed unless key.properties exists)
```

From the repository root, the Makefile provides the same steps (each target prints a skip message and succeeds if `clients/anybot_app/pubspec.yaml` does not exist yet):

```bash
make flutter-analyze
make flutter-test
make build-android-apk
```

Override the Flutter binary or app directory if needed: `make build-android-apk FLUTTER=/path/to/flutter FLUTTER_APP_DIR=clients/anybot_app`.

Build outputs:

- Android APK: `clients/anybot_app/build/app/outputs/flutter-apk/app-release.apk`
- Windows: `clients/anybot_app/build/windows/x64/runner/Release/`

## Android release signing

> **Never commit keystores (`*.jks`, `*.keystore`), `key.properties`, passwords or base64-encoded keystores.** These are ignored by `.gitignore`; keep backups of the keystore and its passwords somewhere safe (losing them means you cannot ship updates signed with the same key).

### 1. Create an upload keystore (once)

```bash
source /home/box/sdks/env.sh
keytool -genkeypair -v -keystore ~/anybot-upload-keystore.jks \
  -storetype JKS -keyalg RSA -keysize 2048 -validity 10000 -alias upload
```

Store the keystore **outside the repository**.

### 2. Local signing with `android/key.properties`

Create `clients/anybot_app/android/key.properties` (git-ignored):

```properties
storePassword=<keystore password>
keyPassword=<key password>
keyAlias=upload
storeFile=/home/box/anybot-upload-keystore.jks
```

The Android Gradle config must read this file and use it for the `release` build type, falling back to debug signing when it is absent (architecture §15.3). Then run `flutter build apk --release`.

### 3. CI signing with GitHub Actions secrets

Add these repository secrets (Settings → Secrets and variables → Actions):

| Secret | Value |
| :--- | :--- |
| `ANDROID_KEYSTORE_BASE64` | `base64 -w0 ~/anybot-upload-keystore.jks` output |
| `ANDROID_KEYSTORE_PASSWORD` | Keystore password |
| `ANDROID_KEY_ALIAS` | Key alias (e.g. `upload`) |
| `ANDROID_KEY_PASSWORD` | Key password |

When all four secrets are present, `.github/workflows/clients.yml` decodes the keystore to `android/app/upload-keystore.jks`, writes `android/key.properties` with an absolute `storeFile`, builds, and deletes both files in an `if: always()` cleanup step. Secrets are never printed. If any secret is missing (e.g. pull requests from forks), the build falls back to debug signing and still produces an installable APK.

## Windows desktop builds

Windows desktop apps can only be built on Windows. CI builds them on `windows-latest`:

1. `flutter build windows --release`
2. Zips `build/windows/x64/runner/Release` as `anybot-windows-x64.zip`
3. If `pubspec.yaml` contains an `msix_config:` section, runs `dart run msix:create --build-windows false` and adds the `.msix` package
4. Uploads everything as the `anybot-windows-package` artifact

To build locally on a Windows machine with Flutter and Visual Studio 2022 (Desktop development with C++ workload):

```powershell
cd clients\anybot_app
flutter pub get
flutter build windows --release
Compress-Archive -Path build\windows\x64\runner\Release\* -DestinationPath anybot-windows-x64.zip
dart run msix:create   # optional, requires the msix dev dependency and msix_config
```

## CI overview

`.github/workflows/clients.yml` runs on pushes to `main` and pull requests touching `clients/**` or the workflow itself, and on manual `workflow_dispatch`. A `check-scaffold` job skips the client jobs cleanly until `clients/anybot_app/pubspec.yaml` exists. Then `analyze-and-test` (ubuntu) runs `flutter analyze` and `flutter test`, followed by `build-android` (ubuntu, artifact `anybot-android-apk`) and `build-windows` (windows, artifact `anybot-windows-package`).
