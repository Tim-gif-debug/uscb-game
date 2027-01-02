// Runs after "Apply signing". Makes the iPhone app ask Apple for the person's age range where
// the law requires it (California Digital Age Assurance Act). Nothing is saved or sent.
// usage: node ios-agerange.cjs <bundle id> <profile plist or "">
const fs = require('fs'), path = require('path');
const [bid, profile] = process.argv.slice(2);
const app = path.join(process.cwd(), 'ios', 'App');
const KEY = 'com.apple.developer.declared-age-range';
if (profile && !fs.readFileSync(profile, 'utf8').includes(KEY)) {
  console.error('The App Store profile for ' + bid + ' does not include Declared Age Range. Turn it on for this app ID at developer.apple.com, then build again.');
  process.exit(1);
}
// 1. The request itself
const del = path.join(app, 'App', 'AppDelegate.swift');
let s = fs.readFileSync(del, 'utf8');
if (!s.includes('AgeRangeCheck')) {
  const sig = /didFinishLaunchingWithOptions[^{]*\{/;
  if (!sig.test(s)) throw new Error('AppDelegate.swift has a shape this script does not know');
  s = s.replace(sig, m => m + '\n        AgeRangeCheck.start()');
  s = s.replace(/import UIKit\n/, 'import UIKit\nimport DeclaredAgeRange\n');
  if (!s.includes('import DeclaredAgeRange')) throw new Error('Could not add the import');
  s += `
/// Asks Apple for the age range where Apple reports that the law requires it.
/// Runs each time the app becomes active until it gets an answer. Nothing is saved, logged or sent.
@MainActor enum AgeRangeCheck {
    private static var busy = false
    private static var done = false

    static func start() {
        // The notification is posted for apps with and without a scene delegate.
        NotificationCenter.default.addObserver(forName: UIApplication.didBecomeActiveNotification, object: nil, queue: .main) { _ in
            Task { @MainActor in await ask() }
        }
    }

    private static func ask() async {
        guard !busy, !done, #available(iOS 26.2, *) else { return }
        busy = true
        defer { busy = false }
        do {
            let required: Bool
            if #available(iOS 26.4, *) {
                required = try await AgeRangeService.shared.requiredRegulatoryFeatures.contains(.declaredAgeRangeRequired)
            } else {
                required = try await AgeRangeService.shared.isEligibleForAgeFeatures
            }
            guard required else { done = true; return }
            guard let top = topController() else { return }
            _ = try await AgeRangeService.shared.requestAgeRange(ageGates: 13, 16, 18, in: top)
            done = true
        } catch {
            // Not available right now. The next time the app becomes active it asks again.
        }
    }

    private static func topController() -> UIViewController? {
        let scenes = UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }
        let windows = scenes.flatMap { $0.windows }
        var top = (windows.first { $0.isKeyWindow } ?? windows.first)?.rootViewController
        while let next = top?.presentedViewController { top = next }
        return top
    }
}
`;
  fs.writeFileSync(del, s);
}
// 2. The entitlement, added to any the app already has
const ent = path.join(app, 'App', 'App.entitlements');
const pbxPath = path.join(app, 'App.xcodeproj', 'project.pbxproj');
let pbx = fs.readFileSync(pbxPath, 'utf8');
const linked = /CODE_SIGN_ENTITLEMENTS = /.test(pbx);
let e = linked && fs.existsSync(ent) ? fs.readFileSync(ent, 'utf8')
  : '<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n<plist version="1.0">\n<dict>\n</dict>\n</plist>\n';
if (!e.includes(KEY)) e = e.replace('</dict>', '\t<key>' + KEY + '</key>\n\t<true/>\n</dict>');
if (!e.includes(KEY)) throw new Error('Could not write the entitlement');
fs.writeFileSync(ent, e);
let n = 0;
pbx = pbx.replace(/buildSettings = \{([\s\S]*?)\n(\t*)\};/g, (m, body, ind) => {
  if (!body.includes('PRODUCT_BUNDLE_IDENTIFIER = ' + bid)) return m;
  n++;
  return body.includes('CODE_SIGN_ENTITLEMENTS = ') ? m : 'buildSettings = {' + body + '\n' + ind + '\tCODE_SIGN_ENTITLEMENTS = App/App.entitlements;\n' + ind + '};';
});
if (!n) throw new Error('No build settings found for ' + bid);
fs.writeFileSync(pbxPath, pbx);
console.log('Age range request added to ' + n + ' build configuration(s).');
