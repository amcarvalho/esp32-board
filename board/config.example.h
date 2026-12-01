// config.example.h: copy to config.h (git-ignored) and fill in.
// These are the same for every board you build. Wi-Fi is not set here:
// each board asks for it on first boot (see provisioning.ino).

// The server on the home network.
const char* SERVER_URL = "http://your.server.ip:8008";

// Optional: the same server's public HTTPS address (e.g. a Cloudflare
// Tunnel). The board uses it when the home address isn't reachable.
// #define PUBLIC_SERVER_URL "https://board.example.com"
