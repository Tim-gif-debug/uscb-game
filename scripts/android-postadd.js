// Runs once after `npx cap add android`. Sets orientation, full screen,
// the home-screen name, and release signing from the keystore that Codemagic injects.
const fs = require('fs'), path = require('path');
const root = path.join(__dirname, '..', 'android');

// 1. Release signing and version numbers from Codemagic's environment
const gradlePath = path.join(root, 'app', 'build.gradle');
let gradle = fs.readFileSync(gradlePath, 'utf8');
if (!gradle.includes('CM_KEYSTORE_PATH')) {
  gradle = gradle.replace(
    /android \{\n/,
    'android {\n    signingConfigs {\n        release {\n' +
    '            if (System.getenv("CM_KEYSTORE_PATH")) {\n' +
    '                storeFile file(System.getenv("CM_KEYSTORE_PATH"))\n' +
    '                storePassword System.getenv("CM_KEYSTORE_PASSWORD")\n' +
    '                keyAlias System.getenv("CM_KEY_ALIAS")\n' +
    '                keyPassword System.getenv("CM_KEY_PASSWORD")\n' +
    '            }\n        }\n    }\n'
  );
  gradle = gradle.replace(
    /release \{\n\s+minifyEnabled (?:true|false)/,
    'release {\n            signingConfig signingConfigs.release\n            minifyEnabled false'
  );
  gradle = gradle.replace(/versionCode \d+/, 'versionCode (project.hasProperty("versionCode") ? project.property("versionCode").toInteger() : 1)');
  gradle = gradle.replace(/versionName "[^"]*"/, 'versionName (project.hasProperty("versionName") ? project.property("versionName") : "1.0")');
  fs.writeFileSync(gradlePath, gradle);
}

// 2. Orientation (portrait by default, sensorLandscape when ANDROID_ORIENTATION says so)
const orientation = process.env.ANDROID_ORIENTATION || 'portrait';
const manifestPath = path.join(root, 'app', 'src', 'main', 'AndroidManifest.xml');
let manifest = fs.readFileSync(manifestPath, 'utf8');
if (!manifest.includes('screenOrientation')) {
  manifest = manifest.replace('<activity', '<activity\n            android:screenOrientation="' + orientation + '"');
}
fs.writeFileSync(manifestPath, manifest);

// 3. Name under the icon
const appName = process.env.ANDROID_APP_NAME || 'Comics Tycoon';
const stringsPath = path.join(root, 'app', 'src', 'main', 'res', 'values', 'strings.xml');
let strings = fs.readFileSync(stringsPath, 'utf8');
strings = strings.replace(/<string name="app_name">[^<]*<\/string>/, '<string name="app_name">' + appName + '</string>');
fs.writeFileSync(stringsPath, strings);
console.log('Android project patched: signing, versions, ' + orientation + ', name.');

// 4. Age range request (California Digital Age Assurance Act). The app asks Google Play
// for the age range only where Play says sharing is mandatory. Nothing is saved or sent.
const AGE_DEP = "implementation 'com.google.android.play:age-signals:0.0.6'";
gradle = fs.readFileSync(gradlePath, 'utf8');
if (!gradle.includes('play:age-signals')) {
  gradle = gradle.replace(/\ndependencies \{\n/, '\ndependencies {\n    ' + AGE_DEP + '\n');
  if (!gradle.includes('play:age-signals')) throw new Error('Age signals: no dependencies block in app/build.gradle');
  fs.writeFileSync(gradlePath, gradle);
}
const javaRoot = path.join(root, 'app', 'src', 'main', 'java');
const findMain = dir => fs.readdirSync(dir, { withFileTypes: true }).map(e => e.isDirectory() ? findMain(path.join(dir, e.name)) : e.name === 'MainActivity.java' ? path.join(dir, e.name) : null).find(Boolean);
const mainPath = findMain(javaRoot);
if (!mainPath) throw new Error('Age signals: MainActivity.java not found');
let main = fs.readFileSync(mainPath, 'utf8');
if (!main.includes('AgeRange.ask')) {
  const pkg = main.match(/package ([\w.]+);/)[1];
  fs.writeFileSync(path.join(path.dirname(mainPath), 'AgeRange.java'), `package ${pkg};

import android.app.Activity;
import com.google.android.play.agesignals.AgeSignalsAccessRequest;
import com.google.android.play.agesignals.AgeSignalsManager;
import com.google.android.play.agesignals.AgeSignalsManagerFactory;
import com.google.android.play.agesignals.AgeSignalsRequest;
import com.google.android.play.agesignals.ApplicableAgeFeaturesRequest;
import com.google.android.play.agesignals.model.AgeSignalsStatus;
import com.google.android.play.agesignals.model.ApplicableAgeFeature;

/**
 * Asks Google Play for the age range where Play reports that the law requires it.
 * Runs each time the app comes to the front until it gets an answer. Nothing is saved, logged or sent.
 */
final class AgeRange {
    private static boolean busy;
    private static boolean done;

    private AgeRange() {}

    static void ask(Activity activity) {
        if (busy || done) return;
        busy = true;
        try {
            AgeSignalsManager m = AgeSignalsManagerFactory.create(activity.getApplicationContext());
            m.getApplicableAgeFeatures(ApplicableAgeFeaturesRequest.builder().build())
                .addOnSuccessListener(f -> {
                    boolean required = f.features() != null && f.features().contains(ApplicableAgeFeature.MANDATORY_SHARING);
                    if (!required) {
                        busy = false;
                        done = true;
                    } else if (activity.isFinishing() || activity.isDestroyed()) {
                        busy = false;
                    } else {
                        request(activity, m);
                    }
                })
                .addOnFailureListener(e -> busy = false);
        } catch (Throwable t) {
            busy = false;
        }
    }

    private static void request(Activity activity, AgeSignalsManager m) {
        try {
            m.requestAgeSignalsAccess(AgeSignalsAccessRequest.builder().setActivity(activity).build())
                .addOnSuccessListener(a -> {
                    Integer status = a.ageSignalsStatus();
                    if (status == null || status != AgeSignalsStatus.SHARED) {
                        busy = false;
                        done = true;
                        return;
                    }
                    check(m);
                })
                .addOnFailureListener(e -> busy = false);
        } catch (Throwable t) {
            busy = false;
        }
    }

    private static void check(AgeSignalsManager m) {
        try {
            m.checkAgeSignals(AgeSignalsRequest.builder().build())
                .addOnSuccessListener(r -> {
                    busy = false;
                    done = true;
                })
                .addOnFailureListener(e -> busy = false);
        } catch (Throwable t) {
            busy = false;
        }
    }
}
`);
  const before = main;
  if (/void onResume\(/.test(main)) main = main.replace(/(super\.onResume\(\);)/, '$1\n        AgeRange.ask(this);');
  else main = main.replace(/class MainActivity extends BridgeActivity\s*\{/, `class MainActivity extends BridgeActivity {
    @Override
    public void onResume() {
        super.onResume();
        AgeRange.ask(this);
    }
`);
  if (main === before) throw new Error('Age signals: MainActivity.java has a shape this script does not know');
  fs.writeFileSync(mainPath, main);
}
console.log('Age range request added.');
