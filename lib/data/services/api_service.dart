import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'package:http/http.dart' as http;
import 'package:http_parser/http_parser.dart' show MediaType;
import 'package:get/get.dart';
import '../providers/local_storage_provider.dart';

class ApiException implements Exception {
  final String message;
  const ApiException(this.message);

  @override
  String toString() => message;
}

class ApiService extends GetxService {
  static const _base = 'https://n8n.sippzy.com/webhook/v2';
  static const _timeout = Duration(seconds: 25);

  /// Called when an authenticated request comes back 401 (expired or invalid login).
  void Function()? onUnauthorized;

  LocalStorageProvider get _store => Get.find<LocalStorageProvider>();

  String? get token => _store.readJwtToken();

  Map<String, String> get _authHeaders => {
        'Content-Type': 'application/json',
        'Authorization': 'Bearer ${token ?? ''}',
      };

  Future<Map<String, dynamic>> _send(Future<http.Response> Function() request, {bool authed = false}) async {
    final http.Response res;
    try {
      res = await request().timeout(_timeout);
    } on SocketException {
      throw const ApiException('No internet connection. Check your network and try again.');
    } on TimeoutException {
      throw const ApiException('The server is taking too long. Please try again.');
    } on http.ClientException {
      throw const ApiException('No internet connection. Check your network and try again.');
    }
    return _decode(res.statusCode, res.body, authed: authed);
  }

  Map<String, dynamic> _decode(int status, String body, {required bool authed}) {
    Map<String, dynamic> data;
    try {
      data = jsonDecode(body) as Map<String, dynamic>;
    } catch (_) {
      throw const ApiException('Something went wrong. Please try again.');
    }
    if (authed && status == 401) onUnauthorized?.call();
    return data;
  }

  Future<Map<String, dynamic>> sendOtp(String phone) => _send(() => http.post(
        Uri.parse('$_base/auth/send-otp'),
        headers: {'Content-Type': 'application/json'},
        body: jsonEncode({'phone': phone}),
      ));

  Future<Map<String, dynamic>> verifyOtp(String phone, String otp) => _send(() => http.post(
        Uri.parse('$_base/auth/verify-otp'),
        headers: {'Content-Type': 'application/json'},
        body: jsonEncode({'phone': phone, 'otp': otp}),
      ));

  Future<Map<String, dynamic>> getProfile() => _send(
        () => http.get(Uri.parse('$_base/users/profile'), headers: _authHeaders),
        authed: true,
      );

  Future<Map<String, dynamic>> completeProfile(Map<String, dynamic> body) => _send(
        () => http.post(Uri.parse('$_base/users/complete-profile'), headers: _authHeaders, body: jsonEncode(body)),
        authed: true,
      );

  Future<Map<String, dynamic>> updateProfile(Map<String, dynamic> body) => _send(
        () => http.post(Uri.parse('$_base/users/profile/update'), headers: _authHeaders, body: jsonEncode(body)),
        authed: true,
      );

  /// Every listed tournament (live, upcoming, completed), 20 a page. [status] ALL | LIVE | OPEN | DONE.
  Future<Map<String, dynamic>> getAllTournaments({String sport = 'ALL', String status = 'ALL', int offset = 0}) => _send(
        () => http.get(Uri.parse('$_base/tournaments/all?sport=$sport&status=$status&offset=$offset'), headers: _authHeaders),
        authed: true,
      );

  Future<Map<String, dynamic>> getHome() => _send(
        () => http.get(Uri.parse('$_base/home'), headers: _authHeaders),
        authed: true,
      );

  Future<Map<String, dynamic>> getNotifications() => _send(
        () => http.get(Uri.parse('$_base/notifications'), headers: _authHeaders),
        authed: true,
      );

  Future<Map<String, dynamic>> markNotificationsRead() => _send(
        () => http.post(Uri.parse('$_base/notifications/read-all'), headers: _authHeaders, body: '{}'),
        authed: true,
      );

  Future<Map<String, dynamic>> uploadPhoto(String filePath) =>
      _multipart('users/photo', files: {'photo': (filePath, MediaType('image', 'jpeg'))});

  // ─── Tournaments ──────────────────────────────────────────────

  /// Uploads one tournament file. [kind] is TOURNAMENT_LOGO, TOURNAMENT_BANNER, TOURNAMENT_DOC,
  /// SPONSOR_LOGO, SPONSOR_BANNER or PAYMENT_QR. Returns `key`, `url`, `mime_type`, `size_bytes`.
  Future<Map<String, dynamic>> uploadFile(String kind, String filePath, String mimeType) {
    final parts = mimeType.split('/');
    return _multipart('uploads', fields: {'kind': kind}, files: {'file': (filePath, MediaType(parts[0], parts[1]))});
  }

  Future<Map<String, dynamic>> saveTournament(Map<String, dynamic> body) => _send(
        () => http.post(Uri.parse('$_base/tournaments/save'), headers: _authHeaders, body: jsonEncode(body)),
        authed: true,
      );

  /// [entryType] OPEN (any team can register) or IN_HOUSE (invite code only). Listed for everyone once approved.
  Future<Map<String, dynamic>> publishTournament(String code, {required String entryType}) => _send(
        () => http.post(Uri.parse('$_base/tournaments/publish'),
            headers: _authHeaders, body: jsonEncode({'code': code, 'entry_type': entryType})),
        authed: true,
      );

  /// Organiser: switch Open / In-house, or [reset] the invite code (the old one stops working).
  Future<Map<String, dynamic>> setTournamentInvite(String code, {String? entryType, bool reset = false}) => _send(
        () => http.post(Uri.parse('$_base/tournaments/invite'),
            headers: _authHeaders, body: jsonEncode({'code': code, if (entryType != null) 'entry_type': entryType, 'reset': reset})),
        authed: true,
      );

  Future<Map<String, dynamic>> getTournament(String code) => _send(
        () => http.get(Uri.parse('$_base/tournaments/detail?code=${Uri.encodeQueryComponent(code)}'), headers: _authHeaders),
        authed: true,
      );

  /// Deletes a draft the user organises. Published tournaments cannot be deleted.
  Future<Map<String, dynamic>> deleteTournament(String code) => _send(
        () => http.post(Uri.parse('$_base/tournaments/delete'), headers: _authHeaders, body: jsonEncode({'code': code})),
        authed: true,
      );

  Future<Map<String, dynamic>> getMyTournaments() => _send(
        () => http.get(Uri.parse('$_base/tournaments/mine'), headers: _authHeaders),
        authed: true,
      );

  /// "Notify me when registration opens" on a featured league (or undo it).
  Future<Map<String, dynamic>> featuredInterest(String slug, bool interested) => _send(
        () => http.post(Uri.parse('$_base/featured/interest'), headers: _authHeaders, body: jsonEncode({'slug': slug, 'interested': interested})),
        authed: true,
      );

  /// Deletes the logged-in person's account and personal data (Profile → Delete account).
  Future<Map<String, dynamic>> deleteAccount() => _send(
        () => http.post(Uri.parse('$_base/users/delete-account'), headers: _authHeaders, body: jsonEncode({'confirm': 'DELETE'})),
        authed: true,
      );

  /// The coach's squad for a tournament registered on mypaltan.com: load, or APPROVE / REJECT / REMOVE a player.
  /// Same endpoint and rules as the coach page on the website.
  Future<Map<String, dynamic>> manageWebSquad(int entryId, {String action = 'LOAD', int? memberId}) => _send(
        () => http.post(Uri.parse('$_base/public/team-manage'),
            headers: _authHeaders, body: jsonEncode({'entry_id': entryId, 'action': action, if (memberId != null) 'member_id': memberId})),
        authed: true,
      );

  /// Sends batched home-banner views and taps: [{banner_id, views, taps}].
  Future<Map<String, dynamic>> trackBanners(List<Map<String, int>> events) => _send(
        () => http.post(Uri.parse('$_base/home/banners/track'), headers: _authHeaders, body: jsonEncode({'events': events})),
        authed: true,
      );

  /// Sends batched sponsor impressions: [{sponsor_id, views, taps}].
  Future<Map<String, dynamic>> trackSponsors(List<Map<String, int>> events) => _send(
        () => http.post(Uri.parse('$_base/sponsors/track'), headers: _authHeaders, body: jsonEncode({'events': events})),
        authed: true,
      );

  // ─── Teams ────────────────────────────────────────────────────

  /// Creates a team (no code) or edits one (code). Returns `code`.
  Future<Map<String, dynamic>> saveTeam(Map<String, dynamic> body) => _send(
        () => http.post(Uri.parse('$_base/teams/save'), headers: _authHeaders, body: jsonEncode(body)),
        authed: true,
      );

  Future<Map<String, dynamic>> getMyTeams() => _send(
        () => http.get(Uri.parse('$_base/teams/mine'), headers: _authHeaders),
        authed: true,
      );

  Future<Map<String, dynamic>> getTeam(String code) => _send(
        () => http.get(Uri.parse('$_base/teams/detail?code=${Uri.encodeQueryComponent(code)}'), headers: _authHeaders),
        authed: true,
      );

  Future<Map<String, dynamic>> joinTeam(String code) => _send(
        () => http.post(Uri.parse('$_base/teams/join'), headers: _authHeaders, body: jsonEncode({'code': code})),
        authed: true,
      );

  /// Team actions: LEAVE, REMOVE, SET_ROLE, MAKE_CAPTAIN, SET_JERSEY, ADD_GUEST, EDIT_GUEST.
  Future<Map<String, dynamic>> manageTeam(Map<String, dynamic> body) => _send(
        () => http.post(Uri.parse('$_base/teams/manage'), headers: _authHeaders, body: jsonEncode(body)),
        authed: true,
      );

  // ─── Team registration for tournaments ───────────────────────

  Future<Map<String, dynamic>> getRegistrationOptions(String tournamentCode, {String invite = ''}) => _send(
        () => http.get(
            Uri.parse('$_base/entries/options?code=${Uri.encodeQueryComponent(tournamentCode)}'
                '${invite.isEmpty ? '' : '&invite=${Uri.encodeQueryComponent(invite)}'}'),
            headers: _authHeaders),
        authed: true,
      );

  Future<Map<String, dynamic>> registerTeam(Map<String, dynamic> body) => _send(
        () => http.post(Uri.parse('$_base/entries/register'), headers: _authHeaders, body: jsonEncode(body)),
        authed: true,
      );

  Future<Map<String, dynamic>> getTournamentEntries(String tournamentCode) => _send(
        () => http.get(Uri.parse('$_base/entries/list?code=${Uri.encodeQueryComponent(tournamentCode)}'), headers: _authHeaders),
        authed: true,
      );

  /// A player joins a team's squad from the captain's squad link. preview: only report whether they can.
  Future<Map<String, dynamic>> joinSquad(String tournamentCode, String teamCode, {bool preview = false}) => _send(
        () => http.post(Uri.parse('$_base/entries/join'),
            headers: _authHeaders, body: jsonEncode({'tournament_code': tournamentCode, 'team_code': teamCode, 'preview': preview})),
        authed: true,
      );

  /// Coach / captain / vice-captain adds or removes squad players (team member ids) until the deadline.
  Future<Map<String, dynamic>> updateSquad(String tournamentCode, String teamCode, {List<int> add = const [], List<int> remove = const []}) => _send(
        () => http.post(Uri.parse('$_base/entries/squad'),
            headers: _authHeaders, body: jsonEncode({'tournament_code': tournamentCode, 'team_code': teamCode, 'add': add, 'remove': remove})),
        authed: true,
      );

  // ─── Live scoring ─────────────────────────────────────────────

  /// light: skip squads and events (for people watching).
  Future<Map<String, dynamic>> getMatch(int id, {bool light = false}) => _send(
        () => http.get(Uri.parse('$_base/matches/detail?id=$id${light ? '&light=1' : ''}'), headers: _authHeaders),
        authed: true,
      );

  Future<Map<String, dynamic>> setupMatch(Map<String, dynamic> body) => _send(
        () => http.post(Uri.parse('$_base/matches/setup'), headers: _authHeaders, body: jsonEncode(body)),
        authed: true,
      );

  /// Sends scoring events and the live score. Status 409 comes back as a normal response (LOCKED or CONFLICT).
  Future<Map<String, dynamic>> syncMatch(Map<String, dynamic> body) => _send(
        () => http.post(Uri.parse('$_base/matches/sync'), headers: _authHeaders, body: jsonEncode(body)).timeout(const Duration(seconds: 20)),
        authed: true,
      );

  /// action: GET (makes the PIN on first use), RESET or REMOVE (with userId). Organiser only.
  Future<Map<String, dynamic>> scoringPin(String code, {String action = 'GET', int? userId}) => _send(
        () => http.post(Uri.parse('$_base/scoring/pin'),
            headers: _authHeaders, body: jsonEncode({'code': code, 'action': action, if (userId != null) 'user_id': userId})),
        authed: true,
      );

  Future<Map<String, dynamic>> joinScoring(String code, String pin) => _send(
        () => http.post(Uri.parse('$_base/scoring/join'), headers: _authHeaders, body: jsonEncode({'code': code, 'pin': pin})),
        authed: true,
      );

  /// Organiser: sets, changes or (empty url) removes the tournament's YouTube live link.
  Future<Map<String, dynamic>> setTournamentStream(String code, String url) => _send(
        () => http.post(Uri.parse('$_base/tournaments/stream'), headers: _authHeaders, body: jsonEncode({'code': code, 'url': url})),
        authed: true,
      );

  /// Player stats and leaderboards per division.
  Future<Map<String, dynamic>> getTournamentStats(String tournamentCode) => _send(
        () => http.get(Uri.parse('$_base/tournaments/stats?code=${Uri.encodeQueryComponent(tournamentCode)}'), headers: _authHeaders),
        authed: true,
      );

  /// Career stats and rankings for one sport and kind (TOURNAMENT or QUICK), with filters; brief=1 for the Home card.
  /// Report content, block / unblock a player, list blocked players, accept the terms (App Store Guideline 1.2).
  Future<Map<String, dynamic>> moderation(String op, [Map<String, dynamic> body = const {}]) => _send(
        () => http.post(Uri.parse('$_base/moderation'), headers: _authHeaders, body: jsonEncode({'op': op, ...body})),
        authed: true,
      );

  Future<Map<String, dynamic>> getPlayerStats(Map<String, String> query) => _send(
        () => http.get(Uri.parse('$_base/players/stats').replace(queryParameters: query), headers: _authHeaders),
        authed: true,
      );

  // ─── Fixtures ─────────────────────────────────────────────────

  Future<Map<String, dynamic>> getFixtures(String tournamentCode) => _send(
        () => http.get(Uri.parse('$_base/fixtures?code=${Uri.encodeQueryComponent(tournamentCode)}'), headers: _authHeaders),
        authed: true,
      );

  /// Makes (or makes again) the whole schedule. Organiser only.
  Future<Map<String, dynamic>> generateFixtures(Map<String, dynamic> body) => _send(
        () => http.post(Uri.parse('$_base/fixtures/generate'), headers: _authHeaders, body: jsonEncode(body)),
        authed: true,
      );

  /// action: UPDATE (one match's time, pitch or teams) or PUBLISH. Organiser only.
  Future<Map<String, dynamic>> fixtureAction(Map<String, dynamic> body) => _send(
        () => http.post(Uri.parse('$_base/fixtures/action'), headers: _authHeaders, body: jsonEncode(body)),
        authed: true,
      );

  /// action: APPROVE or REJECT (organiser, REJECT needs a reason) or WITHDRAW (team).
  Future<Map<String, dynamic>> updateEntry(int entryId, String action, {String? reason}) => _send(
        () => http.post(Uri.parse('$_base/entries/update'),
            headers: _authHeaders, body: jsonEncode({'entry_id': entryId, 'action': action, if (reason != null) 'reason': reason})),
        authed: true,
      );

  // ─── Quick match ──────────────────────────────────────────────

  /// {sport, home_name, away_name, rules, ground?, scheduled_at?, my_side?} → {code, link}.
  Future<Map<String, dynamic>> createQuickMatch(Map<String, dynamic> body) => _send(
        () => http.post(Uri.parse('$_base/quick/create'), headers: _authHeaders, body: jsonEncode(body)),
        authed: true,
      );

  Future<Map<String, dynamic>> getQuickMatch(String code) => _send(
        () => http.get(Uri.parse('$_base/quick?code=${Uri.encodeQueryComponent(code)}'), headers: _authHeaders),
        authed: true,
      );

  /// action: JOIN ("I'm in"), LEAVE; creator: SET_CAPTAIN / ASSIGN (side + userId), SHUFFLE, NEXT_MATCH (rules may change),
  /// END_SESSION or CANCEL.
  Future<Map<String, dynamic>> quickMatchAction(String code, String action, {String? side, int? userId, Map<String, dynamic>? rules}) => _send(
        () => http.post(Uri.parse('$_base/quick/action'),
            headers: _authHeaders,
            body: jsonEncode({'code': code, 'action': action, if (side != null) 'side': side, if (userId != null) 'user_id': userId, if (rules != null) 'rules': rules})),
        authed: true,
      );

  Future<Map<String, dynamic>> getMyQuickMatches() => _send(
        () => http.get(Uri.parse('$_base/quick/mine'), headers: _authHeaders),
        authed: true,
      );

  // ─── Identity verification ────────────────────────────────────

  Future<Map<String, dynamic>> getVerificationStatus() => _send(
        () => http.get(Uri.parse('$_base/verification/status'), headers: _authHeaders),
        authed: true,
      );

  Future<Map<String, dynamic>> submitVerification({
    required String idType,
    required String idLast4,
    required String nameOnId,
    required String frontPath,
    String? backPath,
    required String selfiePath,
  }) {
    final jpeg = MediaType('image', 'jpeg');
    return _multipart('verification/submit', fields: {
      'id_type': idType,
      'id_last4': idLast4,
      'name_on_id': nameOnId,
    }, files: {
      'id_front': (frontPath, jpeg),
      if (backPath != null) 'id_back': (backPath, jpeg),
      'selfie': (selfiePath, jpeg),
    });
  }

  Future<Map<String, dynamic>> _multipart(
    String path, {
    Map<String, String> fields = const {},
    required Map<String, (String, MediaType)> files,
  }) async {
    final req = http.MultipartRequest('POST', Uri.parse('$_base/$path'))
      ..headers['Authorization'] = 'Bearer ${token ?? ''}'
      ..fields.addAll(fields);
    for (final e in files.entries) {
      req.files.add(await http.MultipartFile.fromPath(e.key, e.value.$1, contentType: e.value.$2));
    }
    try {
      final streamed = await req.send().timeout(const Duration(seconds: 90));
      final body = await streamed.stream.bytesToString();
      return _decode(streamed.statusCode, body, authed: true);
    } on SocketException {
      throw const ApiException('No internet connection. Check your network and try again.');
    } on TimeoutException {
      throw const ApiException('Upload is taking too long. Please try again.');
    } on http.ClientException {
      throw const ApiException('No internet connection. Check your network and try again.');
    }
  }
}
