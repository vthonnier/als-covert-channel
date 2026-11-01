"""Build java/LightStreamer.java into build/light_streamer.dex.

Requires only a JDK (javac, java) on PATH. The build tools are downloaded
once into build/tools/:
  - android.jar stubs (Maven Central, com.google.android:android)
  - R8/D8 (Google Maven, com.android.tools:r8)
"""

import subprocess
import sys
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC = HERE / "java" / "LightStreamer.java"
BUILD = HERE.parent / "build"
TOOLS = BUILD / "tools"
DEX = BUILD / "light_streamer.dex"

ANDROID_JAR = TOOLS / "android-4.1.1.4.jar"
ANDROID_URL = "https://repo1.maven.org/maven2/com/google/android/android/4.1.1.4/android-4.1.1.4.jar"
R8_JAR = TOOLS / "r8-8.2.42.jar"
R8_URL = "https://maven.google.com/com/android/tools/r8/8.2.42/r8-8.2.42.jar"


def download(url, dest):
    if dest.exists():
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    print(f"Downloading {url}", file=sys.stderr)
    with urllib.request.urlopen(url) as response, open(dest, "wb") as f:
        while chunk := response.read(65536):
            f.write(chunk)


def is_stale():
    return not DEX.exists() or DEX.stat().st_mtime < SRC.stat().st_mtime


def build(force=False):
    """Return the path of the dex, (re)building it if the source changed."""
    if not force and not is_stale():
        return DEX
    download(ANDROID_URL, ANDROID_JAR)
    download(R8_URL, R8_JAR)
    classes = BUILD / "classes"
    classes.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            "javac",
            "--release",
            "8",
            "-Xlint:-options",
            "-cp",
            str(ANDROID_JAR),
            "-d",
            str(classes),
            str(SRC),
        ],
        check=True,
    )
    class_files = [str(p) for p in classes.rglob("*.class")]
    subprocess.run(
        [
            "java",
            "-cp",
            str(R8_JAR),
            "com.android.tools.r8.D8",
            "--min-api",
            "26",
            "--lib",
            str(ANDROID_JAR),
            "--output",
            str(BUILD),
            *class_files,
        ],
        check=True,
    )
    (BUILD / "classes.dex").replace(DEX)
    print(f"Built {DEX}", file=sys.stderr)
    return DEX


if __name__ == "__main__":
    build(force=True)
