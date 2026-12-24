#!/usr/bin/env bash
set -euo pipefail
SDK="$ANDROID_HOME"
export PATH="$SDK/platform-tools:$SDK/emulator:$SDK/cmdline-tools/latest/bin:$PATH"
sudo chmod 666 /dev/kvm
image="system-images;android-34;google_apis;x86_64"
timeout 200 sdkmanager "platforms;android-35" "build-tools;35.0.0" "$image" emulator
export ANDROID_AVD_HOME="$RUNNER_TEMP/avd"
mkdir -p "$ANDROID_AVD_HOME"
echo no | timeout 60 avdmanager create avd -n phone -p "$ANDROID_AVD_HOME/phone.avd" -k "$image" -d pixel_6 --force
test -f "$ANDROID_AVD_HOME/phone.avd/config.ini"
printf 'avd.ini.encoding=UTF-8\npath=%s/phone.avd\ntarget=android-34\n' "$ANDROID_AVD_HOME" > "$ANDROID_AVD_HOME/phone.ini"
emulator -list-avds
adb start-server
emulator -avd phone -no-window -gpu swiftshader -no-audio -no-boot-anim -no-snapshot -memory 3072 > /tmp/emulator.log 2>&1 &
timeout 120 adb wait-for-device || { cat /tmp/emulator.log; exit 1; }
for i in {1..150}; do
  if adb shell getprop sys.boot_completed | grep -q 1; then break; fi
  sleep 2
done
adb shell input keyevent 82
adb shell wm size 1080x2340
adb shell wm density 440
adb reverse tcp:8765 tcp:8765
cd "$(mktemp -d)"
cat >AndroidManifest.xml <<'EOF'
<manifest xmlns:android="http://schemas.android.com/apk/res/android" package="org.dynacity.bench">
<uses-sdk android:minSdkVersion="28" android:targetSdkVersion="35"/>
<uses-permission android:name="android.permission.INTERNET"/>
<application android:usesCleartextTraffic="true" android:hardwareAccelerated="true" android:theme="@android:style/Theme.Material.Light.NoActionBar">
<activity android:name=".Bench" android:exported="true"/></application></manifest>
EOF
cat >Bench.java <<'EOF'
package org.dynacity.bench;
import android.app.Activity;
import android.webkit.*;
public class Bench extends Activity {
 public void onCreate(android.os.Bundle state){
  super.onCreate(state);
  WebView w=new WebView(this);
  w.setWebChromeClient(new WebChromeClient());
  w.getSettings().setJavaScriptEnabled(true);
  w.getSettings().setDomStorageEnabled(true);
  w.getSettings().setCacheMode(WebSettings.LOAD_NO_CACHE);
  setContentView(w);
  w.loadUrl("http://127.0.0.1:8765/?traffic=1&hour=17&trafficStats=1");
 }
}
EOF
export PATH="$SDK/build-tools/35.0.0:$PATH"
jar="$SDK/platforms/android-35/android.jar"
javac --release 8 -cp "$jar" -d . Bench.java
d8 --min-api 28 --lib "$jar" org/dynacity/bench/Bench.class
aapt package -f -M AndroidManifest.xml -I "$jar" -F test.apk
zip -q test.apk classes.dex
keytool -genkeypair -alias test -keyalg RSA -keystore test.jks -storepass android -keypass android -dname CN=Benchmark -validity 2
apksigner sign --ks test.jks --ks-pass pass:android test.apk
adb install test.apk
