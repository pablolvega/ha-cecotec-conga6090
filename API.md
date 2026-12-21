# API de la Cecotec Conga 6090 (nube 3irobotix)

Documentación obtenida capturando la app oficial **CONGA 6090** (`es.cecotec.s6090`, v1.8.0)
con mitmproxy (modo WireGuard + APK parcheado con apk-mitm) el 2026-12-17, y leyendo el
APK descompilado (smali). Robot: modelo `CRL30S` (`projectType` `CECOTECCRL30S-1001`),
firmware `S3.5.32`.

> **Datos tapados.** Identificadores y secretos aparecen como `<ROBOT_ID>`, `<USER_ID>`,
> `<MAP_ID>`, `<HOUSE_ID>`, `<EMAIL>`, `<PASSWORD>`, `<JWT>`, `<SN>`, `<MAC>`. Las capturas
> originales están en `captures/` (fuera de git).

Leyenda de fiabilidad:

- ✅ **Capturado**: visto en el tráfico real.
- 🔎 **Deducido del APK**: leído en el código de la app, todavía no visto en una captura.

---

## 1. Arquitectura

| Servicio | URL | Uso |
|---|---|---|
| Descubrimiento | `https://cecotec-ota.3irobotix.net:8001/service-publish/open/upgrade/try_upgrade` | Devuelve las URL del resto de servicios |
| **API principal** | `wss://tcp-cecotec.3irobotix.net:9090` | **Todo**: login, robots, estado, comandos, mapa, historial |
| Mapas del historial | `http://web-eu.3irobotix.net:8006/sweeper-report/robot/nas/downLoad?name=…` | Mapa de cada limpieza (`….png`, pero es protobuf comprimido) |
| OTA app/robot | `https://cecotec-ota.3irobotix.net:8001/service-publish/app/get_robot_upgrade` | Actualizaciones (no necesario) |

La app no habla con el robot directamente: **todo pasa por un único WebSocket TLS** contra
la nube, y la nube reenvía al robot. No hay MQTT, ni AWS IoT, ni TCP propio. La librería
nativa `libNetworkJni.so` del APK es de una versión antigua del protocolo y esta versión
no la usa para la nube.

### 1.1 Descubrimiento ✅

```http
POST https://cecotec-ota.3irobotix.net:8001/service-publish/open/upgrade/try_upgrade
Content-Type: application/json

{"robotType":"sweeper","factoryId":1003,
 "packageVersions":[{"packageType":"android","version":10800}],
 "projectType":"android-es.cecotec.s6090","versionCode":10800,"versionName":"1.8.0"}
```

```json
{"code":0,"result":{"targetUrls":[
  "wss://tcp-cecotec.3irobotix.net:9090",
  "https://web-cecotec.3irobotix.net:8002",
  "http://web-eu.3irobotix.net:8006"]}}
```

Conviene llamarlo al arrancar y usar las URL devueltas, con las de arriba como valor por defecto.

---

## 2. Transporte: el WebSocket ✅

- URL: `wss://tcp-cecotec.3irobotix.net:9090/`, sin cabeceras especiales ni parámetros.
- Mensajes de **texto** (JSON) y **binarios** (mapa, ver §6).
- No lleva token en cada mensaje: **la sesión queda autenticada en la conexión** tras el login.
- Al cerrar el socket se pierde la sesión, y al reconectar hay que volver a hacer login (§3.2).

### 2.1 Petición (cliente → servidor)

```json
{"traceId":"1797528538749","method":"GET|POST","service":"<ruta>","content":"<cadena>"}
```

- `traceId`: cadena única por petición. La app usa la hora en milisegundos.
- `service`: ruta del microservicio, con query string si es GET (ej. `sweeper-report/app/sweeping_info?...`).
- `content`: **una cadena que contiene JSON** (doble serialización), o `""` en los GET.

### 2.2 Respuesta (servidor → cliente)

```json
{"code":0,"traceId":"1797528538749","service":"<ruta sin query>","result":<objeto|lista|true>}
```

`code == 0` significa OK. En la captura las 57 peticiones devolvieron `0`.

### 2.3 Aviso / push (servidor → cliente)

```json
{"tag":"sweeper-transmit/to_bind","content":{ ... ,"control":"<comando>","did":<ROBOT_ID>}}
```

Son las respuestas **del robot** a los comandos de `to_bind` (§5) y los avisos de estado espontáneos.

---

## 3. Autenticación

### 3.1 Login con contraseña ✅

```json
{"traceId":"…","method":"POST","service":"sweeper-app-user/auth/login",
 "content":"{\"lang\":\"es\",\"password\":\"<PASSWORD>\",\"userId\":0,\"username\":\"<EMAIL>\",\"factoryId\":1003,\"packageVersions\":[{\"packageType\":\"android\",\"version\":10800}],\"projectType\":\"android-es.cecotec.s6090\",\"versionCode\":10800,\"versionName\":\"1.8.0\"}"}
```

- La **contraseña va en claro** dentro del TLS, sin hash.
- `username` es el correo de la cuenta Cecotec.

Respuesta:

```json
{"code":0,"service":"sweeper-app-user/auth/login","result":{
  "data":{"AUTH":"<JWT>","FACTORY_ID":"1003","USERNAME":"<EMAIL>","CONNECTION_TYPE":"sweeper",
          "PROJECT_TYPE":"android-es.cecotec.s6090","ROBOT_TYPE":"sweeper","LANG":"es",
          "BIND_LIST":["<ROBOT_ID>"],"CONTROL_DEVICE":"<ROBOT_ID>"},
  "clientType":"PHONE","id":"<USER_ID>"}}
```

- `AUTH` es un JWT con los claims `value`, `version`, `scope` y `timestamp`. **No lleva `exp`**,
  así que su validez la decide el servidor.
- `id` es el identificador de usuario, necesario para `lock_device` y `login_token`.
- `BIND_LIST` / `CONTROL_DEVICE` son los robots vinculados y el seleccionado.

### 3.2 Renovación / reconexión con token ✅

Al reconectar el WebSocket, la app entra con el token, sin contraseña
(`MasterRequest.loginByToken`). Visto dos veces en la segunda captura:

```json
{"traceId":"…","method":"POST","service":"sweeper-app-user/auth/login_token",
 "content":"{\"factoryId\":\"1003\",\"token\":\"<JWT>\",\"userId\":\"<USER_ID>\",\"lang\":\"es\",\"versionCode\":10800,\"versionName\":\"1.8.0\"}"}
```

Respuesta (~60 ms): igual que la del login, pero sin `AUTH`. El token sigue siendo el mismo.
Si se manda `lang: ""`, el servidor responde `LANG: "en"`, así que hay que enviar siempre `"es"`.

### 3.3 Expulsión de la sesión: `kick_out` ✅

```json
{"tag":"kick_out","content":"1"}
```

Tras este aviso **el servidor cierra el WebSocket** (código 1006) y la app reconecta con
`login_token`. El `content` dice el motivo (`RobotNetWork.receiveTextMessage` de la app):

| `content` | Motivo (texto de la app) | Qué hace la app |
|---|---|---|
| 1 | no llegó el latido (没收到心跳) | reconecta |
| 2 | sin sesión iniciada | reconecta |
| 3 | el servidor no tiene la sesión | reconecta |
| 4 | conexión sustituida por otra (cierre diferido) | reconecta |
| 5 | conexión sustituida por otra (cierre inmediato) | reconecta |

**Latido**: la app manda cada 15 s `{"traceId":"0","method":"","service":"heart-beat","content":""}`
(`RobotNetWork.HeartBeatRunnable`). Hasta la 0.2.6 la librería no lo mandaba y el servidor la
echaba unos 50 s después de cada conexión, también con la app cerrada (18-12-2026: en el log de
HA, una expulsión ~50 s después de cada reconexión durante toda la mañana). Esas expulsiones se
tomaban por «otra sesión» y HA esperaba hasta 30 min. Desde la 0.2.7 manda el latido y solo
trata como otra sesión los motivos 4 y 5 (o uno desconocido); con 1–3 reconecta enseguida. La cuenta **solo admite una sesión a la vez**: cada login (con contraseña o con
token) expulsa a la sesión anterior de la misma cuenta. ✅

Cómo reacciona la app (`BaseActivity.onPushMessage`): al recibir `kick_out` vuelve a abrir el
WebSocket enseguida (`MasterRequest.initWebSocket`) y entra otra vez, así que **mientras la app
esté abierta (o viva en segundo plano) siempre gana**. Visto en el log de HA el 18-12-2026: con
la app abierta, HA y la app se expulsaron 238 veces en 6,5 h (HA reconectaba a los 60 s y la app
lo echaba a los 30–90 s). Un login de la app también invalida el token de HA
(`login_token` → `code=9`), y HA tiene que volver a entrar con la contraseña.

En la app 1.8.0 no hay forma de compartir el robot con otra cuenta (no aparece ningún servicio
ni pantalla de compartir), así que no se puede usar una cuenta aparte para HA.

Lo que hace la librería:

- tras un `kick_out`, espera 1 min antes de reconectar, y dobla la espera con cada expulsión
  seguida (2, 4, 8… hasta 30 min). Una sesión que dura 10 min pone la cuenta a cero;
- las consultas periódicas respetan la espera, pero **las órdenes del usuario reconectan en el
  momento** (y echan a la app, que volverá a entrar en cuanto se abra);
- solo se avisa en el log de la primera expulsión de cada racha.
- **una sola sesión a la vez**: el aviso `kick_out` llega antes de que el servidor cierre el
  socket, y en ese intervalo ya no atiende a esa sesión. El cliente la da por muerta en cuanto
  llega el aviso; `connect()` (siempre bajo un candado, compartido por las órdenes y el bucle de
  reconexión) espera a que el socket viejo se cierre antes de abrir el nuevo, así que nunca hay
  dos sesiones vivas ni dos logins a la vez. Si una orden del usuario falla igualmente por la
  conexión (`conexión cerrada`), se reintenta una vez con la sesión nueva.
- **la integración no se recarga al guardar el token**: tras un login con contraseña el
  coordinador guarda el `AUTH` nuevo en la entrada, y el listener de actualización recargaba la
  entrada entera. Se cerraba el cliente y el nuevo entraba con ese token, así que el servidor
  echaba a la sesión recién abierta (y a veces la nueva también era expulsada al momento). Ahora
  solo se recarga si cambian los datos u opciones que no sean el token.

Estrategia recomendada para la librería:

1. Conectar el WebSocket y llamar a `login_token` con el último `AUTH` guardado.
2. Si `code != 0`, o si no hay token, hacer `auth/login` con usuario y contraseña y guardar el nuevo `AUTH`.
3. Si el socket se cae, reconectar con espera exponencial y volver al paso 1.

Otros servicios de cuenta que aparecen en el APK 🔎: `auth/logout` (`{"userId":…}`),
`auth/change_password` y `auth/reset_password`. No los necesitamos.

### 3.4 HTTP

- Las peticiones HTTP a la OTA usan la cabecera `authorization: <JWT>` y `traceId`.
  `get_robot_upgrade` contestó `{"code":8,"msg":"禁止访问的URI"}` (URI prohibida), así que la ignoramos.
- `nas/downLoad` (mapas del historial) **no lleva autenticación**: basta conocer la ruta.

---

## 4. Robots vinculados y estado

### 4.1 Lista de robots ✅

`GET sweeper-robot-center/app/get_user_bind`, con `content: ""`. Respuesta (ack, ~50 ms):

```json
{"code":0,"service":"sweeper-robot-center/app/get_user_bind","result":[{
  "userId":"<USER_ID>","robotId":"<ROBOT_ID>","sn":"<SN>","mac":"<MAC>","owner":"<USER_ID>",
  "nickname":"<NICKNAME>","projectType":"CECOTECCRL30S-1001","modeType":"CRL30S",
  "versions":[{"packageType":"target","version":32,"versionName":"S3.5.32","ctrlVersion":"V5.0"}],
  "status":1,
  "stats":{"clientType":"PHONE","data":{ …mismos campos que el estado (§4.3)… }}}]}
```

`status: 1` = robot en línea. `stats.data` es el **último estado conocido en el servidor**:
sirve para tener el estado con una sola petición, aunque el robot no conteste.

### 4.2 Pedir estado al robot ✅

Comando `to_bind` (formato en §5) con `control: "get_status"`:

```json
{"clientType":"ROBOT","targets":[<ROBOT_ID>],
 "data":{"control":"get_status","ctrltype":-1,"value":-1,"begin_time":1,"end_time":1,
         "isSave":-1,"is_open":-1,"mapid":0,"operation":0,"result":-1,"type":-1,
         "voiceMode":-1,"volume":-1}}
```

El robot contesta con un push en unos 100 ms (§4.3).

### 4.3 Estado (push `control: "status"` / `"get_status"`) ✅

```json
{"tag":"sweeper-transmit/to_bind","content":{
  "control":"status","did":<ROBOT_ID>,
  "workMode":0,"chargeStatus":1,"battary":200,"faultCode":2105,"type":3,
  "cleanTime":0,"cleanSize":0,"cleaning_roomId":0,"areaCleanFlag":1,"repeatClean":0,
  "waterlevel":10,"cleanPerference":2,"mop_type":0,"dustBox_type":1,
  "map_head_id":<MAP_ID>,"current_map_name":"Casa","house_name":"Casa","map_count":5}}
```

| Campo | Significado | Notas |
|---|---|---|
| `battary` | Batería | La app lo recorta a 0–100. En la base y cargada envía **200** (= llena) |
| `chargeStatus` | 1 = en la base, 0 = fuera | ✅ |
| `workMode` | Estado de trabajo | ✅ ver tabla abajo |
| `faultCode` | Código de evento/aviso | ✅ ver tabla abajo. 0 mientras limpia sin incidencias |
| `cleanTime` / `cleanSize` | Minutos / m² de la limpieza en curso | |
| `cleaning_roomId` | Estancia que está limpiando | 0 = ninguna |
| `cleanPerference` / `waterlevel` | Potencia y nivel de agua por defecto | |
| `map_head_id` | Id del mapa activo | Necesario para `getMapAll` |
| `type` | Tipo de aviso | 3 en todos los vistos |

**`workMode`** (✅ segunda captura):

| Valor | Estado | Estado de HA |
|---|---|---|
| 0 | Parado (en la base si `chargeStatus = 1`) | `docked` / `idle` |
| 1 | Limpiando | `cleaning` |
| 4 | En pausa | `paused` |
| 5 | Volviendo a la base | `returning` |
| 10 | Transitorio al reanudar desde "volver a base" (< 0,2 s) | `cleaning` |
| 30 | Limpiando una zona (visto) | `cleaning` |
| 35 | Zona guardada, lista para arrancar (visto) | `docked` / `idle` |

La app define más valores (constantes `WORK_MODE_*`), en grupos de cinco por modo:
limpiando / pausa / volviendo / avería / parado. Espiral 20, 21 (volviendo), 23 (parado);
bordes 25–29; zona 30–33 y 35; fregado 36–40; explorando 45–49; alfombra 81–85; punto fijo 6
y 13; navegación 7, 9, 12 y 14; 11 = avería en limpieza normal. La librería los agrupa en
`cleaning`, `paused`, `returning`, `error` e `idle`/`docked`; sin verificar más allá de 30 y 35.

**`faultCode`**: ver §4.4. Visto con el robot: 0 limpiando, 2110 empezando, 2104 volviendo a la
base por orden, 2102 limpieza terminada y volviendo, 2103 cargando, 2105 carga completa.

#### 4.4 Códigos `faultCode` ✅ (tabla de la app; errores de verdad sin ver todavía)

El campo `type` del estado dice el grupo del código; la app elige con él cómo enseñarlo
(`HomeFragmentNew.handleWarn`). Los códigos salen de las constantes `ErrorDevice` de la app;
las descripciones son nuestras, porque algunos textos de la app no casan con su constante
(507 dice «distancia demasiado larga», 514 «colóquelo en la base», 520 habla de obstáculos).

| `type` | Grupo | Códigos |
|---|---|---|
| 0 | fallo interno | 100–200: la app solo pide llamar al servicio técnico |
| 1 | incidencia | 5xx (abajo) |
| 2 | aviso | 2000 depósito lleno, 2001/2002 cepillo lateral izquierdo/derecho, 2003 batería baja para la programación |
| 3 | mensaje de estado | 21xx (abajo), no es un problema |

Incidencias (5xx): 500 láser bloqueado, 501 ruedas en el aire, 502 batería baja para empezar,
503 sin depósito o filtro, 504 campo magnético, 505 no puede salir de la base, 506 sensor
lateral, 507 no se ubica en el mapa, 508 inclinado, 509 sensores anticaída, 510 parachoques,
511 no llega a la base, 512 ponerlo en la base, 513/514 atrapado, 515 problema con la base,
516/530 temperatura de batería (531 = vuelve a ser normal), 517 actualizando, 518 esperar a
que cargue, 519 cepillo central, 520 cepillo lateral, 521 sin depósito de agua, 522 sin mopa,
523 revisar filtro, 524 interruptor apagado, 525 sin agua, 526 mopa sucia, 527 depósito lleno.

Mensajes (21xx): 2100 vuelve a cargar sin terminar, 2101 cargando sin terminar, 2102
terminada y volviendo, 2103 cargando, 2104 volviendo, 2105 carga completa, 2106 cargando para
seguir, 2107 limpieza programada, 2108 ubicándose, 2109 repitiendo, 2110 reconociendo el entorno.

En internet no hay tabla de estos códigos para robots 3irobotix: los mismos números en otras
marcas (Neato, Vorwerk, iRobot) significan otra cosa.

La librería lo expone en `RobotStatus.fault` (`conga6090/faults.py`). Para un código que no
está en la tabla manda el rango del número y, si no encaja en ninguno, el `type`; uno
desconocido se trata como incidencia, para avisar antes que callar.

> Mientras la app está abierta, el servidor envía un push `status` **cada ~5,1 s**
> (24 en 2 minutos). Parece ligado a `lock_device` (§5.1): con mantener el WebSocket abierto
> llega el estado sin hacer peticiones.

---

## 5. Comandos al robot: `sweeper-transmit/transmit/to_bind`

Todos los comandos van por el mismo servicio:

```json
{"traceId":"…","method":"POST","service":"sweeper-transmit/transmit/to_bind",
 "content":"{\"clientType\":\"ROBOT\",\"targets\":[<ROBOT_ID>],\"data\":{\"control\":\"<comando>\", …}}"}
```

- Ack inmediato del servidor (~46 ms): `{"code":0,…,"result":true}`. Solo indica que la
  nube aceptó el mensaje.
- El robot contesta después con un push `{"tag":"sweeper-transmit/to_bind","content":{"control":"<comando>","result":0,"did":…}}`,
  normalmente en 100–350 ms. `result: 0` = OK.

### 5.1 Comandos vistos en la captura ✅

| `control` | `data` | Respuesta del robot |
|---|---|---|
| `lock_device` | `{"userid":"<USER_ID>"}` | `{"result":0}`. La app lo repite cada pocos segundos |
| `get_status` | ver §4.2 | estado (§4.3) |
| `get_map` | `{"mask":1,"mapid":0,"type":0,"start_index":0,"end_index":0,"taskid":0,"maplist":null}` | `{"result":0,"type":0}` + **trama binaria tipo 1** (§6) |
| `getMapAll` | `{"mask":0,"maplist":[{"map_id":<MAP_ID>}], …}` | `{"result":0}` + **trama binaria tipo 3** |
| `getOrder6090` | igual que `get_status` | programaciones con estancias (§7.2) |
| `selectMapPlan` | `{"mapid":<MAP_ID>,"planid":0,"type":1}` | `{"result":0}` (~1,7 s) |
| `set_time` | `{"timezone":3600,"time":<epoch s>}` | `{"result":0}`. La app lo manda al conectarse: `timezone` es la diferencia con UTC en segundos (3600 en invierno en España). El robot no cambia solo de hora en verano/invierno |
| `get_voice` / `setVoiceType` | | `{"volume":10,"voiceMode":1}` |
| `get_quiet_time` | | `{"is_open":1,"begin_time":1320,"end_time":420}` (minutos del día) |
| `get_systemConfig` | `{"type":2,"value":0}` | `{"type":2,"value":1}` |
| `upgrade_packet_info` | `{"userid":0}` | versión del firmware |

`get_map` con `mask: 4` también se usó, tras `selectMapPlan`, y devolvió un mapa tipo 1.

### 5.2 Empezar, pausar, reanudar y volver a base: `set_mode` ✅

Verificado en la segunda captura. **Ojo: el modo va en el campo `type`**; `ctrltype` se
envía siempre a `-1`. Es el robot el que devuelve `ctrltype` en su respuesta. El nombre
`ctrlType` del código Java es engañoso.

```json
{"clientType":"ROBOT","targets":[<ROBOT_ID>],
 "data":{"control":"set_mode","type":<TIPO>,"value":<VALOR>,"ctrltype":-1,
         "begin_time":1,"end_time":1,"isSave":-1,"is_open":-1,"mapid":0,"operation":0,
         "result":-1,"voiceMode":-1,"volume":-1}}
```

| Acción | `type` | `value` | Respuesta del robot | `workMode` después |
|---|---|---|---|---|
| **Pausar** | 0 | 2 | `{"control":"set_mode","value":2,"ctrltype":2,"result":0}` (~150 ms) | 4 |
| **Reanudar** | 0 | 1 | `{"control":"set_mode","value":1,"ctrltype":1,"result":0}` (~0,3–1,5 s) | 1 |
| **Volver a base** | 3 | 1 | `{"control":"set_mode","value":1,"ctrltype":3,"result":0}` (~1,4 s) | 5 → 0 al llegar |
| Reanudar estando parado en la base | 0 | 1 | `ctrltype":1` | 1. Repite la última limpieza (toda la casa) |
| **Parar** | 0 | 0 | ✅ el robot se para donde está (21-12-2026; botón Detener de la tarjeta) | |

Tiempos medidos: el robot confirma en 0,15–1,5 s y el push de estado cambia en < 1 s.

Sin mapa (robot nuevo, mapa borrado) no hay estancias para `setRoomCleanPlan` (§5.3): «limpiar
todo» manda entonces `set_mode` 0/1, que desde la base limpia toda la casa; en esa primera
limpieza el robot crea el mapa. 🔎 Sin probar con un robot sin mapa.

### 5.3 Limpiar toda la casa: `setRoomCleanPlan` ✅

El botón de **limpieza única** (toda la casa) **no usa `set_mode`**: manda
`setRoomCleanPlan` con **todas** las estancias del mapa y sus preferencias. El robot arranca
solo, sin más comandos: `workMode` 0 → 1 en 220 ms y sale de la base a los ~10 s.

```json
{"clientType":"ROBOT","targets":[<ROBOT_ID>],
 "data":{"control":"setRoomCleanPlan","order":{
   "mapid":0,"orderid":0,"enable":0,"repeat":0,"weekday":0,"day_time":0,
   "arealist":[],"virwallList":[],
   "roomPer":[
     {"room_id":10,"room_name":"Habitación1","windpower":2,"waterlevel":10,"twiceclean":1,
      "carpet":0,"cleanmode":0,"room_type":0,"room_material":0,"sweep_mode":0,
      "isDone":false,"isExist":false,"isExpland":false},
     … una entrada por estancia …]}}}
```

Respuesta del robot: `{"control":"setRoomCleanPlan","result":0}`.

- `windpower` = potencia de aspiración por estancia (1 o 2 vistos).
- `waterlevel` = nivel de agua (10 visto).
- `twiceclean` = 1 para dos pasadas.
- `isDone` / `isExist` / `isExpland` son campos de la interfaz; se pueden mandar a `false`.

### 5.4 Limpiar una sola estancia ✅ (parcial)

La app del 6090 **no ofrece** limpiar una estancia suelta, pero el robot sí lo acepta:
`setRoomCleanPlan` con una lista `roomPer` que solo contiene las estancias elegidas.
Probado desde la CLI el 17-12-2026: con `roomPer` = [Habitación4], el robot respondió
`result: 0` y **fue directo a esa estancia**. Se le mandó a la base antes de terminar, así
que falta confirmar que al acabarla vuelve a la base sin limpiar otras.

`setRoomClean` (`{"control":"setRoomClean","clean_type":…,"ctrlValue":…,"roomsID":[…]}`)
existe en el APK, pero la app del 6090 no lo usa. Es una segunda opción si falla la primera.

### 5.5 Otros comandos del APK 🔎 (referencia)

`set_direct` (control manual), `set_navigation`,
`set_mult_navigation` (ir a un punto), `set_area` / `set_virwall` (zonas y paredes virtuales),
`setOrder6090` / `deleteOrder6090` (programaciones, §7.2), `set_quiet_time`, `set_voice`,
`get_consumables` / `set_consumables`, `get_device_info`, `setSaveMap`, `splitRoom` / `mergeRooms`.

Renombrar estancias: `setPlanData6090` (§7.4). Dividir y unir: §7.5. Zonas: §7.6.

### 5.6 Potencia y agua por defecto: `set_preference` ⚠️

Del APK (`PowWaterSettingDialog.setCleanPreference` → `MasterRequest.setDevicePreference`):
la plantilla de `set_mode` (§5.2) con `control: "set_preference"`, `type` = qué se cambia y
`value` = el nivel.

| `type` | Qué | `value` (botones de la app) |
|---|---|---|
| 1 | Potencia | 0 apagada, 1 eco, 2 normal, 3 turbo, 4 auto |
| 2 | Agua | 10 sin agua, 11 baja, 12 media, 13 alta |

El estado (§4.3) trae los valores actuales en `cleanPerference` y `waterlevel`.
Probado el 18-12-2026: **el robot no contesta** con un push `set_preference` (a los 15 s no
había llegado nada) y el estado siguió igual. Puede que haga falta algo más que no se ve en el
APK; falta una captura de la app. Por eso la tarjeta manda la potencia y el agua dentro de la
orden de limpieza (`windpower` / `waterlevel` de cada estancia en `setRoomCleanPlan`, §5.3),
que sí funciona, y la librería, tras mandar `set_preference`, relee el estado y avisa si no ha
cambiado.

---

## 6. Mapa ✅

### 6.1 Cómo se pide

- `get_map` (`mask: 1`): **mapa en vivo**, con la posición del robot, la base y el recorrido.
- `getMapAll` (`maplist: [{"map_id": <MAP_ID>}]`): **mapa guardado** (memoria), sin recorrido.

El servidor responde `result: true`, el robot confirma con un push y, **entre 0,6 y 2,5 s
después de la petición**, llega una **trama binaria** por el mismo WebSocket.

**El mapa lo genera el robot en el momento: el servidor no lo guarda.** Si el robot está
desconectado o tarda, no llega ningún mapa.

**Mientras limpia, el robot envía solo, sin que nadie lo pida** (✅ segunda captura):

- un mapa en vivo (tipo 1) cada **~10 s**: 31 mapas con solo 4 peticiones;
- su **posición** (tipo 0) varias veces por segundo: 96 tramas en 4 minutos.

Con el WebSocket abierto, Home Assistant recibe el mapa sin hacer peticiones.

**Excepto en una zona (workMode 30):** el robot sigue mandando el estado cada ~5 s, pero
ningún mapa. Visto con el robot: el último llegó al pasar a 30 y no volvió a llegar ninguno en
1,5 min; un `get_map` a mano devolvió uno y después tampoco llegaron más. La integración pide
el mapa si el robot está limpiando, en pausa o volviendo y lleva 12 s sin llegar uno.
Pero esos mapas de la zona llegan **sin posición** (`currentPose` a 0,0) **ni recorrido**
(`historyPose` vacío), también con `mask: 2` (el que usa la pantalla de zonas de la app), y casi
no llegan tramas de posición (tipo 0). Limpiando una estancia, en cambio, llega un mapa cada
10 s con posición y recorrido, y 7–11 posiciones sueltas entre mapa y mapa. Falta ver de dónde
saca la app la posición durante una zona.

**La app tampoco la tiene.** Con una zona lanzada desde HA y la app abierta (sin HA
conectado), la app recibe lo mismo: `parseRobotPoseInfo` con x = y = 0 y
`parseDeviceHistoryPoseInfo` con 0 puntos, y no dibuja el robot. Es cosa del robot, no se
puede arreglar desde la integración.

### 6.2 Formato de la trama binaria (big-endian)

```
u8   version      = 1
u16  topic_len    = 15
str  topic        = "sweeper-map/syn"
u8   frame_type   = 0 (posición) | 1 (mapa en vivo) | 3 (mapas guardados)
u24  seq          contador que va subiendo
u32  robot_id
u32  payload_len
payload:
  tipo 0: u32le 0; u32le pose_id; u8 0; f32le x; f32le y; f32le phi   (21 bytes)
  tipo 1: zlib( RobotMap )
  tipo 3: u32le count; count × { u32le map_id; u32le len; zlib( RobotMap ) }
```

Tamaños vistos:

- tipo 0: 51 B;
- tipo 1: 8–40 KB comprimido; con el historial de recorrido completo, 876 KB descomprimido;
- tipo 3: ≈ 8 KB.

### 6.3 `RobotMap` (protobuf)

Esquema reconstruido de las clases proto-lite `com.irobotix.robot.proto.MapData`.
Implementación en [conga6090/mapdata.py](conga6090/mapdata.py).

```proto
message RobotMap {
  int32 mapType = 1;                    // 0 en vivo, 3 memoria
  MapExtInfo mapExtInfo = 2;            // taskBeginDate, mapUploadDate, mapValid, angle
  MapHeadInfo mapHead = 3;
  MapDataInfo mapData = 4;              // bytes: rejilla sizeX*sizeY
  repeated AllMapInfo mapInfo = 5;      // mapHeadId, mapName
  DeviceHistoryPoseInfo historyPose = 6;// recorrido: points{update,x,y}
  DevicePoseDataInfo chargeStation = 7; // x, y, phi (metros/radianes)
  DeviceCurrentPoseInfo currentPose = 8;// poseId, update, x, y, phi
  repeated DeviceAreaDataInfo virtualWalls = 9;
  repeated DeviceAreaDataInfo areasInfo = 10;   // zonas prohibidas, etc.
  repeated DeviceNavigationPointDataInfo navigationPoints = 11;
  repeated RoomDataInfo roomDataInfo = 12;      // ESTANCIAS
  DeviceRoomMatrix roomMatrix = 13;
  repeated DeviceRoomChainDataInfo roomChain = 14; // contorno de cada estancia: x, y = celda de la
                                                   // rejilla (no metros), en orden y cerrado; value = estancia vecina o -1
  repeated ObjectDataInfo objects = 15;
  repeated FurnitureDataInfo furnitureInfo = 16;
  repeated HouseInfo houseInfos = 17;   // id, name, curMapCount, maxMapSize, maps
}
message MapHeadInfo { int32 mapHeadId=1; int32 sizeX=2; int32 sizeY=3;
  float minX=4; float minY=5; float maxX=6; float maxY=7; float resolution=8; }
message RoomDataInfo { int32 roomId=1; string roomName=2; int32 roomTypeId=3; int32 meterialId=4;
  int32 cleanState=5; int32 roomClean=6; int32 roomCleanIndex=7; DevicePointInfo roomNamePost=8;
  CleanPerferenceDataInfo cleanPerfer=9; }  // cleanMode, waterLevel, windPower, twiceClean
```

### 6.4 Rejilla (`mapData.mapData`)

- `sizeX × sizeY` bytes (800 × 800 en tu mapa), con `resolution` = 0,05 m por celda y
  origen en (`minX`, `minY`) = (−20, −20) m.
- Celda `(x, y)` ↔ mundo `(minX + x·res, minY + y·res)`. Las filas crecen hacia arriba,
  así que hay que invertir el eje Y para dibujar.
- Valores:

| Valor | Significado |
|---|---|
| 0 | desconocido / fuera del mapa |
| 1 | suelo sin estancia asignada |
| 2 | (poco frecuente) |
| 10–49 | **suelo de la estancia con ese `roomId`** |
| 60–99 | estancia `valor − 50` **ya limpiada** en la limpieza actual o última (solo en vivo) |
| 255 | pared / obstáculo |

Tu mapa tiene 6 estancias: ids 10, 12, 13, 14, 15 y 17, llamadas "Habitación1" a "Habitación6".

---

## 7. Estancias, programaciones e historial

### 7.1 Estancias ✅

La fuente es `RobotMap.roomDataInfo`, que viene en **los dos** tipos de trama, con
`roomId`, `roomName`, la posición de la etiqueta y las preferencias. No hay un servicio
REST aparte para las estancias.

### 7.2 Programaciones (`getOrder6090`) ✅

```json
{"tag":"sweeper-transmit/to_bind","content":{"control":"getOrder6090","did":<ROBOT_ID>,"orders":[{
  "orderid":1797495967,"enable":1,"repeat":1,"weekday":20,"day_time":555,"mapid":<MAP_ID>,
  "arealist":[],"virwallList":[],
  "roomPer":[{"room_id":10,"room_name":"Habitación1","waterlevel":10,"windpower":2,
              "carpet":0,"twiceclean":1,"cleanmode":0,"room_type":0}, …]}]}}
```

- `day_time` = minutos desde medianoche (555 = 09:15).
- `weekday` = máscara de bits de los días: **bit 0 = domingo, bit 1 = lunes … bit 6 = sábado**.
  La app usa `1 << (Calendar.DAY_OF_WEEK - 1)` y un plan de martes y jueves vale 20 (0b10100). ✅
- `order_name` = nombre del plan. `orderid` = segundos Unix del momento en que se creó.

Crear, cambiar, activar o desactivar (sacado del APK descompilado, `MasterRequest.savePlanTime6090`
con la clase `SubscribeTask6090`; la app reenvía la orden entera, con el mismo `orderid` si cambia
una existente):

```json
{"clientType":"ROBOT","targets":[<ROBOT_ID>],"data":{"control":"setOrder6090","order":{
  "orderid":<segundos Unix>,"order_name":"Noches","enable":1,"repeat":1,"weekday":20,
  "day_time":1290,"mapid":<MAP_ID>,"arealist":[],"virwallList":[],
  "roomPer":[{"room_id":11,"room_name":"Cocina","windpower":2,"waterlevel":10,"twiceclean":0,
              "carpet":0,"cleanmode":0,"room_type":0,"room_material":0,"sweep_mode":0,
              "isDone":false,"isExist":false,"isExpland":false}]}}}
```

Verificado con el robot real (crear un plan desactivado, leerlo con `getOrder6090` y borrarlo). ✅

Borrar: `{"control":"deleteOrder6090","orderid":<id>}`. El robot contesta con un push del mismo
`control` (y `result`); la app vuelve a pedir `getOrder6090`.

- `windpower`: 0–3 (la app propone 1, 2 o 3). `waterlevel`: 0 sin fregar, 10–13 de menos a más.
- Cada estancia tiene sus propios ajustes; la app los edita en la pantalla de la programación
  (`PlanRoomListAdapter`, verificado mirando la app):
  - `cleanmode`: 0 = auto, 1 = solo bordes.
  - `twiceclean`: 0/1, doble pasada.
  - `windpower`: 0 apagada, 1 eco, 2 normal, 3 turbo. `waterlevel`: 10 desactivado, 11–13 baja,
    media, alta (la app muestra 10 como «Desactivado»).
  - `carpet`: 0/1, turbo en alfombras.
  - `sweep_mode`: la app lo calcula al mostrar la estancia: 1 = solo aspirar (agua 0 o 10),
    3 = aspirar y fregar, 2 = solo fregar (solo con depósito de agua sin cubeta de polvo). En
    `setRoomCleanPlan` (limpiar ya) la app manda 0.
  - El orden de `roomPer` es el orden de limpieza (la app deja arrastrar las estancias).

### 7.4 Nombre de las estancias (`setPlanData6090`) ✅

La app (`ActivityCleanPlan.saveCleanPlan` → `MasterRequest.userSelectMapPlan6090`) reenvía el
plan del mapa entero: todas las estancias con su nombre, tipo y material, y las paredes
virtuales:

```json
{"clientType":"ROBOT","targets":[<ROBOT_ID>],"data":{"control":"setPlanData6090",
  "mapid":<mapHeadId>,"mapName":"Casa","virwallList":[],
  "roomInfo":[{"roomID":10,"roomName":"Salón","roomTypeId":0,"roomMaterialId":0,"cleanStatus":0}, …]}}
```

Los datos salen del mapa (`roomDataInfo`: `roomName`, `roomTypeId`, `meterialId`, `cleanState`;
`houseInfos[].maps[].mapName`). La librería solo lo manda si el mapa no tiene paredes virtuales
ni zonas prohibidas (`virtualWalls`, `areasInfo`), porque su conversión a `virwallList` no está
verificada: reenviar la lista vacía las borraría. Verificado con el robot real (renombrar una
estancia, releer el mapa y devolverle su nombre).

### 7.5 Dividir y unir estancias (`splitRoom`, `mergeRooms`) ✅

Del APK (`ActivityCleanPlan.saveSplitRoom` → `MasterRequest.saveSplitRoom`, y `mergeRooms`).
Verificados con el robot real el 18-12-2026 (dividir una estancia, ver las dos en el mapa y
volver a unirlas).

```json
{"clientType":"ROBOT","targets":[<ROBOT_ID>],"data":{"control":"splitRoom",
  "mapId":<mapHeadId>,"roomId":12,"startX":-2.5,"startY":1.0,"endX":0.75,"endY":1.0}}

{"clientType":"ROBOT","targets":[<ROBOT_ID>],"data":{"control":"mergeRooms",
  "mapId":<mapHeadId>,"roomsId":[[12,16]]}}
```

- `startX…endY` en **metros** del mapa: celda × `resolution` + `minX`/`minY`
  (la app redondea a la celda, sin sumar media celda).
- La línea que dibuja el usuario se **prolonga hasta el borde de la estancia**
  (`NewSpliter.findContourLineT`). Antes la app **rellena los huecos** de la estancia
  (muebles, obstáculos): si la línea se corta en el primer obstáculo interior, los extremos no
  tocan el borde y el robot responde `result: -1`. Pasó con la primera versión de la librería.
- La estancia nueva recibe un id libre y **el mismo nombre** que la original; conviene
  renombrarla (§7.4).
- `mergeRooms` solo une estancias que se tocan. La que sobrevive se queda con el id menor.
- El robot contesta con un push del mismo `control` y `result: 0`; el mapa con las estancias
  nuevas llega 2–6 s después (la librería lo vuelve a pedir hasta ver el cambio).
- Tras dividir y volver a unir, el robot se quedó **sin programaciones** (`getOrder6090` devolvía
  `orders: []`); no está claro si las borra el robot al cambiar las estancias o fue otra cosa,
  pero conviene revisarlas después. La tarjeta avisa antes de dividir o unir.

### 7.6 Limpiar zonas: `set_area` + `set_mode` tipo 6 ✅ (desde una limpieza en pausa)

La primera prueba (zonas dentro de `setRoomCleanPlan`, en `arealist`) **no funciona**: el robot
arranca 2 s, da el código 2006 y vuelve a la base. La app (`ActivityCleanAreaEdit.startClean`)
hace dos pasos:

```json
{"clientType":"ROBOT","targets":[<ROBOT_ID>],"data":{"control":"set_area",
  "map_head_id":<mapHeadId>,"clean_plan_id":0,"VirwallCount":1,
  "virwallList":[{"Count":4,"ID":1,"Type":200,
                  "PointList":[{"PointX":"1.0","PointY":"2.0"},{"PointX":"2.0","PointY":"2.0"},
                               {"PointX":"2.0","PointY":"3.0"},{"PointX":"1.0","PointY":"3.0"}]}]}}
```

y después `set_mode` con `type: 6`, `value: 1` (§5.2).

- `Type` 200 = limpiar la zona una vez, 201 = dos pasadas (`GlobalRender.getAreaByteInfo`).
- Puntos en metros del mapa (sin desplazamiento: `pantalla × resolution / screenResolution`),
  **como texto** (`String.valueOf(float)`), rectángulo en sentido antihorario. Hasta 5 zonas.
- `savePrecinctsAreaMap` (smali) arma exactamente este JSON y lo manda por
  `sweeper-transmit/transmit/to_bind`; `startClean` solo manda `set_mode` 6 si el mapa ya tiene
  zonas (`AppCache.areaDatas`).

Resultado con el robot real (18-12-2026, dos zonas distintas): el robot contesta `result: 0` a
`set_area` y a `set_mode`, pasa unos segundos a `workMode` 30 y vuelve a 0 **sin limpiar**.

Captura de la app (logcat del móvil, la app registra lo que envía y recibe), misma zona:

1. Mientras se dibuja la zona, **el robot ya está en `workMode` 35** (zona guardada). No se vio
   qué lo pone ahí: el log se había borrado justo antes.
2. «Hecho»: `set_area` con la zona (`ID` aleatorio como `MapUtils.getRandomId`: 8 bits
   aleatorios << 16 | hora en ms; esquinas arriba-izquierda, abajo-izquierda, abajo-derecha,
   arriba-derecha). Respuesta `result: 0`; sigue en 35.
3. «Limpiar»: `lock_device` y, tras una pantalla informativa, `set_mode` 6/1. El robot pasa a
   30, sale de la base y limpia la zona.

Con la librería (mismo JSON, id y orden de la app, con `lock_device`), el robot contesta
`result: 0` a `set_area` pero **no pasa a 35**, y `set_mode` 6/1 no hace nada o lo deja en 30
unos segundos.

Captura completa (18-12-2026, desde el botón de limpiar, robot en la base con `workMode` 0):

- Elegir «Área» manda `set_mode` tipo 6 **valor 0** (en la app, `stopClean` del modo zona) y
  `get_map`. Añadir el rectángulo manda `lock_device`. «Hecho» manda `set_area` (respuesta
  `result: 0`).
- **El robot sigue en 0 todo el rato, también con la app.** La pantalla de configuración
  saca el modo del `workMode` del robot (`ActivityConfiguration.workStatusToWorkMode`: 30–32
  y 35 → «Área»), así que vuelve a «Auto» y no deja lanzar la zona.
- Conclusión: **ningún mensaje de la app pone el robot en 35**. En la captura buena el robot
  ya venía en 35 de una prueba anterior desde HA (`clean_zone`: 30 un segundo, sale de la
  base, 0; luego `return_to_base` → al volver a la base quedó en 35). 35 se comporta como
  los otros estados de «modo terminado» (14, 29, 40, 85): la app lo trata como parado y,
  con el modo zona, `set_mode` 6/1 desde 35 sí arranca.
- Valores de `set_mode` en la app: 1 arrancar, 0 parar, 3 pausa, 4 elegir modo (p. ej. 5/4
  para espiral).

Pendiente: averiguar por qué desde 0 el robot pasa a 30 y vuelve a 0 al salir de la base.
Las expulsiones de esas pruebas no eran otra sesión, sino la falta de latido (§3.3).

**Resuelto (18-12-2026, 0.2.9).** Lo que decide si la zona arranca es el `workMode` del robot
cuando llega `set_mode` 6/1 (la app manda lo mismo: `PlanAreaAddFragment.startClean` solo hace
`setCleanMode(6, 1)`):

| `workMode` antes de la zona | Resultado |
|---|---|
| 0 en la base | nada, o 30 un instante, sale de la base y vuelve a 0 |
| 0 fuera de la base | nada (tampoco reenviando `set_mode` 6/1) |
| 4 (limpieza de una estancia en pausa) | 30 y limpia la zona; al acabar vuelve a la base ✅ (dos veces) |
| 35 (zona terminada) | 30 y limpia (captura de la app) |

No se ha conseguido llevar el robot a 35 a propósito. Probado, siempre acaba en 0: mandarlo a la
base a mitad de una zona; `set_mode` 6/0 en la base; `set_area` + `set_mode` 6/1 en la base
(30 un instante) seguido de volver a la base. Una zona que empieza desde la estancia en pausa
tampoco manda posición ni recorrido en los mapas (§6.1).

Lo que hace la librería: si el robot no está en 4, 30, 31 o 35, manda limpiar la estancia donde
cae la zona (`setRoomCleanPlan`), espera a que salga de la base (`chargeStatus` 0), la pausa
(`set_mode` 0/2) y después manda `set_area` + `set_mode` 6/1. Hay que esperar a que salga: en
pausa sobre la base (0.2.9 pausaba a los 0,15 s) el robot vuelve a 0 en menos de un segundo y
la zona no arranca. En la prueba (robot en la base) pasó a 30 al segundo, se
mantuvo en 30 ~1:45 con la zona de 1,6 × 1,7 m y volvió a la base (`faultCode` 2102 de camino,
2103 al llegar, `workMode` 0).

- Ni `set_mode` 6/0 antes de `set_area` (lo que manda la app al elegir «Área») ni arrancar
  desde fuera de la base cambian nada si el robot está en 0.
- El robot gasta la zona en cada intento: tras un intento fallido hay que volver a mandar
  `set_area`.

- La zona **se queda guardada** en el mapa (`areasInfo`, tipo 200/201). Mientras esté,
  `setPlanData6090` (cambiar nombres) fallaba porque la librería se negaba a reescribir un mapa
  con zonas. Ahora la librería las borra antes de renombrar.
- Borrar las zonas: `set_area` con `"VirwallCount":0,"virwallList":[]` (comando `clear_zones`).

### 7.3 Historial ✅

```
GET sweeper-report/app/sweeping_info?endTime=<ms>&page=1&pageSize=2000&robotId=<ROBOT_ID>&beginTime=<ms − 60 días>
```

```json
{"code":0,"result":{"cleanTimeSum":685,"totalAreaSum":34120,"pageNum":1,"pages":1,"total":"13",
 "data":[{"id":"…","taskId":"…","taskStatus":1,"beginTime":1797496049,"endTime":1797500842,
          "cleanTime":57,"totalArea":2880,"cleanType":52,"cleanPerfer":2,"waterCtrl":10,
          "sweepOrMopping":0,"mapId":"<MAP_ID>","mapName":"…","roomName":"",
          "sweepImgUrl":"/sweeper-report/robot/nas/downLoad?name=oss-sweeper-report/history/17122026/<ROBOT_ID>/<ROBOT_ID>_<inicio>_<fin>.png"}]}}
```

- La consulta usa milisegundos, pero `beginTime`/`endTime` de cada registro van en **segundos**.
- `totalArea` parece estar en dm² ÷ 100 (2880 ≈ 28,8 m²), por confirmar.
- `taskStatus`: 1 = completada, 2 = interrumpida (por confirmar).
- `cleanPerfer`: potencia (0 apagada, 1 eco, 2 normal, 3 turbo, 4 auto, como `cleanPerference` del estado) ✅.
- `waterCtrl`: agua (10 sin agua … 13 alta, como `waterlevel`) ✅.
- `cleanType` (52 en una limpieza completa) y `sweepOrMopping` (0): sin descifrar.
- `sweepImgUrl` es la dirección de descarga relativa al servidor de imágenes, no solo la ruta: se baja con
  `GET http://web-eu.3irobotix.net:8006/sweeper-report/robot/nas/downLoad?name=oss-sweeper-report/history/….png`.
- ✅ **No es un PNG**, aunque se llame así: `application/octet-stream`, `Content-Disposition: attachment`,
  8–40 KB. Es el **mapa de esa limpieza** en el mismo protobuf que el mapa en vivo (`RobotMap`, §6),
  comprimido con zlib (empieza por `78 9c`; descomprimido, ~870 KB). Trae `mapType: 3`,
  `mapExtInfo.taskBeginDate`/`mapUploadDate` (inicio y fin de la limpieza, en segundos), cabecera de
  800 × 800 celdas a 5 cm, rejilla, estancias con nombre, base, recorrido (`historyPose`) y dónde
  acabó el robot. La app lo dibuja al tocar una limpieza; la librería con `mapdata.history_image`.
- Va por HTTP sin cifrar, así que un Home Assistant con HTTPS no podría pedirlo desde el navegador:
  la integración lo baja, lo dibuja y sirve el PNG en
  `/api/cecotec_conga6090/history_image/<vacuum>?name=<ruta de name>` (con sesión de HA y solo rutas
  `oss-sweeper-report/history/…/<ROBOT_ID>/….png`).

---

## 8. Análisis de los fallos

Primera sesión: 2 min 02 s, login incluido, robot parado en la base. Mapa abierto 11 veces, historial 7 veces y
cambio de plan de estancias.

### 8.1 Lo que se midió

| Operación | n | Mediana | Peor |
|---|---|---|---|
| Ack del servidor (cualquier servicio) | 57 | 46 ms | 54 ms |
| Login | 1 | 176 ms | — |
| Respuesta del robot a comandos | 31 | 100–350 ms | 1,7 s (`selectMapPlan`) |
| Mapa binario tras `get_map`/`getMapAll` | 11 | 0,9 s | 2,5 s |
| Historial (`sweeping_info`) | 7 | 53 ms | 53 ms |

- **Ningún error**: todas las respuestas tienen `code: 0` y `result: 0`, y no quedó ninguna petición sin respuesta.
- **Ningún mapa vacío**: las 12 tramas se descomprimen y traen las 6 estancias y la rejilla completa.

### 8.2 "Solo aparecen 5 limpiezas" → **fallo de la app**

- El servidor devolvió **13 limpiezas** de los últimos 60 días, las 7 veces y en 53 ms.
- La app las filtra en `RecordFragment.parseInfo`: calcula "ahora − 1 mes"
  (`Calendar.add(MONTH, -1)`) y **descarta todo lo anterior**.
- A las 18:29 del 17-12 quedaban justo 5 (19-11, 01-12, 03-12, 10-12 y 17-12), que son
  las 5 imágenes que descargó.
- Es decir, pide 60 días y enseña 30. Los datos están en el servidor.

### 8.3 Mapa o estancias que desaparecen → **no reproducido, pero hay dos causas probables**

En ninguna de las dos sesiones desapareció el mapa: los 43 mapas capturados traen las 6
estancias. Pero las capturas y el APK muestran dos mecanismos que lo explican.

1. **Expulsiones `kick_out`** (✅ segunda captura).
   - El servidor cerró la sesión de la app **dos veces en 4 minutos**, en plena limpieza.
   - La app tarda 1–8 s en reconectar con `login_token`, y en una de ellas abrió una
     conexión que cerró a los 4 s.
   - Mientras está desconectada no recibe mapa ni estado. Tras reconectar tiene que volver
     a pedirlo todo, y si en ese momento el robot no contesta, se queda en blanco.
   - Es la explicación más probable de los "a veces desaparecen": **lo provoca el servidor,
     y la app no lo gestiona bien.**
2. **El servidor no guarda el mapa**: cada `get_map` lo genera el robot en ese momento.
   - Si el robot está dormido, con mala Wi-Fi o desconectado, el servidor responde OK pero
     **no llega ninguna trama**.
   - La app no guarda una copia del último mapa bueno, así que se queda sin mapa y sin
     estancias, porque las estancias van dentro del mapa.
3. **La app pide el mapa una y otra vez**: 11 mapas en 2 minutos estando parado, más un
   `lock_device` cada pocos segundos, aunque el robot ya los manda solo mientras limpia.
4. **El servidor no es lento**: las respuestas que dependen solo de él tardan < 60 ms.

**Conclusión:**

- El **servidor responde rápido** y nunca devolvió mapas vacíos ni errores.
- Sí provoca desconexiones (`kick_out`), y el mapa depende de que el robot conteste.
- **El fallo visible es de la app**: no aguanta bien las reconexiones y no guarda el último
  mapa y las últimas estancias válidos.
- Causa de los `kick_out`: el motivo va en el aviso (§3.3). 1 = no llegó el latido, 4–5 = otra
  sesión con la misma cuenta.

**Consecuencia para Home Assistant:**

- guardar siempre el último mapa y la última lista de estancias válidos, también en disco;
- reconectar tras `kick_out` con espera;
- aprovechar los mapas y estados que llegan solos y no pedir en bucle;
- usar el estado del servidor (`get_user_bind.stats`) si el robot no contesta;
- usar una cuenta aparte para HA con el robot compartido.


---

## 9. Proyecto de referencia

[alemuro/ha-cecotec-conga](https://github.com/alemuro/ha-cecotec-conga) (MIT) es para la
**Conga 5290** y usa un backend **distinto**: AWS Cognito + AWS IoT Device Shadow/MQTT.
El 6090 aparece en su lista de modelos no soportados. **No comparte backend** con este
protocolo 3irobotix, así que solo sirve como referencia de estructura de una integración de HA.

---

## 10. Reglas de uso razonable (para la librería y la integración)

- Una sola conexión WebSocket por instancia; reconectar con espera exponencial.
- Estado: aprovechar los push. Si hay que pedirlo, **como mucho cada 30–60 s**.
- Mapa: pedirlo al arrancar y al terminar una limpieza. Mientras limpia llega solo cada ~10 s.
  Nunca en bucle.
- Tras `kick_out`, reconectar con espera (≥ 10 s, exponencial) para no expulsar a la app del móvil.
- No enviar `lock_device` en bucle. Su efecto exacto está por confirmar: la app lo manda al
  abrir pantallas.
