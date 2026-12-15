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
