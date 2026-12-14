// presence.ino: Phone nearby. The board listens for Bluetooth adverts from
// phones paired with it and measures how strong they are, so the server
// can turn the screen on only when a phone is near.
//
// Phones hide behind a random Bluetooth address that changes every few
// minutes (a "resolvable private address"). Pairing once gives the board
// the phone's identity key (IRK), which recognises those addresses: the
// address's top three bytes, encrypted with the key, give its bottom three.
// Pairing: the server asks for it (phone_pair: seconds); the board then
// advertises as a keyboard (the kind of device iPhones list in Bluetooth
// settings) until a phone pairs, then stops, so the phone never stays
// connected. The keys stay in the Bluetooth stack's own store on the board
// (NVS), never leave it, and are wiped by phone_forget or a factory reset.
// Bluetooth takes about 100 KB of memory, so it only starts on a board with
// a phone paired (something in the stack's bond store) or when pairing.
// Near: any advert at or above the threshold (the strongest readings, not
// an average: a body or pocket only ever weakens the signal).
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
volatile bool prRestart = false;
bool prPaused = false;                      // stopped for a secure request or an update
unsigned long prPausedAt = 0;            // a scan round ended: start the next
unsigned long prPairUntil = 0;              // pairing window, millis() (0: not pairing)
volatile int prPairResult = 0;              // 1 paired, -1 failed (from the stack's task)
volatile int prPairHandle = -1;
unsigned long prPairedAt = 0;               // when a phone paired: drop the connection soon after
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

// The paired phones' keys, from the Bluetooth stack's bond store.
void prLoadBonds() {
  prCount = 0;
  ble_store_iterate(BLE_STORE_OBJ_TYPE_PEER_SEC, [](int type, union ble_store_value *v, void *) -> int {
    if (prCount >= PR_MAX || !v->sec.irk_present) return 0;
    uint8_t rev[16];
    for (int k = 0; k < 16; k++) rev[k] = v->sec.irk[15 - k];
    tc_aes128_set_encrypt_key(&prAes[prCount][0], v->sec.irk);
    tc_aes128_set_encrypt_key(&prAes[prCount][1], rev);
    memcpy(prId[prCount], v->sec.peer_addr.val, 6);
    prSeenAt[prCount] = 0;
    prRssi[prCount] = 0;
    prCount++;
    return 0;
  }, nullptr);
  Serial.printf("Phones: %d paired\n", prCount);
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

// One advert heard: is it a paired phone (its identity address, or a
// private address its key resolves)? Runs on the Bluetooth task.
void prHeard(const uint8_t *v, int rssi) {
  bool rpa = (v[5] & 0xC0) == 0x40;
  for (int i = 0; i < prCount; i++) {
    if (memcmp(v, prId[i], 6) != 0 && !(rpa && prMatch(i, v))) continue;
    uint32_t now = millis();
    prSeenAt[i] = now ? now : 1;
    prRssi[i] = prRssi[i] == 0 ? rssi : (prRssi[i] * 3 + rssi) / 4;
    if (rssi >= prThreshold) prNearAt = prSeenAt[i];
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

// Bluetooth on: the stack, a keyboard service to pair with (not advertised
// until asked), and scanning. Called once Wi-Fi is up.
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
    prPairHandle = conn.getHandle();
    prPairResult = ok ? 1 : -1;
  });
  prServer = BLE.createServer();
  prServer.advertiseOnDisconnect(false);
  static const uint8_t reportMap[] = {
    USAGE_PAGE(1), 0x01, USAGE(1), 0x06, COLLECTION(1), 0x01, REPORT_ID(1), 0x01,
    USAGE_PAGE(1), 0x07, USAGE_MINIMUM(1), 0xE0, USAGE_MAXIMUM(1), 0xE7, LOGICAL_MINIMUM(1), 0x00,
    LOGICAL_MAXIMUM(1), 0x01, REPORT_SIZE(1), 0x01, REPORT_COUNT(1), 0x08, HIDINPUT(1), 0x02,
    REPORT_COUNT(1), 0x01, REPORT_SIZE(1), 0x08, HIDINPUT(1), 0x01,
    REPORT_COUNT(1), 0x06, REPORT_SIZE(1), 0x08, LOGICAL_MINIMUM(1), 0x00, LOGICAL_MAXIMUM(1), 0x65,
    USAGE_MINIMUM(1), 0x00, USAGE_MAXIMUM(1), 0x65, HIDINPUT(1), 0x00, END_COLLECTION(0)};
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

  static bool tested = false;
  if (!tested) {
    tested = true;
    Serial.printf("Bluetooth: address maths %s\n", prSelfTest() ? "ok" : "WRONG");
  }
  prLoadBonds();
  prStarted = true;
  prStartScan();
  if (prPairUntil) prServer.startAdvertising();  // back from a pause while pairing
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
  prServer.startAdvertising();
  Serial.println("Bluetooth: pairing");
}

void presenceForget() {
  if (prHasBonds()) presenceBegin();  // the keys are in the stack's store: it has to be on to delete them
  if (!prStarted) return;
  prStopScan();
  BLE.getSecurity().deleteAllBonds();
  prLoadBonds();
  prStartScan();
  Serial.println("Bluetooth: phones forgotten");
}

void prEndPairing() {
  prServer.stopAdvertising();
  for (auto &c : prServer.getConnections()) prServer.disconnect(c.getHandle());
  prPairUntil = 0;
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
  if (prPairResult == 1 && !prPairedAt) {
    prPairedAt = now;
    Serial.println("Bluetooth: a phone paired");
  }
  if (prPairedAt && now - prPairedAt > 2000) {  // let the phone finish, then let it go
    prPairedAt = 0;
    prPairResult = 0;
    prEndPairing();
    prStopScan();
    prLoadBonds();
    prStartScan();
    nextFetchAt = now;  // tell the server (and show the screen again)
  }
  if (prPairUntil && (long)(now - prPairUntil) >= 0) {
    Serial.println("Bluetooth: pairing timed out");
    prEndPairing();
    nextFetchAt = now;
  }
  bool near = prNearAt && now - prNearAt < PR_ARRIVE_MS;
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
