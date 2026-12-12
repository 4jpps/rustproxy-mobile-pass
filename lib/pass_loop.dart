// The check-in schedule while the switch is on: check in now, again well before the pass RustProxy
// granted runs out, and as soon as the phone's network changes, so RustProxy only ever lets in the
// phone's current IP. Frequent check-ins also catch a public IP that changes underneath the phone
// (carrier NAT, a router's new WAN address) without any local network change.

import 'dart:io';

import 'pass_client.dart';

/// How often the loop looks for a network change and whether a check-in is due.
const tick = Duration(seconds: 10);
/// Check-ins happen three times per pass (RustProxy says how long each pass lasts), but never more
/// often than every 20 s and never less often than every 4 minutes.
const minCheckEvery = Duration(seconds: 20);
const maxCheckEvery = Duration(minutes: 4);
/// How long to back off after RustProxy says "too many attempts" (429) without a Retry-After. Matches the
/// proxy's 15-minute lockout, so retrying sooner would only keep the lockout alive.
const lockoutBackoff = Duration(minutes: 15);

/// The check-in interval for a pass that lasts [expiresIn] seconds.
Duration checkEveryFor(int expiresIn) {
  if (expiresIn <= 0) return maxCheckEvery;
  final third = Duration(seconds: expiresIn ~/ 3);
  if (third < minCheckEvery) return minCheckEvery;
  if (third > maxCheckEvery) return maxCheckEvery;
  return third;
}

/// The outcome of one check-in, passed to the UI (and, on Android, from the background service to the app).
class PassStatus {
  final bool ok;
  final String? ip;
  final String? error;
  final DateTime at;

  /// [ip] is the address RustProxy saw; [error] is a user-facing message when [ok] is false.
  const PassStatus({required this.ok, this.ip, this.error, required this.at});

  /// Plain-map form, because the background service can only send simple data to the app.
  Map<String, Object?> toMap() => {'ok': ok, 'ip': ip, 'error': error, 'at': at.millisecondsSinceEpoch};

  static PassStatus fromMap(Map m) => PassStatus(
        ok: m['ok'] == true,
        ip: m['ip'] as String?,
        error: m['error'] as String?,
        at: DateTime.fromMillisecondsSinceEpoch(m['at'] as int),
      );
}

/// Drives the check-ins: call [start] once, then [poll] every [tick]. Reports every result via [onStatus].
class PassLoop {
  final void Function(PassStatus) onStatus;
  PassConfig? _cfg;
  // When the last successful check-in happened; null forces a check-in on the next poll.
  DateTime? _lastOk;
  Duration _checkEvery = maxCheckEvery;
  /// Seconds the last granted pass lasts, for "ends within" messages.
  int lastExpiresIn = 0;
  // Snapshot of the phone's addresses from the previous poll, to notice network changes.
  String? _network;
  // Set after a check-in that retrying cannot fix (wrong password): no automatic check-ins until the
  // loop is started again (switch off and on, or new settings).
  bool _halted = false;
  // After a 429, no check-in before this time (unless the network changes, which also changes the IP).
  DateTime? _backoffUntil;

  PassLoop(this.onStatus);

  /// Loads the saved login, records the current network, and checks in immediately.
  Future<void> start() async {
    _halted = false;
    _backoffUntil = null;
    _cfg = await PassConfig.load();
    _network = await networkFingerprint();
    await _checkIn();
  }

  /// Called every [tick].
  Future<void> poll() async {
    final net = await networkFingerprint();
    final changed = net != _network;
    _network = net;
    if (_halted) return;
    final backoff = _backoffUntil;
    if (backoff != null) {
      if (!changed && DateTime.now().isBefore(backoff)) return;
      _backoffUntil = null;
    }
    final due = _lastOk == null || DateTime.now().difference(_lastOk!) >= _checkEvery;
    if (changed || due) await _checkIn();
  }

  /// Sends one check-in and updates the schedule from the result. Reports "Not set up." if no login is saved.
  Future<void> _checkIn() async {
    final cfg = _cfg ?? await PassConfig.load();
    _cfg = cfg;
    if (cfg == null) {
      onStatus(PassStatus(ok: false, error: 'Not set up.', at: DateTime.now()));
      return;
    }
    final r = await checkIn(cfg);
    if (r.ok) {
      _lastOk = DateTime.now();
      _checkEvery = checkEveryFor(r.expiresIn);
      lastExpiresIn = r.expiresIn;
      _backoffUntil = null;
    } else if (!r.retry) {
      // Retrying can't help (wrong password, passes turned off): stop hitting the server, which would
      // only keep the proxy's lockout going.
      _halted = true;
      onStatus(PassStatus(
        ok: false,
        error: '${r.error ?? 'Check-in failed.'} Not retrying: open Settings to fix it, or switch off and on to try again.',
        at: DateTime.now(),
      ));
      return;
    } else if (r.retryAfter != null || r.error?.startsWith('Too many') == true) {
      // Rate limited: wait out the lockout instead of retrying every tick.
      final wait = r.retryAfter ?? lockoutBackoff;
      _backoffUntil = DateTime.now().add(wait);
      _lastOk = null;
      onStatus(PassStatus(ok: false, error: '${r.error ?? 'Rate limited.'} Waiting ${wait.inMinutes < 1 ? '${wait.inSeconds} seconds' : '${wait.inMinutes} minutes'} before the next try.', at: DateTime.now()));
      return;
    } else {
      // A failed check-in (no network, server busy) is retried at the next tick, not after a full
      // interval, so the pass isn't left to run out.
      _lastOk = null;
    }
    onStatus(PassStatus(ok: r.ok, ip: r.ip, error: r.error, at: DateTime.now()));
  }
}

/// The phone's own addresses on every interface. Moving between Wi-Fi and cellular, or to another
/// Wi-Fi, changes this, which triggers an immediate check-in.
Future<String> networkFingerprint() async {
  try {
    final ifaces = await NetworkInterface.list(includeLoopback: false, includeLinkLocal: false);
    final addrs = [for (final i in ifaces) for (final a in i.addresses) '${i.name}=${a.address}']..sort();
    return addrs.join(',');
  } catch (_) {
    return '';
  }
}
