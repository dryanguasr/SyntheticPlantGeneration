# Cosecha de una uchuva de campo con el CAD V8 en Gazebo

En cuatro ejecuciones independientes del 22 de diciembre de 2026 se probó
si el mecanismo virtual podía desprender un capacho identificado por su
nudo, retenerlo, retirarlo y depositarlo en la cesta. Tres trayectorias
alineadas terminaron con el capacho en la cesta. Al desplazar la primera
trayectoria 4 cm, el sistema rechazó la activación y el capacho permaneció
en la planta.

El experimento usa el CAD equipado y los dos complementos nativos de
`Robot-Cosechador`. La posición del objetivo se conoce por el árbol.
La base, las ruedas, el brazo y la pinza siguen una trayectoria prescrita.
Gazebo resuelve las uniones, la caída libre y el contacto con la cesta y
el suelo. La prueba es virtual y no accede al robot físico.

## Preparar dos plantas

Las plantas son las de [Copas por estratos](comparacion_fotografica_uchuva.md#copas-por-estratos).
Para reproducir las entradas basta con generar y ajustar la morfología,
sin producir imágenes. En PowerShell, desde el repositorio, con Blender
5.1.2 en `PATH` y directorios nuevos, se usaron estos parámetros.

```powershell
$campo = 'outputs/field_harvest_1222'
python scripts/generate_field_plant.py --seed 17 --training v --canopy layered --vigor 0.75 --light-azimuth-deg 225 --output "$campo/v"
blender --background --factory-startup --python-exit-code 1 --python scripts/refine_field_plant.py -- --plant "$campo/v/morphology_tree_seed_17.json" --clearance --trials 160 --lod 2 --output "$campo/v_aj"
python scripts/generate_field_plant.py --seed 42 --training planar --canopy layered --vigor 1 --light-azimuth-deg 225 --output "$campo/planar_narrow"
blender --background --factory-startup --python-exit-code 1 --python scripts/refine_field_plant.py -- --plant "$campo/planar_narrow/morphology_tree_seed_42.json" --clearance --trials 160 --lod 2 --output "$campo/planar_narrow_aj"
```

En ambas plantas el ajuste fue aceptado y `mesh_validation` fue `valid`.
Si ya se tienen los árboles ajustados y su carpeta `gazebo/` con `model.sdf`,
`identity.json` y `meshes/`, se puede empezar directamente desde ahí.
Los SHA-256 de morfología en `identity.json` identifican las entradas medidas.

| Carpeta | SHA-256 |
|---|---|
| `v_aj` | `86810829e819397950d7a8e01a290c8e49043d0a07769dd40964b8de3ef827e1` |
| `planar_narrow_aj` | `d5aac103ad8524b91259592082df136158c11e4eb1779e3010f8b21259fc09ed` |

## Preparar el simulador

Se usó Ubuntu 24.04 en WSL, Gazebo Harmonic 8.14.0, Python 3 del sistema
con `gz.transport13` y `gz.msgs10`, CMake, compilador C++17 y bibliotecas
de desarrollo `gz-sim8`, `gz-plugin2`, `gz-transport13` y `gz-msgs10`.
La prueba funciona sin GUI, ROS, cámara ni sensores de percepción.

Se necesita una copia local de `Robot-Cosechador` con sus módulos Python,
`configs/harvest_pilot_v8.json`, `gazebo/harvest_system/` y el CAD
ya preparado en `outputs/cad_v8_equipped/`. Esa carpeta debe incluir
`profile.json`, `derivation.json`, `model.sdf` y `assets/`.
El CAD y los binarios se mantienen fuera de este repositorio.
La copia del robot tenía cambios locales sobre `192ea167`. Su perfil
resuelto fue `92c0bb64ffba56d91511c3c041fc1f29fd7b6aec508fa877a5fb507e44fb60b9`.

En Bash desde la raíz del generador, ajustar las dos primeras rutas si
los proyectos están en otras ubicaciones. `campo` debe señalar la carpeta
que contiene los dos árboles ajustados. Usar un `salida` nuevo para
cada repetición y mantener las rutas fijas tras preparar las escenas.

```bash
robot=/mnt/c/dev/Robot-Cosechador
campo=/mnt/c/dev/SyntheticPlantGeneration/outputs/field_harvest_1222
salida="$campo/robot"
cmake -S "$robot/gazebo/harvest_system" -B "$salida/plugins" -DCMAKE_BUILD_TYPE=Release
cmake --build "$salida/plugins" --target UchuvaHarvestSystem UchuvaHarvestDemoPlaybackSystem -j 2
```

## Repetir los cuatro ensayos

Cada invocación crea una copia de las mallas vegetales y separa en ella
las caras del capacho elegido. El corte parte el pedicelo en su punto medio.
El resto de la planta mantiene sus coordenadas y sus tutores. Se selecciona
el órgano por `unit_id`. Al omitir `--unit-id`, el planificador busca
un pedicelo exterior, con el punto de corte entre 32 y 72 cm del suelo,
dentro de los límites articulares muestreados.

```bash
ensayo_cosecha() {
    local planta="$1" caso="$2" objetivo="$3"
    shift 3
    python3 -B scripts/field_harvest_trial.py prepare \
        --plant "$campo/$planta" --robot-root "$robot" --output "$salida/$caso" \
        --unit-id "$objetivo" "$@" &&
    gz sdf -k "$salida/$caso/world.sdf" &&
    python3 -B scripts/field_harvest_trial.py run \
        --package "$salida/$caso" --plugin-dir "$salida/plugins"
}
objetivo_v=axis_0_0_branch_0_branch_1_node_5_reproductive_unit
ensayo_cosecha v_aj v17_01 "$objetivo_v"
ensayo_cosecha v_aj v17_02 axis_0_0_branch_0_branch_1_node_1_reproductive_unit
ensayo_cosecha planar_narrow_aj esp42_01 axis_0_0_branch_1_branch_0_node_7_reproductive_unit
ensayo_cosecha v_aj v17_miss "$objetivo_v" --negative-control
```

`prepare` escribe `world.sdf`, `plan.json`, `trajectory.tsv`, `commands.tsv`
y `plan_poses.json`. Este último muestra solo los puntos de paso y conserva
el capacho en su posición inicial. `run` inicia el servidor de Gazebo
en una partición propia y registra las observaciones en el mismo directorio.

| Archivo | Uso |
|---|---|
| `server.log` | Versión de Gazebo, complementos, errores y motor físico. |
| `events.jsonl` | Solicitudes, respuestas, motivos y posición de la pinza. |
| `telemetry.jsonl` | Estados del fruto, padre de la unión, poses y errores con tiempo simulado. |
| `native_motion.tsv` | Pose de la base y posición y velocidad de diez articulaciones tras el paso físico. |
| `poses.json` | Poses mundiales de los 29 eslabones calculadas por cinemática directa sobre las observaciones. La pose del fruto usa la muestra más próxima, con su tiempo real de simulación en `fruit_time_s`. |
| `summary.json` | Criterios, resultado, identificadores y huellas de los complementos y la telemetría. |

Las poses se expresan en metros y cuaterniones `[x, y, z, qx, qy, qz, qw]`.
Hay 662 cuadros de reproducción por caso. Las fases de movimiento
proceden del plan. El cambio de unión y el depósito se verifican en
la telemetría. La prueba consume cerca de 9 MiB por caso, sin vídeo.

## Resultados medidos

Cada trayectoria dura unos 34,2 segundos simulados. En los tres ensayos
alineados la pinza estaba abierta al activar el mecanismo. El recorrido
de la mordaza fue de 5,508 mm. El complemento registró 0,668 s de cierre
estable antes de aceptar el corte y confirmó la unión a la herramienta a
los 11,220 s. La retención observada duró 13,676 s. El desplazamiento es
la máxima distancia del centro del capacho a su posición inicial mientras
estuvo unido a la herramienta.

| Caso | Apariencia del capacho | Desplazamiento | Liberación | Reposo final en cesta |
|---|---|---:|---:|---:|
| `v17_01` | Verde inflado | 39,51 cm | 24,968 s | 4,888 s |
| `v17_02` | Amarillo paja | 41,01 cm | 24,964 s | 9,100 s |
| `esp42_01` | Verde inflado | 44,78 cm | 24,968 s | 5,616 s |
| `v17_miss` | Verde inflado | Sin retención | Rechazada | Sin depósito |

Para aprobar el depósito se verifica que la unión haya desaparecido,
que la esfera de colisión y la malla del capacho estén dentro de la cesta
con la tolerancia de contacto de 4 mm del robot y que la velocidad relativa
a la base sea como máximo 0,035 m/s durante al menos los últimos 0,7 s.
La tabla da la menor duración final de las dos comprobaciones.

El control desplazó toda la trayectoria 40 mm en X. El límite de corte
siguió en 20 mm y la tolerancia de orientación en 0,03 rad. El motivo de
rechazo fue `cut_point_out_of_range` al activar la pinza. Las órdenes de
corte y liberación también fueron rechazadas. El fruto siguió unido a
la planta en las 663 muestras listas del control. En este caso
`passed=true` representa el rechazo esperado y `harvest_passed=false`
indica que no hubo cosecha.

El comprobador inicial de `v17_01` marcó fallo al recibir el evento de
inicialización del complemento antes de las órdenes de la pinza. Se
conservó el primer `summary.json`. La auditoría corregida verificó la
secuencia y los resultados en los mismos registros y escribió `audit.json`.
Para reevaluar otra ejecución que aún no tenga ese archivo se puede usar
`python3 -B scripts/field_harvest_trial.py audit --package "$salida/v17_02"`.

La preparación inicial leyó parámetros de un ensayo V8 anterior. El
script definitivo los obtiene del proyecto del robot. Se compararon los
cuatro paquetes preparados de nuevo y las mallas, trayectorias y órdenes
coincidieron byte a byte. El SDF también coincidió al normalizar la ruta
del directorio de salida.

## Alcance

- El paso de 4 ms corresponde a la reproducción prescrita con suspensión
  fija. La base y las articulaciones se reposicionan cada paso. Quedan
  pendientes el control por esfuerzos, el deslizamiento y la estabilidad
  de una conducción autónoma.
- Se modelaron el corte ideal y la retención mediante una unión rígida.
  La masa de 6 g es una estimación de ingeniería. La colisión dinámica
  usa una esfera. Faltan fuerzas de agarre, resistencia del pedicelo y
  deformación del capacho.
- En la copia del ensayo solo quedan colisiones de suelo, cesta y fruto
  seleccionado. Se observó solapamiento de la pinza con follaje en el
  acercamiento a la V. El movimiento no certifica paso libre entre
  hojas, ejes o tutores. El SDF estático original conserva sus colisiones.
- La elección usó geometría conocida y objetivos alcanzables. Quedan
  pendientes detección, planificación entre obstáculos y validación en
  cultivo. La apariencia del capacho no determina la madurez agronómica.

## Reproducir el ciclo en 3D

El tramo de cosecha del montaje de 31,2 s corresponde a `v17_01`. Se eligió por la
visibilidad de la pinza entre las hojas. La secuencia de siete planos
usa las poses observadas, con interpolación de posición y rotación.
El suelo de cuadrícula, las sombras y las cámaras pertenecen al
reproductor gráfico. El montaje acelera el traslado y ralentiza la
caída. Las imágenes sirven para inspección visual y quedan excluidas
de la evaluación de sensores o tiempos.

Desde la raíz del repositorio en Ubuntu con EGL, OpenGL, Assimp, OpenCV,
TinyXML2, Eigen, JsonCpp y FFmpeg disponibles, se puede recrear el clip
sin rótulos. Ajustar `world`, `poses` y `textures` en una copia del ejemplo
si no se trabaja con las rutas de la guía. Verificar que el directorio de
ejecución contiene el SDF, las mallas y las poses del mismo ensayo. El
ejemplo presupone el objetivo, la posición del carro y los tiempos de
`v17_01`. Para otros casos hay que reencuadrar y revisar los tiempos.

```bash
set -o pipefail
g++ -std=c++17 -O2 scripts/harvest_pose_replay.cc -o "$salida/replay" \
    $(pkg-config --cflags --libs assimp opencv4 tinyxml2 egl gl eigen3 jsoncpp)
"$salida/replay" examples/field_harvest_camera.json | \
    ffmpeg -n -f rawvideo -pix_fmt bgr24 -s 1080x1920 -r 30 -i - \
    -c:v libx264 -pix_fmt yuv420p -crf 17 -movflags +faststart "$salida/v17_01.mp4"
```

El clip de ese ejemplo tiene 432 fotogramas en 14,4 s.
También incluye fotos de entrenamiento, las vistas de Blender y una
visualización de los píxeles de capachos de la vista frontal. El archivo
final, la pista instrumental original y las fotografías se conservan
localmente fuera del repositorio.

## Uchuva · Del campo a la pinza

La edición de 90 s (1080 × 1920, 30 fps) compara cinco fotos de
entrenamiento con la arquitectura por estratos y la superficie
`field_v3`. Se usa el mismo recorte relativo en los dos lados de cada
comparación. El encuadre aproxima la referencia sin registrar las plantas
píxel a píxel. Las tomas de campo proceden de la recolección de septiembre.

| Tiempo del Reel | Qué observar |
| --- | --- |
| 00:00–00:10 | Detalle en campo y anticipo de la pinza virtual. |
| 00:10–00:20 | Contorno del capacho y pliegues de la hoja en las fotos 0163 y 0221. |
| 00:20–00:40 | Espaldera plana, vista de hilera y frontal en V. |
| 00:40–00:50 | Máscara frontal y cambio de cámara sobre el mismo capacho. |
| 00:50–01:20 | Diez planos interpolados del ciclo de `v17_01`. |
| 01:20–01:30 | Suma de los tres ensayos alineados, control `v17_miss` y cierre. |

En la frontal de 1280 × 720 hay 54 capachos con al menos un píxel de
máscara entre los 75 de la planta. La instancia 7 de `capture.json`, objetivo
de `v17_01`, ocupa un solo píxel en (683, 546) desde la esquina superior
izquierda. La marca se amplía para que se distinga en pantalla. El robot
recibió la posición del árbol antes de ejecutar la trayectoria. La máscara
es una anotación de Blender y la madurez queda como desconocida.

Para recrear los dos acercamientos con el árbol en V de la primera sección,
usar los recursos locales de [la guía de comparación](comparacion_fotografica_uchuva.md).
En PowerShell, con `$campo` definido como arriba, se pueden generar en
directorios nuevos.

```powershell
$detalle = @('--plant', "$campo/v_aj/morphology_tree_seed_17.json", '--surface', 'field_v3',
    '--assets', 'outputs/assets_cache/polyhaven', '--device', 'OPTIX', '--view', 'detail',
    '--width', '1664', '--height', '1248', '--samples', '40', '--light', 'overcast_soft')
blender --background --factory-startup --python-exit-code 1 --python scripts/render_field_plant.py -- @detalle --output "$campo/cine90/verde" --target-id axis_0_0_branch_0_branch_1_node_5_reproductive_unit --azimuth -30 --elevation 4 --fstop 3.5 --frame-box .559796 .520396 .303152 .422744
blender --background --factory-startup --python-exit-code 1 --python scripts/render_field_plant.py -- @detalle --output "$campo/cine90/hoja" --target-id axis_0_0_branch_2_branch_3_node_7_reproductive_unit --azimuth -150 --elevation 25 --fstop 5.6 --frame-box .541718 .324475 .285538 .374536
```

El montaje reutiliza los registros de los ensayos de esta guía. El tiempo
en pantalla, la música y los efectos son decisiones de edición. Los planos
de la pinza conservan las limitaciones del contacto simulado indicadas arriba.
