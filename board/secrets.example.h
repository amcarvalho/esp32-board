// secrets.example.h — copy to secrets.h (git-ignored) and fill in.
// Everything else (display, bus stop, LED rules, tube lines) is set on
// the web form at http://<server>:8008/.
const char* WIFI_SSID = "YOUR_WIFI_SSID";
const char* WIFI_PASSWORD = "YOUR_WIFI_PASSWORD";
const char* SERVER_URL = "http://your.server.ip:8008/buses";
// Optional: the same server's public HTTPS address (e.g. a Cloudflare
// Tunnel). The board uses it when the home address isn't reachable.
// #define PUBLIC_SERVER_URL "https://board.example.com"
