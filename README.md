# Cecotec Conga 6090 → Home Assistant

Cliente no oficial para la **Cecotec Conga 6090**. Usa la misma nube que la app oficial
(plataforma 3irobotix) para que puedas manejar el robot desde Home Assistant.

- [API.md](API.md): el protocolo, documentado a partir de capturas de la app.
- `conga6090/`: librería Python asíncrona (aiohttp) y CLI de prueba.
- `custom_components/cecotec_conga6090/`: integración de Home Assistant. La librería está dentro, en `conga6090/`.

> No está afiliado a Cecotec. Úsalo bajo tu responsabilidad.

## Librería

```python
import aiohttp
from conga6090 import CongaClient

async with aiohttp.ClientSession() as session:
    async with CongaClient(session, "correo@ejemplo.com", password) as client:
        robot_id = client.bind_list[0]
        status = await client.get_status(robot_id)      # estado, batería...
        rooms = await client.get_rooms(robot_id)        # estancias del mapa
        png = (await client.get_map(robot_id)).render_png()
        await client.clean_rooms(robot_id, [12])        # una estancia
        await client.clean_all(robot_id)                # toda la casa
        await client.pause(robot_id)
        await client.resume(robot_id)
        await client.return_to_base(robot_id)
        token, user_id = client.token, client.user_id   # para reconectar sin contraseña
```

Funcionamiento:

- **Una conexión WebSocket por cliente.** Con `auto_reconnect=True`, si se corta o el
  servidor manda `kick_out`, vuelve a entrar con el token, esperando de 10 s a 5 min.
  Manda el latido de la app (`heart-beat` cada 15 s): sin él el servidor echa a los ~50 s.
- **Avisos sin consultar.** `add_listener(cb)` recibe `status`, `map`, `pose`, `kicked`...
  Mientras limpia, el robot manda solo el estado, el mapa (cada ~10 s) y su posición.
- **Límite de consultas.** `get_status` y `get_map` no preguntan al robot más de una vez
  cada 30 s (`min_query_interval`): si se llama antes, devuelven el último valor.
- **Mapas vacíos.** Se rechazan: `client.maps` guarda siempre el último mapa válido.

## CLI de prueba

Instalación, desde la raíz del repositorio:

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev]"
```

Órdenes:

| Orden | Qué hace |
|---|---|
| `login` | Pide usuario y contraseña, inicia sesión y guarda el token |
| `status` | Estado y batería |
| `rooms` | Estancias (id y nombre) |
| `map --out mapa.png` | Guarda el mapa en PNG |
| `history --days 60` | Historial completo (la app solo enseña 30 días) |
| `clean` | Limpia toda la casa (pide confirmación) |
| `clean --room 12 [--room 13]` | Limpia solo esas estancias (pide confirmación) |
| `pause` / `resume` / `home` | Pausar / reanudar / volver a la base |
| `stop` | Parar (sin verificar) |
| `logout` | Borra la sesión local |

Ejemplo: `.venv\Scripts\python -m conga6090 status`.

Contraseña y sesión:

- La **contraseña** se pide con `getpass` (no se ve al escribir) solo cuando no hay un token
  válido, y **no se guarda nunca**.
- El **token** se guarda fuera del proyecto, en `%USERPROFILE%\.conga6090\session.json`.
- El correo se puede dar con `--user` o con la variable `CONGA6090_USER`.
- Entre consultas (`status`, `rooms`, `map`, `history`, `devices`) la CLI espera al menos
  30 s, también entre ejecuciones distintas.

> **Cuidado:** si inicias sesión en la CLI con la misma cuenta que el móvil, el servidor
> puede echar a la app (`kick_out`, ver API.md §3.3), y al revés.

## Integración de Home Assistant

### Instalar (tienda de integraciones / HACS, como repositorio personalizado)

1. En Home Assistant, abre la tienda de integraciones (HACS).
2. Menú ⋮ → **Repositorios personalizados** → pega
   `https://github.com/pablolvega/ha-cecotec-conga6090`, categoría **Integración** → **Añadir**.
   (La tienda solo ve repositorios públicos.)
3. Busca **Cecotec Conga 6090** → **Descargar**.
4. Reinicia Home Assistant.
5. **Ajustes → Dispositivos y servicios → Añadir integración → Cecotec Conga 6090** y escribe
   el correo y la contraseña de tu cuenta Cecotec. La contraseña solo se escribe ahí: queda
   guardada en la configuración interna de HA, no en este repositorio.

Sin la tienda: copia `custom_components/cecotec_conga6090` en `/config/custom_components/`
y reinicia.

> **Usa una cuenta aparte para Home Assistant.** El servidor de Cecotec solo admite una
> sesión de app por cuenta. Si HA y el móvil comparten cuenta, se expulsan mutuamente
> (`kick_out`). Crea otra cuenta en la app y comparte con ella el robot desde la cuenta
> principal.

### Qué crea

| Entidad | Qué es |
|---|---|
| `vacuum.<robot>` | Empezar (toda la casa) / reanudar, pausar, parar, volver a la base |
| `sensor.<robot>_bateria` | Batería (%) |
| `sensor.<robot>_estado` | En la base, limpiando, en pausa, volviendo… |
| `sensor.<robot>_tiempo_de_limpieza`, `..._superficie_limpiada` | Datos de la limpieza en curso |
| `button.<robot>_limpiar_<estancia>` | Uno por estancia: limpia solo esa |
| `image.<robot>_mapa` | Mapa con estancias, base, robot y recorrido |
| `button.<robot>_actualizar_mapa`, `sensor.<robot>_codigo_de_estado` | Diagnóstico |
| `sensor.<robot>_planes` | Programaciones activas guardadas en el robot; la lista completa (días, hora, estancias, potencia, agua) va en el atributo `planes` |
| `sensor.<robot>_proximo_plan` | Cuándo empieza la próxima limpieza programada |
| `calendar.<robot>_planes` | Las programaciones en el calendario de HA |
| `binary_sensor.<robot>_problema` | Encendido si el robot avisa de un fallo (cepillo atascado, depósito lleno…); los mensajes como «cargando» no cuentan. Atributos `codigo`, `tipo`, `error` |
| `sensor.<robot>_error` | Qué le pasa, en texto («Cepillo central bloqueado», «Depósito de agua vacío»…) o «Sin errores» (API.md §4.4) |
| `sensor.<robot>_mensaje` | Mensaje de estado del robot: «Cargando», «Limpieza terminada: vuelve a la base»… |
| `switch.<robot>_plan_<nombre>` | Uno por programación: activarla o desactivarla (aparecen y desaparecen solos) |
| `text.<robot>_nombre_de_<estancia>` | Uno por estancia: escribir un nombre nuevo lo cambia en el robot (y en la app) |
| `select.<robot>_nivel_de_agua` | Agua por defecto (sin agua, baja, media, alta). La potencia es la `fan_speed` del aspirador |
| `button.<robot>_poner_en_hora` | Pone en hora el robot (también se hace solo, ver abajo) |
| `binary_sensor.<robot>_sesion_en_la_nube` | Conectado a la nube; atributos `otra_sesion` (la app te ha echado), `reintento_en_s` |

Funcionamiento:

- **Estado:** se consulta cada 60 s (configurable entre 30 y 60 s en *Configurar*). Además,
  los cambios que avisa el robot llegan al momento, sin consultar.
- **Mapa:** se pide al arrancar, al terminar cada limpieza y, como mucho, cada hora.
  Mientras limpia, el robot lo envía solo cada ~10 s.
- **Programaciones:** se leen al arrancar, tras cada cambio hecho desde HA y, como mucho, una
  vez por hora (`getOrder6090`). Desde la 0.1.4 se pueden crear, cambiar, activar y borrar
  (ver abajo). Si las cambias en la app, HA lo verá en la siguiente lectura (o con
  **Actualizar mapa**/recargar la integración).
- **Hora del robot:** el robot no cambia solo de horario de verano a invierno; la app lo pone
  en hora (`set_time`) cada vez que se abre. HA lo hace igual, con la hora y la zona horaria de
  HA: al arrancar, en la primera consulta tras el cambio de hora (en un minuto como mucho) y una
  vez al día. Así las programaciones empiezan a su hora sin abrir la app.
- **Nombre de las estancias:** se cambian con las entidades `text`, la acción `rename_room` o la
  tarjeta. Por seguridad, si el mapa tiene paredes virtuales o zonas prohibidas, se rechaza
  (hay que hacerlo desde la app): reenviarlas no está verificado y se podrían borrar. Las zonas
  de limpieza que se quedan guardadas en el mapa se borran solas antes de renombrar.
- **Mapa y estancias de respaldo:** se guarda siempre el último mapa válido y la última
  lista de estancias, también tras reiniciar HA. Un mapa vacío o un error nunca los sustituye.
- **Varias estancias a la vez**, desde una automatización:

  ```yaml
  action: vacuum.send_command
  target:
    entity_id: vacuum.conga_6090
  data:
    command: clean_rooms
    params:
      rooms: ["Habitación1", 13]
  ```

- **Programaciones desde HA** (acciones de la integración, con el aspirador como destino):

  ```yaml
  # Crear (o, con "plan", reemplazar una existente por nombre o id)
  action: cecotec_conga6090.save_plan
  target:
    entity_id: vacuum.conga_6090
  data:
    name: Noches
    time: "21:30:00"
    days: [tuesday, thursday]
    rooms: ["Cocina", 13]      # sin "rooms" = toda la casa
    wind_power: 2              # opcionales; sin ellos, los de cada estancia
    water_level: 10            # 0 sin fregar, 10–13
    twice_clean: false
    room_settings:             # opcional: ajustes de cada estancia (mandan sobre los de arriba)
      - {room: "Cocina", wind_power: 3, water_level: 13, twice_clean: true,
         clean_mode: 1, carpet_boost: true}   # clean_mode 0 auto, 1 solo bordes
  ---
  action: cecotec_conga6090.delete_plan
  target:
    entity_id: vacuum.conga_6090
  data:
    plan: Noches
  ---
  action: cecotec_conga6090.rename_room
  target:
    entity_id: vacuum.conga_6090
  data:
    room: Habitación1
    name: Salón
  ```

- **Más acciones** (todas con el aspirador como destino; coordenadas en **mm** del mapa, eje Y
  hacia arriba, las mismas que el atributo `rooms` de la imagen):

  | Acción | Qué hace |
  |---|---|
  | `cecotec_conga6090.clean_rooms` | Limpiar estancias con potencia (`wind_power` 0–3), agua (`water_level` 10–13) y doble pasada |
  | `cecotec_conga6090.split_room` | Dividir una estancia con una línea `[[x1, y1], [x2, y2]]`; se alarga hasta las paredes |
  | `cecotec_conga6090.merge_rooms` | Unir dos o más estancias vecinas |
  | `cecotec_conga6090.clean_zone` | Limpiar rectángulos `[x1, y1, x2, y2]` (hasta 5). Si el robot está parado, primero arranca y pausa la limpieza de la estancia de la zona, porque el robot solo acepta zonas desde una limpieza en pausa (API.md §7.6) |
  | `cecotec_conga6090.get_history` | Historial de limpiezas (devuelve datos; `days`, por defecto 30): inicio, fin, duración, superficie, resultado, potencia (`fan_speed`), agua (`water`), mapa y la imagen de la limpieza (`image`, se ve en `/api/cecotec_conga6090/history_image/<vacuum>?name=<image>`) |
  | `vacuum.send_command` `clear_zones` | Borrar las zonas de limpieza guardadas en el mapa |
  | `vacuum.send_command` `robot_command` | Para depurar: manda un comando tal cual al robot (`params: {"control": "get_status"}`) y deja la respuesta en el log |

  Tras dividir o unir estancias, revisa las programaciones: en una prueba el robot se quedó sin
  ellas.

### La app del móvil y Home Assistant a la vez

La nube de Cecotec solo admite **una sesión por cuenta**. Cuando la app se conecta, echa a HA
(`kick_out`), y la app vuelve a conectarse sola cada vez que la echan, así que no pueden estar
conectadas las dos a la vez, y la app no permite compartir el robot con otra cuenta.

Lo que hace la integración (desde la 0.1.6):

- Desde la 0.2.7 manda el latido de la app y mira el motivo del `kick_out`: solo espera si es
  otra sesión (motivos 4 y 5). Antes el servidor la echaba a los ~50 s de cada conexión por no
  mandar el latido, y eso se confundía con la app abierta.

- Si la echan, espera antes de volver a conectarse (1 min, luego 2, 4… hasta 30 min) en vez de
  pelearse con la app. `binary_sensor.<robot>_sesion_en_la_nube` lo muestra y la tarjeta avisa.
- Una orden tuya (limpiar, renombrar, programar…) **se conecta en el momento**, sin esperar,
  y entonces es la app la que pierde la sesión. Mientras espera, el robot sigue disponible con
  su último estado conocido (desde la 0.2.5), para que esas órdenes se puedan mandar.
- Con la app cerrada (no en segundo plano) todo funciona normal.

En resumen: se puede usar la app de vez en cuando, pero mientras esté abierta HA no recibe el
estado; si quieres usar sobre todo HA, cierra la app del todo.

### Tarjeta del mapa (incluida)

La integración trae su propia tarjeta, `custom:conga-map-card`, sin instalar nada más (se carga
sola al arrancar HA). Tiene:

- Mapa con las estancias en colores y sus nombres, la base, el robot y el recorrido; zoom con
  los botones, pellizcando o con Ctrl + rueda.
- **Estancias:** tocarlas en el orden de limpieza, elegir potencia, agua y doble pasada, y limpiar.
- **Zona** (experimental), **Dividir** (tocar la estancia y arrastrar una línea), **Unir**
  (tocar vecinas) y **Nombre**.
- Estado, batería, superficie y tiempo; empezar, pausar, detener y volver a la base.
- Sin mapa (robot nuevo o mapa borrado), **Empezar** arranca igualmente: el robot crea el mapa en
  esa primera limpieza y la tarjeta lo va dibujando.
- Pestañas de **Programaciones** (activar, crear, editar, borrar; en cada una, el orden de las
  estancias y, en cada una, modo (auto o bordes), potencia, agua, doble pasada y turbo en
  alfombras, como en la app; arriba, la próxima limpieza programada) e **Historial** (30 días). Al tocar una limpieza se abre su detalle,
  como en la app: el mapa de esa limpieza, inicio y fin, duración, superficie, resultado,
  potencia y agua.

Panel → **Editar** → **Añadir tarjeta** → *Manual*:

```yaml
type: custom:conga-map-card
entity: vacuum.conga_6090
```

Queda mejor en una vista de tipo **Panel** (una sola tarjeta a todo el ancho). Es un diseño
propio: no usa logos, iconos ni textos de la app oficial.

### El mapa en un panel (imagen)

Panel → **Editar** → **Añadir tarjeta** → **Imagen** (o **Entidad de imagen**) → entidad
`image.<robot>_mapa`. En YAML:

```yaml
type: vertical-stack
cards:
  - type: tile
    entity: vacuum.conga_6090
    features:
      - type: vacuum-commands
        commands: [start_pause, stop, return_home]
  - type: picture-entity
    entity: image.conga_6090_mapa
    show_state: false
    show_name: false
  - type: grid
    columns: 3
    square: false
    cards:
      - type: button
        entity: button.conga_6090_limpiar_habitacion1
        show_state: false
        tap_action: {action: toggle}
      # … una por estancia
```

Los `entity_id` exactos están en **Ajustes → Dispositivos → Conga 6090**.

### Mapa interactivo (Xiaomi Vacuum Map Card)

Desde la 0.1.2, `image.<robot>_mapa` lleva los atributos que usa la tarjeta
[Xiaomi Vacuum Map Card](https://github.com/PiotrMachowski/lovelace-xiaomi-vacuum-map-card)
(se instala desde la tienda de integraciones/HACS, sección *Frontend*):

- `calibration_points`: 3 puntos que emparejan coordenadas del robot con píxeles del PNG.
  Las coordenadas del robot van en **milímetros** del mapa (eje Y hacia arriba) y se
  recalculan cada vez que cambia el mapa (el PNG se recorta al contenido).
- `rooms`: por id de estancia, `name`, `outline` (contorno en mm, sacado de `roomChain` y
  simplificado) y `x`/`y` de la etiqueta. Es el mismo formato que el «Xiaomi Cloud Map
  Extractor», así que el botón del editor de la tarjeta que genera la configuración de
  estancias funciona.

Ninguno de los dos se guarda en el historial.

```yaml
type: custom:xiaomi-vacuum-map-card
entity: vacuum.conga_6090
vacuum_platform: send_command
map_source:
  camera: image.conga_6090_mapa
calibration_source:
  camera: true
map_modes:
  - name: Estancias
    icon: mdi:floor-plan
    selection_type: ROOM
    max_selections: 10
    repeats_type: NONE
    service_call_schema:
      service: vacuum.send_command
      service_data:
        command: clean_rooms
        params:
          rooms: "[[selection]]"
      target:
        entity_id: "[[entity_id]]"
    predefined_selections:
      # copia aquí id, outline y label de cada estancia (atributo rooms de la imagen,
      # o el botón del editor de la tarjeta que los genera)
      - id: 10
        outline: [[-1200, 800], [300, 800], [300, -900], [-1200, -900]]
        label: {text: Salón, x: -400, y: 0, offset_y: 35}
```

Para limpiar una zona dibujada (rectángulo) usa `clean_zone` (ver arriba y API.md §7.6).

## Pruebas

```powershell
.venv\Scripts\python -m pytest
```

- `tests/test_client.py` prueba el cliente contra un servidor WebSocket simulado, sin
  conectarse a Cecotec.
- `tests/ha/` prueba la integración en un Home Assistant de pruebas, también con la nube
  simulada. Necesita Python 3.14 y `pytest-homeassistant-custom-component`; si no están
  instalados, se salta.
- `tests/test_captures.py` compara la librería con las capturas reales de `captures/`
  (fuera de git) y se salta si no existen. Comprueba que las órdenes que genera coinciden
  byte a byte con las de la app.

## Estado

| Función | Estado |
|---|---|
| Login, token, reconexión | ✅ verificado en captura |
| Estado, batería, mapa, estancias, historial | ✅ verificado |
| Limpiar toda la casa, pausar, reanudar, volver a base | ✅ verificado |
| Limpiar una o varias estancias | ✅ va directo a la estancia elegida; falta ver que al terminar vuelve a la base |
| Parar | 🧪 sin verificar |
| Limpiar una zona dibujada en el mapa | ❌ el robot acepta `set_area` + `set_mode` 6 pero no limpia (API.md §7.6) |
| Dividir y unir estancias | ✅ verificado |
| Cambiar nombre de estancias | ✅ verificado (también con zonas guardadas en el mapa) |
| Programaciones (leer, crear, activar, borrar) | ✅ verificado |
| Convivir con la app abierta | ⚠️ una sesión por cuenta: HA espera y las órdenes reconectan (ver arriba) |
