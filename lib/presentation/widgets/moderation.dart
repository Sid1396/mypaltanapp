import 'package:flutter/material.dart';
import 'package:get/get.dart';
import '../../config/app_colors.dart';
import '../../data/services/api_service.dart';
import '../../utils/helpers/size_config.dart';
import '../../utils/helpers/snackbar_helper.dart';
import 'tournament_form_widgets.dart';

// Report offensive content and block abusive players (App Store Guideline 1.2). Reports reach MyPaltan staff, who review
// them within 24 hours; blocking hides that player's profile and the tournaments they organise from you.

const _reasons = [
  ('OFFENSIVE', 'Offensive or inappropriate', 'Rude names, photos or text'),
  ('FAKE', 'Fake or misleading', 'Not a real tournament, team or person'),
  ('SPAM', 'Spam', 'Ads or repeated junk'),
  ('ABUSE', 'Abuse or harassment', 'Bullying, threats or hate'),
  ('OTHER', 'Something else', ''),
];

/// Report a tournament or team (by code) or a player (by user id).
Future<void> showReportSheet({required String targetType, String? code, int? userId, required String label}) async {
  final reason = RxnString();
  final details = TextEditingController();
  final sending = false.obs;
  await Get.bottomSheet(
    Builder(
      builder: (sheet) => Obx(() => SheetFrame(title: 'Report $label', children: [
            Text('Tell us what is wrong. MyPaltan reviews every report within 24 hours.', style: tfStyle(13, color: Colors.white.withAlpha(160))),
            gapH(12),
            for (final (code, title, hint) in _reasons)
              GestureDetector(
                key: ValueKey('report-$code'),
                onTap: () => reason.value = code,
                child: Container(
                  margin: EdgeInsets.only(bottom: SizeConfig.h(8)),
                  padding: EdgeInsets.all(SizeConfig.r(12)),
                  decoration: BoxDecoration(
                    color: reason.value == code ? AppColors.primary.withAlpha(30) : const Color(0xFF1A1A1A),
                    borderRadius: BorderRadius.circular(SizeConfig.r(12)),
                    border: Border.all(color: reason.value == code ? AppColors.primary : Colors.white.withAlpha(20)),
                  ),
                  child: Row(children: [
                    Icon(reason.value == code ? Icons.radio_button_checked_rounded : Icons.radio_button_off_rounded,
                        color: reason.value == code ? AppColors.primary : Colors.white.withAlpha(120), size: SizeConfig.r(20)),
                    SizedBox(width: SizeConfig.w(10)),
                    Expanded(
                      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                        Text(title, style: tfStyle(14, weight: FontWeight.w700)),
                        if (hint.isNotEmpty) Text(hint, style: tfStyle(12, color: Colors.white.withAlpha(130))),
                      ]),
                    ),
                  ]),
                ),
              ),
            gapH(4),
            TextField(
              key: const ValueKey('report-details'),
              controller: details,
              maxLines: 3,
              maxLength: 1000,
              style: tfStyle(14),
              decoration: InputDecoration(
                hintText: 'Anything else we should know? (optional)',
                hintStyle: tfStyle(13, color: Colors.white.withAlpha(100)),
                filled: true,
                fillColor: const Color(0xFF1A1A1A),
                border: OutlineInputBorder(borderRadius: BorderRadius.circular(SizeConfig.r(12)), borderSide: BorderSide.none),
              ),
            ),
            gapH(8),
            SizedBox(
              width: double.infinity,
              child: ElevatedButton(
                key: const ValueKey('report-send'),
                onPressed: reason.value == null || sending.value
                    ? null
                    : () async {
                        sending.value = true;
                        try {
                          final res = await Get.find<ApiService>().moderation('report', {
                            'target_type': targetType,
                            if (code != null) 'code': code,
                            if (userId != null) 'user_id': userId,
                            'reason': reason.value,
                            'details': details.text.trim(),
                          });
                          if (sheet.mounted) Navigator.of(sheet).pop();
                          AppSnackbar.success('Report sent', res['message']?.toString() ?? 'Thanks. We will review it.');
                        } on ApiException catch (e) {
                          AppSnackbar.error('Could not send', e.message);
                        } finally {
                          sending.value = false;
                        }
                      },
                style: ElevatedButton.styleFrom(
                  backgroundColor: AppColors.negative,
                  disabledBackgroundColor: Colors.white.withAlpha(20),
                  padding: EdgeInsets.symmetric(vertical: SizeConfig.h(14)),
                  shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(SizeConfig.r(14))),
                ),
                child: Text(sending.value ? 'Sending…' : 'Send report', style: tfStyle(15, weight: FontWeight.w800)),
              ),
            ),
          ])),
    ),
    isScrollControlled: true,
  );
  details.dispose();
}

/// Block or unblock a player. Returns true when it changed.
Future<bool> setBlocked(int userId, String name, {required bool block}) async {
  if (block) {
    final ok = await Get.dialog<bool>(AlertDialog(
      backgroundColor: AppColors.darkSurface,
      title: Text('Block $name?', style: tfStyle(18, weight: FontWeight.w800)),
      content: Text("You won't see their profile or the tournaments they organise. They are not told. You can unblock them in Profile.",
          style: tfStyle(14, color: Colors.white.withAlpha(180))),
      actions: [
        TextButton(onPressed: () => Get.back(result: false), child: Text('Cancel', style: tfStyle(14, color: Colors.white.withAlpha(160)))),
        TextButton(
            key: const ValueKey('block-confirm'),
            onPressed: () => Get.back(result: true),
            child: Text('Block', style: tfStyle(14, weight: FontWeight.w800, color: AppColors.negative))),
      ],
    ));
    if (ok != true) return false;
  }
  try {
    final res = await Get.find<ApiService>().moderation(block ? 'block' : 'unblock', {'user_id': userId});
    AppSnackbar.success(block ? 'Blocked' : 'Unblocked', res['message']?.toString() ?? '');
    return true;
  } on ApiException catch (e) {
    AppSnackbar.error('Could not save', e.message);
    return false;
  }
}

/// Profile → Blocked players: everyone you blocked, with Unblock.
Future<void> showBlockedPlayersSheet() async {
  final list = <Map<String, dynamic>>[].obs;
  final loading = true.obs;
  Future<void> load() async {
    loading.value = true;
    try {
      final res = await Get.find<ApiService>().moderation('blocks');
      list.assignAll((res['blocks'] as List? ?? []).whereType<Map>().map((m) => Map<String, dynamic>.from(m)));
    } on ApiException catch (e) {
      AppSnackbar.error('Could not load', e.message);
    } finally {
      loading.value = false;
    }
  }

  load();
  await Get.bottomSheet(
    Obx(() => SheetFrame(title: 'Blocked players', children: [
          if (loading.value)
            const Center(child: CircularProgressIndicator(color: AppColors.primary))
          else if (list.isEmpty)
            Text("You haven't blocked anyone.", style: tfStyle(14, color: Colors.white.withAlpha(150)))
          else
            for (final b in list)
              Padding(
                padding: EdgeInsets.only(bottom: SizeConfig.h(8)),
                child: Row(children: [
                  Expanded(child: Text('${b['name'] ?? 'Player'}', style: tfStyle(15, weight: FontWeight.w700))),
                  TextButton(
                    key: ValueKey('unblock-${b['user_id']}'),
                    onPressed: () async {
                      if (await setBlocked((b['user_id'] as num).toInt(), '${b['name']}', block: false)) load();
                    },
                    child: Text('Unblock', style: tfStyle(14, weight: FontWeight.w700, color: AppColors.primary)),
                  ),
                ]),
              ),
        ])),
    isScrollControlled: true,
  );
}

/// The ⋯ menu for a player profile (not your own): report, block / unblock.
Future<void> showPlayerMenu({required int userId, required String name, required bool blocked, required VoidCallback onChanged}) async {
  await Get.bottomSheet(
    Builder(
      builder: (sheet) => SheetFrame(title: name, children: [
        ListTile(
          key: const ValueKey('player-report'),
          contentPadding: EdgeInsets.zero,
          leading: const Icon(Icons.flag_outlined, color: Colors.white),
          title: Text('Report player', style: tfStyle(15, weight: FontWeight.w700)),
          onTap: () {
            Navigator.of(sheet).pop();
            showReportSheet(targetType: 'USER', userId: userId, label: 'player');
          },
        ),
        ListTile(
          key: const ValueKey('player-block'),
          contentPadding: EdgeInsets.zero,
          leading: Icon(blocked ? Icons.lock_open_rounded : Icons.block_rounded, color: AppColors.negative),
          title: Text(blocked ? 'Unblock player' : 'Block player', style: tfStyle(15, weight: FontWeight.w700, color: AppColors.negative)),
          onTap: () async {
            Navigator.of(sheet).pop();
            if (await setBlocked(userId, name, block: !blocked)) onChanged();
          },
        ),
      ]),
    ),
  );
}
