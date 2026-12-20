#include <Arduino.h>
#include <Wire.h>
#include <WiFi.h>
#include <HTTPClient.h>
#include <WebServer.h>
#include <Preferences.h>
#include <ArduinoJson.h>
#include <math.h>
#include <Adafruit_AHTX0.h>
#include <Adafruit_BMP280.h>

const char* ap_ssid     = "Weather-Monitor";
const char* ap_password = "qwertyuiop";

#define I2C_SDA 8
#define I2C_SCL 9

// Default credentials & server URL (editable anytime via /settings)
String staSsid   = "local";
String staPass   = "YOUR_WIFI_PASSWORD";
String serverUrl = "http://R430:8085/api/ingest";

// Synced automatically from R430 (and saved to flash)
String sensorId            = "Outdoor";
float tempOffset           = -1.0;
float humOffset            = -7.0;
float pressOffset          =  0.0;
unsigned long pushInterval = 5000;

Adafruit_AHTX0 aht;
Adafruit_BMP280 bmp;
WebServer server(80);
Preferences prefs;

float calTemp = 0.0, calHum = 0.0, calPres = 0.0, dewPoint = 0.0;
unsigned long lastReadTime  = 0;
unsigned long lastPushTime  = 0;
unsigned long lastWifiCheck = 0;
bool apActive = false;

float calcDewPoint(float t, float rh) {
  if (rh <= 0.0) return t;
  const float a = 17.625, b = 243.04;
  float alpha = log(rh / 100.0) + (a * t) / (b + t);
  return (b * alpha) / (a - alpha);
}

void startAP() {
  if (apActive) return;
  WiFi.mode(WIFI_AP_STA);
  delay(100);
  WiFi.setTxPower(WIFI_POWER_8_5dBm);
  WiFi.softAP(ap_ssid, ap_password, 1, 0, 4);
  apActive = true;
  Serial.print("Fallback AP Started: ");
  Serial.println(WiFi.softAPIP());
}

void stopAP() {
  if (!apActive) return;
  WiFi.softAPdisconnect(true);
  WiFi.mode(WIFI_STA);
  delay(100);
  WiFi.setTxPower(WIFI_POWER_8_5dBm);
  apActive = false;
  Serial.println("Home Wi-Fi active -> Fallback AP turned OFF.");
}

void manageWiFi(bool initialBoot = false) {
  if (staSsid.length() == 0 || staSsid == "YOUR_WIFI_SSID") {
    startAP();
    return;
  }

  wl_status_t st = WiFi.status();
  if (st == WL_CONNECTED) {
    if (apActive) stopAP();
    return;
  }

  if (!initialBoot) {
    startAP();
    if (st == WL_IDLE_STATUS) return;
    WiFi.disconnect(false);
    delay(100);
  }

  WiFi.begin(staSsid.c_str(), staPass.c_str());
  if (initialBoot) {
    Serial.print("Connecting to Wi-Fi: " + staSsid);
    unsigned long start = millis();
    while (WiFi.status() != WL_CONNECTED && millis() - start < 10000) {
      delay(250);
      Serial.print(".");
    }
    Serial.println();
    if (WiFi.status() == WL_CONNECTED) {
      Serial.print("Connected! STA IP: ");
      Serial.println(WiFi.localIP());
      stopAP();
    } else {
      Serial.printf("Initial Wi-Fi failed (status=%d) -> Starting fallback AP.\n", WiFi.status());
      startAP();
    }
  }
}

void readSensors() {
  bmp.takeForcedMeasurement();
  sensors_event_t humidity, temp;
  aht.getEvent(&humidity, &temp);
  calTemp  = temp.temperature + tempOffset;
  calHum   = constrain(humidity.relative_humidity + humOffset, 0.0, 100.0);
  calPres  = (bmp.readPressure() / 100.0F) + pressOffset;
  dewPoint = calcDewPoint(calTemp, calHum);
}

void pushAndSyncConfig() {
  if (WiFi.status() != WL_CONNECTED || serverUrl.length() == 0) return;

  HTTPClient http;
  http.begin(serverUrl);
  http.setTimeout(3000);
  http.addHeader("Content-Type", "application/json");

  String cleanId = sensorId;
  cleanId.replace("\"", "");
  String payload = "{\"sensor_id\":\"" + cleanId + "\"" +
                   ",\"temp\":" + String(calTemp, 1) +
                   ",\"hum\":" + String(calHum, 1) +
                   ",\"dew\":" + String(dewPoint, 1) +
                   ",\"pres\":" + String(calPres, 1) + "}";

  int code = http.POST(payload);
  if (code == 200) {
    String resp = http.getString();
    JsonDocument doc;
    if (!deserializeJson(doc, resp)) {
      String newId   = doc["sensor_id"] | sensorId;
      float newTOff  = doc["temp_off"]  | tempOffset;
      float newHOff  = doc["hum_off"]   | humOffset;
      float newPOff  = doc["pres_off"]  | pressOffset;
      unsigned long newInt = (doc["push_sec"] | (pushInterval / 1000)) * 1000UL;
      if (newInt < 5000) newInt = 5000;

      if (newId != sensorId || abs(newTOff - tempOffset) > 0.01 ||
          abs(newHOff - humOffset) > 0.01 || abs(newPOff - pressOffset) > 0.01 ||
          newInt != pushInterval) {
        sensorId     = newId;
        tempOffset   = newTOff;
        humOffset    = newHOff;
        pressOffset  = newPOff;
        pushInterval = newInt;

        prefs.begin("weather-cal", false);
        prefs.putString("sid", sensorId);
        prefs.putFloat("temp", tempOffset);
        prefs.putFloat("hum", humOffset);
        prefs.putFloat("press", pressOffset);
        prefs.putULong("intv", pushInterval);
        prefs.end();
        Serial.println("Synced updated config from R430!");
      }
    }
  }
  Serial.printf("POST (%s) T:%.1f H:%.1f P:%.1f -> HTTP %d\n",
                cleanId.c_str(), calTemp, calHum, calPres, code);
  http.end();
}

String getPageStyle() {
  return F("<style>body{font-family:sans-serif;background:#121212;color:#fff;text-align:center;margin:0;padding:20px;}"
           "h1{color:#4fc3f7;margin-bottom:8px;}.net{color:#81c784;font-size:13px;margin-bottom:16px;}"
           ".card{background:#1e1e1e;border-radius:12px;padding:18px;margin:12px auto;max-width:340px;}"
           ".label{font-size:14px;color:#aaa;margin-bottom:4px;}.value{font-size:32px;font-weight:bold;}"
           ".sub{font-size:12px;color:#888;margin-top:4px;}"
           ".unit{font-size:18px;color:#4fc3f7;}input[type=number],input[type=text],input[type=password],select{width:85%;padding:10px;"
           "margin:6px 0 14px;border-radius:8px;border:1px solid #444;background:#2a2a2a;color:#fff;font-size:15px;text-align:center;}"
           ".btn{display:inline-block;background:#4fc3f7;color:#121212;font-weight:bold;padding:11px 18px;"
           "border:none;border-radius:8px;font-size:15px;text-decoration:none;cursor:pointer;margin-top:8px;}"
           ".btn-sec{background:#333;color:#fff;margin-left:8px;}.btn-sync{background:#2e7d32;color:#fff;font-size:13px;padding:8px 14px;}</style>");
}

void handleRoot() {
  String netStatus = (WiFi.status() == WL_CONNECTED)
                     ? ("Wi-Fi Connected (" + WiFi.localIP().toString() + ") &bull; AP OFF")
                     : "Fallback AP Active (192.168.4.1)";
  String html = "<!DOCTYPE html><html><head><meta charset='UTF-8'><meta name='viewport' content='width=device-width,initial-scale=1.0'><title>" + sensorId + "</title>";
  html += getPageStyle() + "</head><body><h1>" + sensorId + " Sensor</h1>";
  html += "<div class='net'>" + netStatus + "</div>";
  html += "<div class='card'><div class='label'>Temperature</div><div class='value'><span id='t'>" + String(calTemp, 1) + "</span> <span class='unit'>&deg;C</span></div><div class='sub'>Offset: " + String(tempOffset, 1) + " &deg;C</div></div>";
  html += "<div class='card'><div class='label'>Humidity</div><div class='value'><span id='h'>" + String(calHum, 1) + "</span> <span class='unit'>%</span></div><div class='sub'>Offset: " + String(humOffset, 1) + " %</div></div>";
  html += "<div class='card'><div class='label'>Dew Point</div><div class='value'><span id='dp'>" + String(dewPoint, 1) + "</span> <span class='unit'>&deg;C</span></div></div>";
  html += "<div class='card'><div class='label'>Pressure</div><div class='value'><span id='p'>" + String(calPres, 1) + "</span> <span class='unit'>hPa</span></div><div class='sub'>Offset: " + String(pressOffset, 1) + " hPa</div></div>";
  html += "<a href='/settings' class='btn'>Settings &amp; Cals</a>";
  html += "<script>setInterval(()=>{fetch('/data').then(r=>r.json()).then(d=>{"
          "document.getElementById('t').textContent=d.temp;document.getElementById('h').textContent=d.hum;"
          "document.getElementById('dp').textContent=d.dew;document.getElementById('p').textContent=d.pres;});},5000);</script></body></html>";
  server.send(200, "text/html", html);
}

void handleData() {
  String json = "{\"sensor_id\":\"" + sensorId + "\",\"temp\":\"" + String(calTemp, 1) +
                "\",\"hum\":\"" + String(calHum, 1) + "\",\"dew\":\"" + String(dewPoint, 1) +
                "\",\"pres\":\"" + String(calPres, 1) + "\"}";
  server.send(200, "application/json", json);
}

void handleScan() {
  int n = WiFi.scanNetworks();
  String json = "[";
  bool first = true;
  for (int i = 0; i < n; i++) {
    String s = WiFi.SSID(i);
    if (s.length() == 0) continue;
    s.replace("\"", "\\\"");
    if (!first) json += ",";
    json += "{\"ssid\":\"" + s + "\",\"rssi\":" + String(WiFi.RSSI(i)) + "}";
    first = false;
  }
  json += "]";
  WiFi.scanDelete();
  server.send(200, "application/json", json);
}

void handleSettings() {
  String html = "<!DOCTYPE html><html><head><meta charset='UTF-8'><meta name='viewport' content='width=device-width,initial-scale=1.0'><title>ESP32 Settings</title>";
  html += getPageStyle() + "</head><body><h1>ESP32 Settings</h1><div class='card'><form action='/save' method='POST'>";
  html += "<div class='label'>Wi-Fi Network</div>";
  html += "<button type='button' id='sc_btn' class='btn btn-sync' onclick='scanWifi()'>Scan Wi-Fi</button><br>";
  html += "<select id='net_sel' onchange='pickNet()'><option value=''>-- Select Scanned Network --</option></select>";
  html += "<input type='text' id='ssid_in' name='ssid' placeholder='Wi-Fi SSID' value='" + staSsid + "'>";
  html += "<input type='password' name='pass' placeholder='Wi-Fi Password' value='" + staPass + "'>";
  html += "<div class='label'>Server Ingest URL</div><input type='text' name='url' value='" + serverUrl + "'>";
  html += "<hr style='border-color:#333;margin:14px 0;'>";
  html += "<div class='label'>Sensor ID (Synced with R430)</div><input type='text' name='sid' value='" + sensorId + "' required>";
  html += "<div class='label'>Temp Offset (&deg;C)</div><input type='number' step='0.1' name='temp' value='" + String(tempOffset, 1) + "' required>";
  html += "<div class='label'>Humidity Offset (%)</div><input type='number' step='0.1' name='hum' value='" + String(humOffset, 1) + "' required>";
  html += "<div class='label'>Pressure Offset (hPa)</div><input type='number' step='0.1' name='press' value='" + String(pressOffset, 1) + "' required>";
  html += "<br><button type='submit' class='btn'>Save &amp; Reconnect</button><a href='/' class='btn btn-sec'>Back</a></form></div>";
  html += "<script>function scanWifi(){let b=document.getElementById('sc_btn'),s=document.getElementById('net_sel');"
          "b.textContent='Scanning...';b.disabled=true;fetch('/scan').then(r=>r.json()).then(list=>{"
          "s.innerHTML='<option value=\"\">-- Select Scanned Network --</option>';"
          "list.forEach(n=>{let o=document.createElement('option');o.value=n.ssid;o.textContent=n.ssid+' ('+n.rssi+' dBm)';s.appendChild(o);});"
          "b.textContent='Scan Wi-Fi';b.disabled=false;}).catch(()=>{b.textContent='Scan Failed';b.disabled=false;});}"
          "function pickNet(){let v=document.getElementById('net_sel').value;if(v)document.getElementById('ssid_in').value=v;}</script></body></html>";
  server.send(200, "text/html", html);
}

void handleSave() {
  if (server.hasArg("temp") && server.hasArg("hum") && server.hasArg("press")) {
    sensorId    = server.arg("sid");
    sensorId.trim();
    if (sensorId.length() == 0) sensorId = "Outdoor";
    tempOffset  = server.arg("temp").toFloat();
    humOffset   = server.arg("hum").toFloat();
    pressOffset = server.arg("press").toFloat();
    serverUrl   = server.arg("url");
    String newSsid = server.arg("ssid");
    String newPass = server.arg("pass");

    bool wifiChanged = (newSsid != staSsid || newPass != staPass);
    staSsid = newSsid;
    staPass = newPass;

    prefs.begin("weather-cal", false);
    prefs.putString("sid", sensorId);
    prefs.putFloat("temp", tempOffset);
    prefs.putFloat("hum", humOffset);
    prefs.putFloat("press", pressOffset);
    prefs.putString("url", serverUrl);
    prefs.putString("ssid", staSsid);
    prefs.putString("pass", staPass);
    prefs.end();

    server.send(200, "text/html", "<!DOCTYPE html><html><head><meta http-equiv='refresh' content='1;url=/'>" + getPageStyle() + "</head><body><h1>Saved!</h1></body></html>");

    if (wifiChanged) {
      WiFi.disconnect(false);
      delay(100);
      manageWiFi(true);
    }
    readSensors();
    pushAndSyncConfig();
  } else {
    server.send(400, "text/plain", "Missing values");
  }
}

void setup() {
  Serial.begin(115200);
  delay(1000);

  prefs.begin("weather-cal", true);
  sensorId     = prefs.getString("sid", "Outdoor");
  tempOffset   = prefs.getFloat("temp", -1.0);
  humOffset    = prefs.getFloat("hum", -7.0);
  pressOffset  = prefs.getFloat("press", 0.0);
  pushInterval = prefs.getULong("intv", 5000);
  serverUrl    = prefs.getString("url", serverUrl);
  staSsid      = prefs.getString("ssid", staSsid);
  staPass      = prefs.getString("pass", staPass);
  prefs.end();

  Wire.begin(I2C_SDA, I2C_SCL);
  if (!aht.begin()) { Serial.println("AHT20 Error!"); while (1) delay(10); }
  if (!bmp.begin(0x77) && !bmp.begin(0x76)) { Serial.println("BMP280 Error!"); while (1) delay(10); }

  bmp.setSampling(Adafruit_BMP280::MODE_FORCED, Adafruit_BMP280::SAMPLING_X2,
                  Adafruit_BMP280::SAMPLING_X16, Adafruit_BMP280::FILTER_X16, Adafruit_BMP280::STANDBY_MS_500);

  WiFi.disconnect(true);
  delay(100);
  WiFi.mode(WIFI_STA);
  delay(100);
  WiFi.setTxPower(WIFI_POWER_8_5dBm);
  manageWiFi(true);

  server.on("/", handleRoot);
  server.on("/data", handleData);
  server.on("/scan", handleScan);
  server.on("/settings", handleSettings);
  server.on("/save", HTTP_POST, handleSave);
  server.begin();

  readSensors();
  pushAndSyncConfig();
  lastReadTime  = millis();
  lastPushTime  = millis();
  lastWifiCheck = millis();
}

void loop() {
  server.handleClient();
  unsigned long now = millis();

  if (now - lastWifiCheck >= 15000) {
    lastWifiCheck = now;
    if (WiFi.status() == WL_CONNECTED) {
      if (apActive) stopAP();
    } else {
      manageWiFi(false);
    }
  }

  if (now - lastReadTime >= 5000) {
    lastReadTime = now;
    readSensors();
  }

  if (now - lastPushTime >= pushInterval) {
    lastPushTime = now;
    pushAndSyncConfig();
  }
}
