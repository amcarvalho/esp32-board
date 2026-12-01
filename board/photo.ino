// photo.ino: Photo display (black): streams the server's RGB565 pixels onto the
// screen.
// Part of the board sketch; shared state is declared in board.ino.

// =====================================================================
//                               PHOTO
// =====================================================================
void showPhoto(JsonArray items) {
  if (items.size() == 0) {
    if (photoId != "none") {
      photoId = "none";
      photoTaken = photoAgo = "";
      showMessage("No photo available", footerColour());
      lastSecondShown = -1;
    }
    return;
  }
  JsonObject p = items[0];
  String taken = p["taken"] | "";
  String ago = p["ago"] | "";
  if (taken != photoTaken || ago != photoAgo) {
    photoTaken = taken;
    photoAgo = ago;
    lastSecondShown = -1;  // bottom row shows the date
  }
  String id = p["id"] | "";
  if (id == photoId) return;
  int w = min((int)(p["width"] | 320), 320);
  int h = min((int)(p["height"] | 155), (int)BOTTOM_ROW_Y);
  Serial.print("Photo: ");
  Serial.println(id);
  if (drawPhoto(serverRoot + String(p["url"] | ""), w, h)) {
    photoId = id;
  } else if (photoId == "" || photoId == "none") {
    showMessage("Couldn't load the photo", footerColour());
  }
  // On failure the next fetch tries again.
}

// Stream raw RGB565 pixels (little-endian, row by row) onto the screen.
bool drawPhoto(const String &url, int w, int h) {
  HTTPClient http;
  http.setTimeout(10000);
  beginRequest(http, url);
  if (http.GET() != HTTP_CODE_OK) {
    http.end();
    return false;
  }
  WiFiClient *stream = http.getStreamPtr();
  uint8_t *bytes = (uint8_t *)photoRow;
  const size_t need = w * 2;
  for (int y = 0; y < h; y++) {
    size_t got = 0;
    unsigned long lastData = millis();
    while (got < need) {
      int avail = stream->available();
      if (avail > 0) {
        got += stream->readBytes(bytes + got, min((size_t)avail, need - got));
        lastData = millis();
      } else if (!http.connected() || millis() - lastData > 5000) {
        http.end();
        return false;
      } else {
        delay(1);
      }
    }
    gfx->draw16bitRGBBitmap(0, y, photoRow, w, 1);
    if (y % 31 == 30) showScreen();  // reveal it as it arrives
  }
  http.end();
  showScreen();
  return true;
}
