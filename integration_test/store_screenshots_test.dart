import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:get/get.dart';
import 'package:get_storage/get_storage.dart';
import 'package:integration_test/integration_test.dart';
import 'package:mypaltan/config/app_constants.dart';
import 'package:mypaltan/config/app_routes.dart';
import 'package:mypaltan/main.dart' as app;

/// App Store screenshots: Home, a tournament (Fixtures, Stats), a match scorecard. Saved to build/screenshots/.
/// Run on the iPhone 6.9" simulator with:
///   flutter drive --driver=test_driver/integration_test.dart --target=integration_test/store_screenshots_test.dart \
///     --dart-define=TOKEN=... --dart-define=PHONE=... --dart-define=CODE=VPLS07 --dart-define=MATCH=91
const token = String.fromEnvironment('TOKEN');
const phone = String.fromEnvironment('PHONE');
const code = String.fromEnvironment('CODE');
const matchId = int.fromEnvironment('MATCH');

Future<void> pumpUntil(WidgetTester t, Finder f, {Duration timeout = const Duration(seconds: 60)}) async {
  final end = DateTime.now().add(timeout);
  while (DateTime.now().isBefore(end)) {
    await t.pump(const Duration(milliseconds: 250));
    if (f.evaluate().isNotEmpty) return;
  }
  throw TestFailure('Timed out waiting for $f');
}

Future<void> pumpFor(WidgetTester t, Duration d) async {
  final end = DateTime.now().add(d);
  while (DateTime.now().isBefore(end)) {
    await t.pump(const Duration(milliseconds: 100));
  }
}

void main() {
  final binding = IntegrationTestWidgetsFlutterBinding.ensureInitialized();

  testWidgets('store screenshots', (t) async {
    await GetStorage.init();
    final box = GetStorage();
    await box.erase();
    await box.write(AppConstants.jwtTokenKey, token);
    await box.write(AppConstants.userPhoneKey, phone);
    app.main();
    var n = 1;
    Future<void> shot(String name) async {
      await pumpFor(t, const Duration(seconds: 3)); // images load
      await binding.convertFlutterSurfaceToImage();
      await t.pump();
      await binding.takeScreenshot('${n++}_$name');
    }

    // The splash waits for "Slide to Play", even when logged in.
    await pumpUntil(t, find.text('Slide to Play'));
    await pumpFor(t, const Duration(seconds: 2));
    // The play button sits at the left end of the bar; drag it across.
    final y = t.getCenter(find.text('Slide to Play')).dy;
    final w = t.view.physicalSize.width / t.view.devicePixelRatio;
    await t.timedDragFrom(Offset(w * 0.17, y), Offset(w * 0.75, 0), const Duration(milliseconds: 600));
    await pumpFor(t, const Duration(seconds: 5));
    if (Get.currentRoute != AppRoutes.home) Get.offAllNamed(AppRoutes.home); // a test account may skip sign-up steps
    await pumpUntil(t, find.byKey(const ValueKey('nav-create')), timeout: const Duration(seconds: 30));
    await pumpFor(t, const Duration(seconds: 10)); // home sections load
    await shot('home');

    Get.toNamed(AppRoutes.tournament, arguments: {'code': code});
    await pumpUntil(t, find.byKey(const ValueKey('tournament-tab-0')));
    await t.tap(find.byKey(const ValueKey('tournament-tab-0')));
    await shot('tournament');
    await t.tap(find.byKey(const ValueKey('tournament-tab-2')));
    await shot('fixtures');
    await t.ensureVisible(find.byKey(const ValueKey('tournament-tab-3')));
    await t.pump();
    await t.tap(find.byKey(const ValueKey('tournament-tab-3')));
    await pumpFor(t, const Duration(seconds: 10)); // stats load
    await shot('stats');

    Get.toNamed(AppRoutes.match, arguments: {'id': matchId});
    await pumpFor(t, const Duration(seconds: 6));
    await shot('match');
  });
}
