// wificode.ino: Wi-Fi code: a QR code that joins a phone to the Wi-Fi the
// board is on, made from the details saved on the board (provisioning.ino).
// They never go to the server, and screenshots leave the code out
// (uploadScreenshot() covers it in the buffer first). Never log the text.
// Part of the board sketch; shared state is declared in board.ino.

// =====================================================================
//                              WI-FI CODE
// =====================================================================
const int WQ_X = 5, WQ_Y = 4, WQ_SIZE = 148;  // the code's space

// In a Wi-Fi code, these characters need a backslash before them.
String wifiEscape(const String &s) {
  String out;
  for (unsigned int i = 0; i < s.length(); i++) {
    if (strchr("\\;,:\"", s[i])) out += '\\';
    out += s[i];
  }
  return out;
}

void drawWifiCode() {
  String text = wifiPass.length() ? "WIFI:T:WPA;S:" + wifiEscape(wifiSsid) + ";P:" + wifiEscape(wifiPass) + ";;"
                                  : "WIFI:T:nopass;S:" + wifiEscape(wifiSsid) + ";;";
  gfx->fillRect(WQ_X, WQ_Y, WQ_SIZE, WQ_SIZE, B_BG);
  if (!drawQr(text, WQ_X, WQ_Y, WQ_SIZE, true))
    drawTextCentredY(gfx, FONT_PILL, "Couldn't make it", WQ_X + 14, WQ_Y + 66, 16, B_TEXT);
}

// For a screenshot: a plain box where the code is.
void hideWifiCode() {
  gfx->fillRect(WQ_X, WQ_Y, WQ_SIZE, WQ_SIZE, WHITE);
  gfx->setTextSize(1);
  const char *lines[] = {"The code is hidden", "in screenshots"};
  for (int i = 0; i < 2; i++) {
    gfx->setFont(FONT_SMALL);
    drawTextCentredY(gfx, FONT_SMALL, lines[i], WQ_X + (WQ_SIZE - textWidth(gfx, lines[i])) / 2,
                     WQ_Y + 60 + i * 14, 14, BLACK);
  }
}

void showWifiCode(JsonObject doc) {
  String key = jsonKey(doc, {"mode", "theme"});
  if (key == screenKey) return;
  screenKey = key;
  gfx->fillRect(0, 0, SCREEN_WIDTH, BOTTOM_ROW_Y, B_BG);
  gfx->setTextSize(1);
  drawWifiCode();

  const int x = WQ_X + WQ_SIZE + 12, w = SCREEN_WIDTH - x - 8;
  drawTextCentredY(gfx, FONT_NOTE_L, "Join our", x, 14, 22, B_TEXT);
  drawTextCentredY(gfx, FONT_NOTE_L, "Wi-Fi", x, 38, 22, B_TEXT);
  gfx->setFont(FONT_NOTE_XS);
  drawTextCentredY(gfx, FONT_NOTE_XS, fitText(gfx, wifiSsid, w), x, 68, 16, gfx->color565(0, 150, 220));
  gfx->setFont(FONT_SMALL);
  int y = 94;
  for (const String &line : wrapText(gfx, "Point your phone's camera at the code, then tap to join.", w)) {
    drawTextCentredY(gfx, FONT_SMALL, line, x, y, 14, B_DIM);
    y += 14;
  }
}
