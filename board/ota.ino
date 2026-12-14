// ota.ino: Firmware updates over Wi-Fi.
// Part of the board sketch; shared state is declared in board.ino.
//
// The server offers an update in the display reply ("update": {version,
// url, size}) as soon as a new build is uploaded. The board downloads it into the
// spare app slot, checks its signature against ota_key.h while writing
// (Update rejects anything not signed with the release key) and restarts.
//
// The new firmware is on probation: it must check in with the server
// within OTA_CONFIRM_MS, or it marks itself bad and the bootloader goes
// back to the previous one (a crash or reset before that does the same).
// The board then remembers the version that failed and tells the server
// (X-Firmware-Failed), which stops offering it.

// Tell the core not to mark a new update as good straight away: we do it
// after the first successful check-in (otaCheckedIn).
extern "C" bool verifyRollbackLater() { return true; }

void otaGiveUp(void *) {
  Serial.println("Update didn't check in: going back to the previous firmware");
  esp_ota_mark_app_invalid_rollback_and_reboot();
}

// At start-up, before anything that might hang (Wi-Fi).
void otaStart() {
  Preferences prefs;
  prefs.begin("ota", false);
  String trying = prefs.getString("trying", "");
  otaFailed = prefs.getString("failed", "");
  if (trying.length() && trying != FW_VERSION) {
    // We restarted into something else than the update we installed:
    // the bootloader went back to this firmware.
    Serial.printf("Update %s didn't start; staying on %s\n", trying.c_str(), FW_VERSION);
    otaFailed = trying;
    prefs.putString("failed", otaFailed);
    prefs.remove("trying");
  }
  prefs.end();

  esp_ota_img_states_t state;
  const esp_partition_t *running = esp_ota_get_running_partition();
  otaPending = esp_ota_get_state_partition(running, &state) == ESP_OK &&
               state == ESP_OTA_IMG_PENDING_VERIFY;
  Serial.printf("Firmware %s%s\n", FW_VERSION, otaPending ? " (new update, on probation)" : "");
  if (otaPending) {
    esp_timer_create_args_t args = {};
    args.callback = otaGiveUp;
    args.name = "ota-confirm";
    esp_timer_create(&args, &otaTimer);
    esp_timer_start_once(otaTimer, OTA_CONFIRM_MS * 1000ULL);
  }
}

// The server answered a check-in: a new update has proved itself.
void otaCheckedIn() {
  if (!otaPending) return;
  otaPending = false;
  if (otaTimer) esp_timer_stop(otaTimer);
  esp_ota_mark_app_valid_cancel_rollback();
  Preferences prefs;
  prefs.begin("ota", false);
  prefs.remove("trying");
  prefs.remove("failed");
  prefs.end();
  otaFailed = "";
  Serial.printf("Update %s checked in: keeping it\n", FW_VERSION);
}

void otaMarkFailed(const String &version) {
  otaFailed = version;
  Preferences prefs;
  prefs.begin("ota", false);
  prefs.putString("failed", version);
  prefs.end();
}

// Download, check and install an update, then restart into it. Returns
// only if it didn't work; the board carries on with this firmware.
void installUpdate(JsonObject update) {
  String version = update["version"] | "";
  String path = update["url"] | "";
  size_t size = update["size"] | 0;
  if (!version.length() || !path.startsWith("/") || size == 0) return;
  if (version == FW_VERSION || version == otaFailed || otaPending) return;
  if (version != otaTriedVersion) { otaTriedVersion = version; otaTries = 0; }
  if (++otaTries > OTA_MAX_TRIES) return;

  Serial.printf("Updating %s -> %s (%u bytes, try %d)\n", FW_VERSION, version.c_str(), (unsigned)size, otaTries);
  if (screenOn) {
    showMessage("Updating to " + version + "...", ORANGE);
    showScreen();
  }
  setLED("blue");

  presencePause();  // the memory Bluetooth holds, for the download (back after)
  static UpdaterECDSAVerifier verifier(OTA_PUBLIC_KEY, OTA_PUBLIC_KEY_LEN, HASH_SHA256);
  HTTPClient http;
  http.setTimeout(15000);
  beginRequest(http, serverRoot + path);
  int code = http.GET();
  int length = http.getSize();
  bool ok = false;
  bool badSignature = false;
  if (code == HTTP_CODE_OK && length == (int)size && Update.installSignature(&verifier) && Update.begin(size)) {
    size_t written = Update.writeStream(*http.getStreamPtr());
    ok = written == size && Update.end();
    if (!ok) {
      badSignature = Update.getError() == UPDATE_ERROR_SIGN;
      Serial.printf("Update failed: %s\n", Update.errorString());
      Update.abort();
    }
  } else {
    Serial.printf("Update download failed: HTTP %d, %d bytes\n", code, length);
  }
  http.end();

  if (ok) {
    Preferences prefs;
    prefs.begin("ota", false);
    prefs.putString("trying", version);
    prefs.end();
    Serial.println("Update installed, restarting");
    if (screenOn) {
      showMessage("Updated, restarting...", ORANGE);
      showScreen();
    }
    delay(500);
    ESP.restart();
  }

  if (badSignature || otaTries >= OTA_MAX_TRIES) otaMarkFailed(version);
  haveData = false;          // redraw the display on the next check-in
  currentMode = MODE_NONE;
  setLED("off");
}
