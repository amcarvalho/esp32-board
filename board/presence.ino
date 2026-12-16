// presence.ino: Phone nearby. The board listens for Bluetooth adverts from
// phones paired with it and measures how strong they are, so the server
// can turn the screen on only when a phone is near.
//
// Phones hide behind a random Bluetooth address that changes every few
// minutes (a "resolvable private address"). Pairing once gives the board
// the phone's identity key (IRK), which recognises those addresses: the
// address's top three bytes, encrypted with the key, give its bottom three.
// Pairing: the server asks for it (phone_pair: seconds); the board then
// advertises as an input device (the kind iPhones list in Bluetooth
// settings) until a phone pairs. The keys stay in the Bluetooth stack's own
// store on the board (NVS), never leave it, and are wiped by phone_forget
// or a factory reset.
// Adverts aren't enough: a locked Android sends none. So the board keeps
// calling (advertising) while a paired phone isn't connected; the phone
// connects by itself, even locked, and its signal is read from the
// connection (prFollow).
// Bluetooth takes about 100 KB of memory, so it only starts on a board with
// a phone paired (something in the stack's bond store) or when pairing.
// Near: any reading at or above the threshold (the strongest, not an
// average: a body or pocket only ever weakens the signal).
// Part of the board sketch; shared state is declared in board.ino.

// =====================================================================
//                            PHONE NEARBY
// =====================================================================
const int PR_MAX = 3;                       // the stack keeps 3 bonds
const unsigned long PR_ARRIVE_MS = 20000;   // seen strongly within this: near
int prCount = 0;                            // paired phones with a key
uint8_t prId[PR_MAX][6];                    // identity addresses, LSB first
struct tc_aes_key_sched_struct prAes[PR_MAX][2];  // each key, as stored and reversed
volatile uint32_t prSeenAt[PR_MAX];         // millis() of the last advert (0: not yet)
volatile int prRssi[PR_MAX];                // smoothed signal, dBm (0: none yet)
volatile uint32_t prNearAt = 0;             // millis() of the last strong one (any phone)
volatile int prThreshold = -82;             // dBm: at least this strong is near (from the server)
bool prStarted = false, prWasNear = false;
volatile bool prRestart = false;            // the stack stopped the scan: start it again
bool prPaused = false;                      // stopped for a secure request or an update
unsigned long prPausedAt = 0;
uint8_t prTag[PR_MAX][4];                   // start of each bond's key: tells a fresh pairing
unsigned long prConnAt[PR_MAX];             // when each phone connected (0: not connected)
bool prSlowed[PR_MAX];                      // its connection was made battery-friendly
unsigned long prStrangerAt = 0;             // since when someone unpaired is connected
unsigned long prPairUntil = 0;              // pairing window, millis() (0: not pairing)
volatile int prPairResult = 0;              // 1 paired, -1 failed (from the stack's task)
unsigned long prPairedAt = 0;               // when a phone paired: read its key soon after
BLEServer prServer;

// RFC: Bluetooth Core spec Vol 3 Part H 2.2.2, ah(k, r) = e(k, r') mod 2^24.
// Matches either key byte order (the store's order isn't documented).
bool prMatch(int i, const uint8_t *a) {
  uint8_t in[16] = {0}, out[16];
  in[13] = a[5];
  in[14] = a[4];
  in[15] = a[3];
  for (int o = 0; o < 2; o++) {
    if (!tc_aes_encrypt(out, in, &prAes[i][o])) continue;
    if (out[13] == a[2] && out[14] == a[1] && out[15] == a[0]) return true;
  }
  return false;
}

// The paired phones' keys, from the Bluetooth stack's bond store, keeping
// what was heard of phones already known. True if a bond is new or was
// made afresh.
bool prLoadBonds() {
  int had = prCount;
  uint8_t id[PR_MAX][6], tag[PR_MAX][4];
  uint32_t seen[PR_MAX];
  int rssi[PR_MAX];
  unsigned long conn[PR_MAX];
  bool slowed[PR_MAX];
  memcpy(id, prId, sizeof(id));
  memcpy(tag, prTag, sizeof(tag));
  for (int i = 0; i < PR_MAX; i++) {
    seen[i] = prSeenAt[i];
    rssi[i] = prRssi[i];
    conn[i] = prConnAt[i];
    slowed[i] = prSlowed[i];
  }
  prCount = 0;
  ble_store_iterate(BLE_STORE_OBJ_TYPE_PEER_SEC, [](int type, union ble_store_value *v, void *) -> int {
    if (prCount >= PR_MAX || !v->sec.irk_present) return 0;
    uint8_t rev[16];
    for (int k = 0; k < 16; k++) rev[k] = v->sec.irk[15 - k];
    tc_aes128_set_encrypt_key(&prAes[prCount][0], v->sec.irk);
    tc_aes128_set_encrypt_key(&prAes[prCount][1], rev);
    memcpy(prId[prCount], v->sec.peer_addr.val, 6);
    memcpy(prTag[prCount], v->sec.ltk, 4);
    prCount++;
    return 0;
  }, nullptr);
  bool fresh = false;
  for (int i = 0; i < prCount; i++) {
    int old = -1;
    for (int k = 0; k < had; k++) if (memcmp(id[k], prId[i], 6) == 0) old = k;
    if (old < 0 || memcmp(tag[old], prTag[i], 4) != 0) fresh = true;
    prSeenAt[i] = old < 0 ? 0 : seen[old];
    prRssi[i] = old < 0 ? 0 : rssi[old];
    prConnAt[i] = old < 0 ? 0 : conn[old];
    prSlowed[i] = old < 0 ? false : slowed[old];
  }
  if (fresh || had != prCount) Serial.printf("Phones: %d paired\n", prCount);
  return fresh;
}

// Anything in the Bluetooth stack's bond store (NVS namespace "nimble_bond")?
// Checked without turning Bluetooth on.
bool prHasBonds() {
  nvs_iterator_t it = nullptr;
  bool any = nvs_entry_find("nvs", "nimble_bond", NVS_TYPE_ANY, &it) == ESP_OK && it;
  if (it) nvs_release_iterator(it);
  return any;
}

// At start-up: Bluetooth on only if a phone was paired.
void presenceStart() {
  if (prHasBonds()) presenceBegin();
}

// The spec's sample: IRK ec0234a357c8ad05341010a60a397d9b, prand 708194 ->
// hash 0dfbaa. Checks the address maths once at start-up.
bool prSelfTest() {
  const uint8_t irk[16] = {0xec, 0x02, 0x34, 0xa3, 0x57, 0xc8, 0xad, 0x05, 0x34, 0x10, 0x10, 0xa6, 0x0a, 0x39, 0x7d, 0x9b};
  const uint8_t addr[6] = {0xaa, 0xfb, 0x0d, 0x94, 0x81, 0x70};  // LSB first: hash, then prand
  int keep = prCount;
  prCount = PR_MAX - 1;  // use the spare slot
  tc_aes128_set_encrypt_key(&prAes[prCount][0], irk);
  tc_aes128_set_encrypt_key(&prAes[prCount][1], irk);
  bool ok = prMatch(prCount, addr);
  prCount = keep;
  return ok;
}

// Phone i was heard (an advert, or over its connection) at this strength.
void prSeen(int i, int rssi) {
  uint32_t now = millis();
  prSeenAt[i] = now ? now : 1;
  prRssi[i] = prRssi[i] == 0 ? rssi : (prRssi[i] * 3 + rssi) / 4;
  if (rssi >= prThreshold) prNearAt = prSeenAt[i];
}

// One advert heard: is it a paired phone (its identity address, or a
// private address its key resolves)? Runs on the Bluetooth task.
void prHeard(const uint8_t *v, int rssi) {
  bool rpa = (v[5] & 0xC0) == 0x40;
  for (int i = 0; i < prCount; i++) {
    if (memcmp(v, prId[i], 6) != 0 && !(rpa && prMatch(i, v))) continue;
    prSeen(i, rssi);
    break;
  }
}

// Listen straight through NimBLE rather than the library's scan, which
// keeps every device it hears in a list: that scattered the memory until
// a secure (HTTPS) request couldn't find a 20 KB block. This keeps nothing.
void prStartScan() {
  struct ble_gap_disc_params p = {};
  p.itvl = 320;             // 200 ms (0.625 ms units)
  p.window = 96;            // 60 ms: 30%, leaving the radio to Wi-Fi most of the time
  p.passive = 1;
  p.filter_duplicates = 0;  // every advert: the signal is followed
  int rc = ble_gap_disc(BLE_OWN_ADDR_PUBLIC, BLE_HS_FOREVER, &p, [](struct ble_gap_event *e, void *) -> int {
    if (e->type == BLE_GAP_EVENT_DISC) prHeard(e->disc.addr.val, e->disc.rssi);
#if MYNEWT_VAL(BLE_EXT_ADV)
    else if (e->type == BLE_GAP_EVENT_EXT_DISC) prHeard(e->ext_disc.addr.val, e->ext_disc.rssi);  // this core's reports
#endif
    else if (e->type == BLE_GAP_EVENT_DISC_COMPLETE) prRestart = true;  // stopped by the stack: again, from loop()
    return 0;
  }, nullptr);
  if (rc != 0 && rc != BLE_HS_EALREADY) Serial.printf("Bluetooth: can't listen (%d)\n", rc);
}

void prStopScan() {
  if (ble_gap_disc_active()) ble_gap_disc_cancel();
}

// New phones can pair only in the pairing window. Paired ones reconnect
// with the key they already have.
void prAllowPairing(bool on) { ble_hs_cfg.sm_bonding = on ? 1 : 0; }

// Bluetooth on: the stack, an input-device service (phones list those, and
// reconnect to them by themselves), and scanning. Called once Wi-Fi is up.
void presenceBegin() {
  if (prStarted) return;
  String name = "Desk board " + boardId.substring(4);
  BTStatus st = BLE.begin(name);
  if (!st) {
    Serial.printf("Bluetooth: couldn't start (%s)\n", st.toString());
    return;
  }
  BLESecurity sec = BLE.getSecurity();
  sec.setIOCapability(BLEIOCapability::NoInputNoOutput);  // "Just works": nothing to type
  sec.setAuthenticationMode(true, false, true);            // bond, no MITM, secure connections
  sec.setInitiatorKeys(BLESecurity::KeyDist::EncKey | BLESecurity::KeyDist::IdKey);
  sec.setResponderKeys(BLESecurity::KeyDist::EncKey | BLESecurity::KeyDist::IdKey);
  sec.onAuthenticationComplete([](const BLEConnInfo &conn, bool ok) {
    prPairResult = ok ? 1 : -1;
  });
  prServer = BLE.createServer();
  prServer.advertiseOnDisconnect(false);
  // A remote with one volume key (never pressed), not a keyboard: a phone
  // hides its on-screen keyboard while a real one is connected.
  static const uint8_t reportMap[] = {
    0x05, 0x0C, 0x09, 0x01, 0xA1, 0x01, 0x85, 0x01,   // consumer control, report 1
    0x15, 0x00, 0x25, 0x01, 0x75, 0x01, 0x95, 0x01, 0x09, 0xE9, 0x81, 0x02,  // volume up: 1 bit
    0x95, 0x07, 0x81, 0x03, 0xC0};                    // padding
  BLEHIDDevice hid(prServer);
  hid.manufacturer("esp32-board");
  hid.hidInfo(0x00, 0x01);
  hid.reportMap(reportMap, sizeof(reportMap));
  hid.inputReport(1);
  prServer.start();
  BLEAdvertising adv = BLE.getAdvertising();
  adv.setAppearance(BLE_APPEARANCE_HID_KEYBOARD);
  adv.addServiceUUID(BLEUUID((uint16_t)0x1812));
  adv.setScanResponse(true);
  adv.setInterval(150, 250);  // ms

  static bool tested = false;
  if (!tested) {
    tested = true;
    Serial.printf("Bluetooth: address maths %s\n", prSelfTest() ? "ok" : "WRONG");
  }
  prLoadBonds();
  for (int i = 0; i < PR_MAX; i++) prConnAt[i] = 0;
  prAllowPairing(prPairUntil != 0);
  prStarted = true;
  prStartScan();  // prFollow() starts calling the phones
  if (!prPaused) Serial.printf("Bluetooth: on as \"%s\", heap free %u\n", name.c_str(), ESP.getFreeHeap());
  prPaused = false;
}

// Bluetooth off for a while: a secure (HTTPS) request or an update needs
// more memory than is left with it on (HTTPS failed with it on). It comes
// back from presenceLoop a second after the last request, keeping what it
// had heard and the pairing window.
void presencePause() {
  prPausedAt = millis();
  if (!prStarted) return;
  prStopScan();
  BLE.end(false);
  prStarted = false;
  prPaused = true;
}

// Pair a phone: advertise for this long, or until one pairs.
void presencePair(int seconds) {
  presenceBegin();
  if (!prStarted) return;
  prPairResult = 0;
  prPairedAt = 0;
  prPairUntil = millis() + (unsigned long)seconds * 1000UL;
  prAllowPairing(true);
  prServer.startAdvertising();
  Serial.println("Bluetooth: pairing");
}

void presenceForget() {
  if (prHasBonds()) presenceBegin();  // the keys are in the stack's store: it has to be on to delete them
  if (!prStarted) return;
  prStopScan();
  for (auto &c : prServer.getConnections()) prServer.disconnect(c.getHandle());
  BLE.getSecurity().deleteAllBonds();
  prLoadBonds();
  prStartScan();
  Serial.println("Bluetooth: phones forgotten");
}

void prEndPairing() {
  prPairUntil = 0;
  prPairedAt = 0;
  prAllowPairing(false);
}

// Every 2 s: follow each paired phone over its connection. A locked Android
// sends no adverts, but it answers a paired input device that calls
// (advertises) and then stays connected, so its signal can be read. Anyone
// not paired is dropped after 10 s, unless pairing.
void prFollow(unsigned long now) {
  static unsigned long at = 0;
  if (now - at < 2000) return;
  at = now;
  bool here[PR_MAX] = {false}, stranger = false;
  int connected = 0;
  for (auto &c : prServer.getConnections()) {
    uint16_t h = c.getHandle();
    struct ble_gap_conn_desc d;
    if (ble_gap_conn_find(h, &d) != 0) continue;
    int i = 0;
    while (i < prCount && memcmp(d.peer_id_addr.val, prId[i], 6) != 0) i++;
    if (i == prCount || !d.sec_state.encrypted) {
      stranger = true;
      if (!prPairUntil && prStrangerAt && now - prStrangerAt > 10000) prServer.disconnect(h);
      continue;
    }
    here[i] = true;
    connected++;
    if (!prConnAt[i]) {
      prConnAt[i] = now;
      prSlowed[i] = false;
      Serial.printf("Bluetooth: phone %d connected\n", i + 1);
    }
    int8_t rssi = 0;
    if (ble_gap_conn_rssi(h, &rssi) == 0 && rssi < 0) prSeen(i, rssi);
    if (!prSlowed[i] && now - prConnAt[i] > 15000) {  // set up by now: talk twice a second, for its battery
      prSlowed[i] = true;
      struct ble_gap_upd_params p = {};
      p.itvl_min = 320;              // 400 ms (1.25 ms units)
      p.itvl_max = 400;              // 500 ms
      p.supervision_timeout = 600;   // 6 s (10 ms units)
      ble_gap_update_params(h, &p);
    }
  }
  for (int i = 0; i < prCount; i++) {
    if (prConnAt[i] && !here[i]) {
      prConnAt[i] = 0;
      Serial.printf("Bluetooth: phone %d gone\n", i + 1);
    }
  }
  prStrangerAt = !stranger ? 0 : prStrangerAt ? prStrangerAt : now;
  // Call while a paired phone isn't connected, or to pair one.
  bool call = prPairUntil || connected < prCount;
  bool calling = BLE.getAdvertising().isAdvertising();
  if (call && !calling) prServer.startAdvertising();
  if (!call && calling) prServer.stopAdvertising();
}

// Every loop: the pairing window and its result, and an early check-in
// when a phone arrives (so the screen comes on in seconds, not 15).
void presenceLoop(unsigned long now) {
  if (prPaused && now - prPausedAt > 1000) presenceBegin();
  if (!prStarted) return;
  if (prRestart) {
    prRestart = false;
    prStartScan();
  }
  if (prPairResult) {
    if (prPairResult == 1 && prPairUntil) prPairedAt = now;
    prPairResult = 0;
  }
  if (prPairedAt && now - prPairedAt > 2000) {  // its key is stored by now
    prPairedAt = 0;
    prStopScan();
    bool fresh = prLoadBonds();
    prStartScan();
    if (fresh) {  // not just a paired phone reconnecting
      Serial.println("Bluetooth: a phone paired");
      prEndPairing();
      nextFetchAt = now;  // tell the server (and show the screen again)
    }
  }
  if (prPairUntil && (long)(now - prPairUntil) >= 0) {
    Serial.println("Bluetooth: pairing timed out");
    prEndPairing();
    nextFetchAt = now;
  }
  prFollow(now);
  // millis(), not `now`: a reading can be newer than `now`, and the
  // difference would wrap round to "long ago".
  bool near = prNearAt && millis() - prNearAt < PR_ARRIVE_MS;
  if (near && !prWasNear) nextFetchAt = now;  // arrived: check in now
  prWasNear = near;
}

bool presencePairing() { return prPairUntil != 0; }

void presenceThreshold(int dbm) { prThreshold = constrain(dbm, -100, -30); }

// For the check-in: "&phones=2&near=12&seen=12:-61,340:-80" (seconds since
// a phone was last seen strongly, -1 never; each phone's last advert and
// signal), or "" before Bluetooth is on.
String presenceQuery() {
  if (!prStarted && !prPaused) return "";
  unsigned long now = millis();
  String q = "phones=" + String(prCount) + "&near=" + String(prNearAt ? (long)((now - prNearAt) / 1000) : -1L) + "&seen=";
  for (int i = 0; i < prCount; i++) {
    if (i) q += ",";
    q += prSeenAt[i] ? String((now - prSeenAt[i]) / 1000) + ":" + String(prRssi[i]) : String("-1:0");
  }
  return q;
}

// While pairing: what to do on the phone.
void showPairingPhone() {
  String name = "Desk board " + boardId.substring(4);
  String key = "pairing|" + name + String(darkTheme);
  if (key == screenKey) return;
  screenKey = key;
  currentMode = MODE_NONE;  // the display draws afresh afterwards
  gfx->fillScreen(BLACK);
  gfx->setTextSize(1);
  const uint8_t *f = FONT_NOTE_M;
  gfx->setFont(f);
  drawTextCentredY(gfx, f, "Pair a phone", 12, 10, 20, ORANGE);
  const char *lines[] = {"1. On the phone, open Settings > Bluetooth", "    (Android: Pair new device)",
                         "2. Pick this board:", "", "3. Accept. That's all: no app needed."};
  gfx->setFont(FONT_PILL);
  for (int i = 0; i < 5; i++) {
    if (i == 3) drawTextCentredY(gfx, FONT_NOTE_M, name, 30, 44 + i * 20, 18, CYAN);
    else drawTextCentredY(gfx, FONT_PILL, lines[i], 12, 44 + i * 20, 16, WHITE);
  }
  showScreen();
}
